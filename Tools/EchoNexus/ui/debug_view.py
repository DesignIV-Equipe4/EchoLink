from __future__ import annotations

import csv
import datetime
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.manager import EchoLinkManager, MeshNodeInfo
from protocols.canopen import (
    BaseInfoPayload,
    CmdPayload,
    DecodedFrame,
    EmcyLogPayload,
    LoraDebugPayload,
    LoraPayloadKind,
    MachineStatePayload,
    StartFail,
    StartInfoPayload,
    TableCmd,
    TableCmdPayload,
    TableEntryPayload,
    RPM_UNKNOWN,
    fmt_cmd_status,
    fmt_start_fail,
    fmt_start_phase,
    fmt_outputs,
    fmt_sf,
)
from ui.base_info_card import fmt_time
from ui.icons import icon_clear, icon_export, icon_pause, icon_play
from ui.theme import ROW_TINTS, pill_preset


MESH_COLS = ["ID local", "ID machine", "État", "CMD", "Démarrage", "Cause échec", "RPM", "Sorties", "SF", "RSSI / SNR", "TTL", "TX Pwr", "Drops", "Vu"]
MAX_ROWS = 800


@dataclass(frozen=True)
class LogColumn:
    title: str
    width: int = 0          # 0 = colonne extensible
    centered: bool = True


@dataclass
class LogEntry:
    timestamp: float
    values: List[str]       # textes des cellules, figés à la réception
    tint: QColor
    tags: Tuple[str, ...]   # valeurs reconnues par le filtre déroulant


# ---- Paquets LoRa (TPDO2) ----
LORA_COLS = [
    LogColumn("Heure PC", 96),
    LogColumn("RTC base", 72),
    LogColumn("Radio", 56),
    LogColumn("Type", 104),
    LogColumn("Source → Destination", 0),
    LogColumn("SF", 52),
    LogColumn("TTL", 46),
    LogColumn("RSSI / SNR", 128),
    LogColumn("TX Pwr", 70),
    LogColumn("Drops", 58),
]
LORA_FILTERS = ["TOUS", "TX", "RX"] + [k.name for k in LoraPayloadKind]

# ---- Trafic CANopen (tout sauf TPDO2) ----
CAN_COLS = [
    LogColumn("Heure PC", 96),
    LogColumn("RTC base", 72),
    LogColumn("Dir", 44),
    LogColumn("ID CAN", 92),
    LogColumn("Type", 64),
    LogColumn("Nœud (local · machine)", 170),
    LogColumn("Hex", 200, centered=False),
    LogColumn("Décodage", 0, centered=False),
]
CAN_FILTERS = ["TOUS", "EMCY", "RPDO1", "TPDO1", "START", "TPDO3", "TIME", "RPDO3", "TPDO4", "RPDO4", "HB", "EEC1", "J1939", "RAW"]


class LogPanel(QFrame):
    """Carte de journal : titre + compteur, filtre, recherche, pause, vider, export CSV."""

    def __init__(self, title: str, columns: Sequence[LogColumn], filters: Sequence[str],
                 search_hint: str, csv_name: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, objectName="Card")
        self._title = title
        self._cols = list(columns)
        self._csv_name = csv_name
        self._entries: List[LogEntry] = []
        self._paused = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        bar.addWidget(QLabel(title, objectName="Title"))
        self.lbl_count = QLabel("0")
        self.lbl_count.setStyleSheet(pill_preset("muted"))
        bar.addSpacing(4)
        bar.addWidget(self.lbl_count)
        bar.addStretch()

        self.cmb_filter = QComboBox()
        self.cmb_filter.addItems(list(filters))
        self.cmb_filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText(search_hint)
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.setFixedWidth(220)
        self.btn_pause = QPushButton(" Pause")
        self.btn_pause.setCheckable(True)
        self.btn_pause.setIcon(icon_pause())
        self.btn_clear = QPushButton(" Vider")
        self.btn_clear.setIcon(icon_clear())
        self.btn_csv = QPushButton(" CSV")
        self.btn_csv.setIcon(icon_export())
        for b in (self.btn_pause, self.btn_clear, self.btn_csv):
            b.setIconSize(QSize(13, 13))
        for w in (self.cmb_filter, self.txt_search, self.btn_pause, self.btn_clear, self.btn_csv):
            bar.addWidget(w)
        lay.addLayout(bar)

        self.tbl = QTableWidget(0, len(self._cols))
        self.tbl.setHorizontalHeaderLabels([c.title for c in self._cols])
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.verticalHeader().setDefaultSectionSize(24)
        hdr = self.tbl.horizontalHeader()
        hdr.setHighlightSections(False)
        # largeurs fixes : ResizeToContents recalculerait tout le tableau à chaque trame
        for c, col in enumerate(self._cols):
            if col.width:
                hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
                self.tbl.setColumnWidth(c, col.width)
            else:
                hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl)

        self.btn_pause.toggled.connect(self._toggle_pause)
        self.btn_clear.clicked.connect(self.clear)
        self.btn_csv.clicked.connect(self._export_csv)
        self.cmb_filter.currentTextChanged.connect(self._rebuild)
        self.txt_search.textChanged.connect(self._rebuild)

    # ---- API ----
    def add(self, entry: LogEntry) -> None:
        self._entries.append(entry)
        if len(self._entries) > MAX_ROWS:
            self._entries.pop(0)
        self.lbl_count.setText(str(len(self._entries)))
        if not self._paused and self._matches(entry):
            self._append_row(entry)
            self.tbl.scrollToBottom()

    def clear(self) -> None:
        self._entries.clear()
        self.tbl.setRowCount(0)
        self.lbl_count.setText("0")

    # ---- interne ----
    def _matches(self, e: LogEntry) -> bool:
        sel = self.cmb_filter.currentText()
        if sel != "TOUS" and sel not in e.tags:
            return False
        q = self.txt_search.text().strip().lower()
        return not q or q in " ".join(e.values).lower()

    def _append_row(self, e: LogEntry) -> None:
        if self.tbl.rowCount() >= MAX_ROWS:
            self.tbl.removeRow(0)
        r = self.tbl.rowCount()
        self.tbl.insertRow(r)
        for c, txt in enumerate(e.values):
            item = QTableWidgetItem(txt)
            item.setBackground(e.tint)
            if self._cols[c].centered:
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            else:
                item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.tbl.setItem(r, c, item)

    def _rebuild(self) -> None:
        self.tbl.setUpdatesEnabled(False)
        self.tbl.setRowCount(0)
        for e in self._entries:
            if self._matches(e):
                self._append_row(e)
        self.tbl.setUpdatesEnabled(True)
        self.tbl.scrollToBottom()

    def _toggle_pause(self, paused: bool) -> None:
        self._paused = paused
        self.btn_pause.setText(" Reprendre" if paused else " Pause")
        self.btn_pause.setIcon(icon_play("#FFFFFF") if paused else icon_pause())
        if not paused:
            self._rebuild()  # rattrape les trames reçues pendant la pause

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, f"Exporter {self._title}", self._csv_name, "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow([c.title for c in self._cols])
            for e in self._entries:
                ts = datetime.datetime.fromtimestamp(e.timestamp).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                w.writerow([ts, *e.values[1:]])


class DebugView(QWidget):
    def __init__(self, mgr: EchoLinkManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.mgr = mgr
        self._node_rows: Dict[int, int] = {}
        self._build_ui()

        self.mgr.node_updated.connect(self._on_node)
        self.mgr.frame_logged.connect(self._on_frame)
        self.mgr.machine_table_updated.connect(self._refresh_machine_ids)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 0)
        root.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)

        # ---- Nœuds du Mesh LoRa ----
        mesh_card = QFrame(objectName="Card")
        ml = QVBoxLayout(mesh_card)
        ml.setContentsMargins(12, 10, 12, 10)
        ml.setSpacing(8)
        ml.addWidget(QLabel("Nœuds du Mesh LoRa", objectName="Title"))
        self.tbl_mesh = QTableWidget(0, len(MESH_COLS))
        self.tbl_mesh.setHorizontalHeaderLabels(MESH_COLS)
        self.tbl_mesh.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_mesh.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_mesh.verticalHeader().setVisible(False)
        self.tbl_mesh.verticalHeader().setDefaultSectionSize(24)
        self.tbl_mesh.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        ml.addWidget(self.tbl_mesh)
        splitter.addWidget(mesh_card)

        # ---- Paquets LoRa ----
        self.lora_log = LogPanel(
            "Paquets LoRa", LORA_COLS, LORA_FILTERS,
            "Filtrer (ex: #2, SF9, REPORT)...", "echolink_lora.csv")
        splitter.addWidget(self.lora_log)

        # ---- Trafic CANopen ----
        self.can_log = LogPanel(
            "Trafic CAN (CANopen & J1939)", CAN_COLS, CAN_FILTERS,
            "Filtrer (ex: 0x181, #1, 0x1234ABCD)...", "echolink_canopen.csv")
        splitter.addWidget(self.can_log)

        splitter.setSizes([160, 260, 260])
        root.addWidget(splitter, stretch=1)

    # ---- Table Mesh ----
    def _on_node(self, n: MeshNodeInfo) -> None:
        if n.mesh_id not in self._node_rows:
            r = self.tbl_mesh.rowCount()
            self.tbl_mesh.insertRow(r)
            self._node_rows[n.mesh_id] = r
        r = self._node_rows[n.mesh_id]
        out_txt = fmt_outputs(n.outputs, active_only=True)
        ts = datetime.datetime.fromtimestamp(n.last_seen).strftime("%H:%M:%S") if n.last_seen else "--"
        mid = self.mgr.machine_id_of(n.mesh_id)
        vals = [
            f"#{n.mesh_id}",
            f"0x{mid:08X}" if mid else "non appairé",
            f"PERDU ({n.state.name})" if n.lost else n.state.name,
            fmt_cmd_status(n.cmd_status, n.cmd_result),
            "--" if n.start_attempt == 0 else
            f"{n.start_attempt}/{n.start_max_attempts} · {fmt_start_phase(n.start_phase)}",
            "--" if n.start_fail == StartFail.NONE else fmt_start_fail(n.start_fail),
            "--" if n.rpm == RPM_UNKNOWN else str(n.rpm),
            out_txt,
            fmt_sf(n.sf),
            f"{n.rssi_dbm} dBm / {n.snr_db:+d} dB",
            str(n.last_ttl),
            f"{n.tx_pwr_dbm} dBm",
            str(n.tx_dropped),
            ts,
        ]
        for c, txt in enumerate(vals):
            item = QTableWidgetItem(txt)
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if n.lost:
                item.setForeground(Qt.GlobalColor.gray)
            self.tbl_mesh.setItem(r, c, item)

    def _refresh_machine_ids(self) -> None:
        # table relue / modifiée : colonne ID machine à jour
        for mesh_id, r in self._node_rows.items():
            mid = self.mgr.machine_id_of(mesh_id)
            item = QTableWidgetItem(f"0x{mid:08X}" if mid else "non appairé")
            item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_mesh.setItem(r, 1, item)

    # ---- Journaux ----
    def _on_frame(self, f: DecodedFrame) -> None:
        rtc = fmt_time(self.mgr.base_info.rtc_at(f.timestamp))
        if isinstance(f.payload, LoraDebugPayload):
            self.lora_log.add(self._lora_entry(f, f.payload, rtc))
        else:
            self.can_log.add(self._can_entry(f, rtc))

    def _lora_entry(self, f: DecodedFrame, p: LoraDebugPayload, rtc: str) -> LogEntry:
        lbl = self.mgr.node_label
        radio = "TX" if p.is_tx else "RX"
        kind = p.kind.name if isinstance(p.kind, LoraPayloadKind) else f"K{p.kind}"
        vals = [
            fmt_time(f.timestamp, ms=True),
            rtc,
            radio,
            kind,
            f"{lbl(p.src_id)}  →  {lbl(p.dst_id)}",
            fmt_sf(p.sf),
            str(p.ttl),
            f"{p.rssi_dbm} dBm / {p.snr_db:+d} dB",
            f"{p.tx_pwr_dbm} dBm",
            str(p.tx_dropped),
        ]
        return LogEntry(f.timestamp, vals, ROW_TINTS[radio], (radio, kind))

    def _can_entry(self, f: DecodedFrame, rtc: str) -> LogEntry:
        if f.service == "EMCY":
            tint = ROW_TINTS["EMCY"]
        else:
            tint = ROW_TINTS["TX"] if f.direction == "TX" else ROW_TINTS["RX"]
        vals = [
            fmt_time(f.timestamp, ms=True),
            rtc,
            f.direction,
            f.id_text,
            f.service,
            self._frame_nodes(f),
            f.raw.hex(" ").upper(),
            f.summary,
        ]
        return LogEntry(f.timestamp, vals, tint, (f.service,))

    def _frame_nodes(self, f: DecodedFrame) -> str:
        """Nœud(s) mesh d'une trame, avec les deux IDs (état de la table à la réception)."""
        p, lbl = f.payload, self.mgr.node_label
        if isinstance(p, CmdPayload):
            return lbl(p.target_id)
        if isinstance(p, (MachineStatePayload, StartInfoPayload)):
            return lbl(p.machine_id)
        if isinstance(p, BaseInfoPayload):
            return lbl(p.local_mesh_id)
        if isinstance(p, EmcyLogPayload):
            return lbl(p.source_node_id)
        if f.extended:
            return f"ECU · SA 0x{f.node_id:02X}"
        if isinstance(p, (TableCmdPayload, TableEntryPayload)):
            # CLEAR, et la requête READ (ses réponses portent chacune un emplacement)
            if p.cmd == TableCmd.CLEAR or (isinstance(p, TableCmdPayload) and p.cmd == TableCmd.READ):
                return "toutes"
            return f"#{p.local_id} · 0x{p.machine_id:08X}" if p.machine_id else f"#{p.local_id} · vide"
        return ""
