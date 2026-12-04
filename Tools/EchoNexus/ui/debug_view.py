from __future__ import annotations

import csv
import datetime
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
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

from core.manager import BaseStationInfo, EchoLinkManager, MeshNodeInfo
from protocols.canopen import (
    BaseInfoPayload,
    CmdPayload,
    DecodedFrame,
    EmcyLogPayload,
    LoraDebugPayload,
    MachineStatePayload,
    TableCmd,
    TableCmdPayload,
    TableEntryPayload,
    LORA_BW_LABELS,
    RADIO_ERR_LABELS,
    RADIO_STATE_LABELS,
    RPM_UNKNOWN,
    fmt_outputs,
    fmt_sf,
)
from ui.icons import icon_clear, icon_export, icon_pause, icon_play
from ui.theme import ROW_TINTS, pill_preset


MESH_COLS = ["ID local", "ID machine", "État", "CMD", "RPM", "Sorties", "SF", "RSSI / SNR", "TTL", "TX Pwr", "Drops", "Vu"]
LOG_COLS = ["Heure PC", "RTC base", "Dir", "COB-ID", "PDO", "Nœud (local · machine)", "Hex", "Décodage"]
LOG_COL_CENTERED = 6  # colonnes centrées : Heure PC .. Nœud


def fmt_time(t: float, ms: bool = False) -> str:
    """Heure locale du PC (la RTC base est en secondes unix, affichée pareil)."""
    if t <= 0:
        return "--"
    txt = datetime.datetime.fromtimestamp(t).strftime("%H:%M:%S.%f" if ms else "%H:%M:%S")
    return txt[:-3] if ms else txt


def fmt_offset(seconds: float) -> str:
    """Écart RTC base - PC : '+3 s', '-2 h 05 min', '-336 j'."""
    s = abs(int(round(seconds)))
    sign = "" if s == 0 else ("+" if seconds > 0 else "-")
    if s < 60:
        return f"{sign}{s} s"
    if s < 3600:
        return f"{sign}{s // 60} min {s % 60:02d} s"
    if s < 86400:
        return f"{sign}{s // 3600} h {(s % 3600) // 60:02d} min"
    return f"{sign}{s // 86400} j {(s % 86400) // 3600} h"
MAX_ROWS = 800


class DebugView(QWidget):
    def __init__(self, mgr: EchoLinkManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.mgr = mgr
        self._node_rows: Dict[int, int] = {}
        self._frames: List[Tuple[DecodedFrame, str, str]] = []  # trame, nœuds, RTC base
        self._paused = False
        self._build_ui()

        self.mgr.node_updated.connect(self._on_node)
        self.mgr.base_info_updated.connect(self._on_base_info)
        self.mgr.bus.connection_changed.connect(self._on_conn_changed)
        self.mgr.frame_logged.connect(self._on_frame)
        self.mgr.machine_table_updated.connect(self._refresh_machine_ids)
        self._on_base_info(self.mgr.base_info)

        # horloges PC / RTC base : avancent entre deux trames TIME
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._refresh_clocks)
        self._clock.start()
        self._refresh_clocks()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 0)
        root.setSpacing(10)

        # ---- Carte Base infos ----
        root.addWidget(self._build_base_info_card())

        splitter = QSplitter(Qt.Orientation.Vertical)

        # ---- Haut : Nœuds du Mesh LoRa ----
        top_card = QFrame(objectName="Card")
        tl = QVBoxLayout(top_card)
        tl.setContentsMargins(12, 10, 12, 10)
        tl.addWidget(QLabel("Nœuds du Mesh LoRa", objectName="Title"))

        self.tbl_mesh = QTableWidget(0, len(MESH_COLS))
        self.tbl_mesh.setHorizontalHeaderLabels(MESH_COLS)
        self.tbl_mesh.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_mesh.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl_mesh.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        tl.addWidget(self.tbl_mesh)
        splitter.addWidget(top_card)

        # ---- Bas : Moniteur CANopen / LoRa ----
        bot_card = QFrame(objectName="Card")
        bl = QVBoxLayout(bot_card)
        bl.setContentsMargins(12, 10, 12, 10)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("Moniteur CANopen & Paquets LoRa", objectName="Title"))
        bar.addStretch()

        self.cmb_filter = QComboBox()
        self.cmb_filter.addItems(["TOUS", "EMCY", "RPDO1", "TPDO1", "RPDO2", "TPDO2", "TPDO3", "TIME", "RPDO3", "TPDO4", "RPDO4", "HB", "RAW"])
        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Filtrer (ex: SF7, #1, 0x1234ABCD, 0x181)...")
        self.txt_search.setMaximumWidth(220)
        self.btn_pause = QPushButton(" Pause")
        self.btn_pause.setCheckable(True)
        self.btn_pause.setIcon(icon_pause())
        self.btn_pause.setIconSize(QSize(13, 13))
        self.btn_clear = QPushButton(" Vider")
        self.btn_clear.setIcon(icon_clear())
        self.btn_clear.setIconSize(QSize(13, 13))
        self.btn_csv = QPushButton(" CSV")
        self.btn_csv.setIcon(icon_export())
        self.btn_csv.setIconSize(QSize(13, 13))

        for w in [self.cmb_filter, self.txt_search, self.btn_pause, self.btn_clear, self.btn_csv]:
            bar.addWidget(w)
        bl.addLayout(bar)

        self.tbl_log = QTableWidget(0, len(LOG_COLS))
        self.tbl_log.setHorizontalHeaderLabels(LOG_COLS)
        self.tbl_log.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl_log.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        hdr = self.tbl_log.horizontalHeader()
        for c in range(len(LOG_COLS) - 1):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(len(LOG_COLS) - 1, QHeaderView.ResizeMode.Stretch)
        bl.addWidget(self.tbl_log)
        splitter.addWidget(bot_card)

        splitter.setSizes([185, 315])
        root.addWidget(splitter, stretch=1)

        self.btn_pause.toggled.connect(self._toggle_pause)
        self.btn_clear.clicked.connect(self._clear_log)
        self.btn_csv.clicked.connect(self._export_csv)
        self.cmb_filter.currentTextChanged.connect(self._rebuild_log)
        self.txt_search.textChanged.connect(self._rebuild_log)

    def _build_base_info_card(self) -> QFrame:
        card = QFrame(objectName="Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(8)

        hdr = QHBoxLayout()
        hdr.addWidget(QLabel("Poste de base actuel", objectName="Title"))
        self.lbl_base_role = QLabel("RÔLE : --")
        self.lbl_base_role.setStyleSheet(pill_preset("neutral"))
        self.lbl_base_radio_err = QLabel("RADIO : --")
        self.lbl_base_radio_err.setStyleSheet(pill_preset("neutral"))
        self.lbl_base_bus = QLabel("CAN : DÉCONNECTÉ")
        self.lbl_base_bus.setStyleSheet(pill_preset("neutral"))

        hdr.addSpacing(8)
        hdr.addWidget(self.lbl_base_role)
        hdr.addWidget(self.lbl_base_radio_err)
        hdr.addStretch()
        hdr.addWidget(self.lbl_base_bus)
        lay.addLayout(hdr)

        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(2)

        self._base_fields: Dict[str, QLabel] = {}
        specs = [
            ("mesh_id", "Mesh ID / CAN #"),
            ("mod", "Modulation (SF / BW)"),
            ("freq", "Fréquence"),
            ("tx_pwr", "TX Power / Boost"),
            ("rstate", "État Radio"),
            ("machines", "Nœuds / Drops"),
            ("can_cnt", "Trames CAN (TX / RX)"),
            ("seen", "Dernière MAJ"),
            ("pc_time", "Heure PC"),
            ("rtc", "RTC base (écart PC)"),
        ]
        for idx, (key, caption) in enumerate(specs):
            row_base = (idx // 4) * 2
            col = idx % 4
            grid.addWidget(QLabel(caption, objectName="Muted"), row_base, col)
            val = QLabel("--", objectName="MonoValue")
            self._base_fields[key] = val
            grid.addWidget(val, row_base + 1, col)

        lay.addLayout(grid)
        return card

    def _on_conn_changed(self, ok: bool, info: str) -> None:
        self.lbl_base_bus.setText(f"CAN : {info}" if ok else "CAN : DÉCONNECTÉ")
        self.lbl_base_bus.setStyleSheet(pill_preset("success" if ok else "neutral"))
        self._on_base_info(self.mgr.base_info)

    def _on_base_info(self, b: BaseStationInfo) -> None:
        self._base_fields["can_cnt"].setText(f"{b.can_tx_count} TX / {b.can_rx_count} RX")

        if not b.has_telemetry:
            self._base_fields["mesh_id"].setText(f"-- / CAN #{self.mgr.local_can_id}")
            return

        role_txt = "BASE" if b.is_base else "MACHINE"
        self.lbl_base_role.setText(f"RÔLE : {role_txt}")
        self.lbl_base_role.setStyleSheet(pill_preset("info" if b.is_base else "neutral"))

        err_txt = RADIO_ERR_LABELS.get(b.radio_error, f"ERR({b.radio_error})")
        self.lbl_base_radio_err.setText(f"RADIO : {err_txt}")
        self.lbl_base_radio_err.setStyleSheet(pill_preset("success" if b.radio_error == 0 else "danger"))

        bw_txt = LORA_BW_LABELS.get(b.bw_code, f"BW({b.bw_code})")
        rstate_txt = RADIO_STATE_LABELS.get(b.radio_state, str(b.radio_state))
        boost_txt = "BOOST" if b.rx_boosted else "STD"
        ts = datetime.datetime.fromtimestamp(b.last_seen).strftime("%H:%M:%S") if b.last_seen else "--"

        self._base_fields["mesh_id"].setText(f"{self.mgr.node_label(b.local_mesh_id)} / CAN #{self.mgr.local_can_id}")
        self._base_fields["mod"].setText(f"{fmt_sf(b.sf)} / {bw_txt}")
        self._base_fields["freq"].setText(f"{b.freq_mhz:.1f} MHz" if b.freq_mhz > 0 else "--")
        self._base_fields["tx_pwr"].setText(f"{b.tx_pwr_dbm} dBm · {boost_txt}")
        self._base_fields["rstate"].setText(rstate_txt)
        self._base_fields["machines"].setText(
            f"{b.active_machines} actifs · {self.mgr.lost_count()} perdus · {b.tx_dropped} TX rejetés")
        self._base_fields["seen"].setText(ts)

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
            n.cmd_status.name,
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

    def _frame_nodes(self, f: DecodedFrame) -> str:
        """Nœud(s) mesh d'une trame, avec les deux IDs (état de la table à la réception)."""
        p, lbl = f.payload, self.mgr.node_label
        if isinstance(p, CmdPayload):
            return lbl(p.target_id)
        if isinstance(p, MachineStatePayload):
            return lbl(p.machine_id)
        if isinstance(p, LoraDebugPayload):
            return f"{lbl(p.src_id)} → {lbl(p.dst_id)}"
        if isinstance(p, BaseInfoPayload):
            return lbl(p.local_mesh_id)
        if isinstance(p, EmcyLogPayload):
            return lbl(p.source_node_id)
        if isinstance(p, (TableCmdPayload, TableEntryPayload)):
            # CLEAR, et la requête READ (ses réponses portent chacune un emplacement)
            if p.cmd == TableCmd.CLEAR or (isinstance(p, TableCmdPayload) and p.cmd == TableCmd.READ):
                return "toutes"
            return f"#{p.local_id} · 0x{p.machine_id:08X}" if p.machine_id else f"#{p.local_id} · vide"
        return ""

    def _matches(self, f: DecodedFrame, nodes: str) -> bool:
        srv = self.cmb_filter.currentText()
        if srv != "TOUS" and f.service != srv:
            return False
        q = self.txt_search.text().strip().lower()
        return not q or q in f"0x{f.arb_id:03x} {f.service} {nodes} {f.summary} {f.raw.hex(' ')}".lower()

    def _refresh_clocks(self) -> None:
        now = datetime.datetime.now().timestamp()
        self._base_fields["pc_time"].setText(fmt_time(now))
        b = self.mgr.base_info
        if b.rtc_rx_time == 0.0:
            self._base_fields["rtc"].setText("-- (pas de trame TIME)")
        elif b.rtc_epoch == 0:
            self._base_fields["rtc"].setText("RTC arrêtée")
        else:
            rtc = b.rtc_at(now)
            day = datetime.datetime.fromtimestamp(rtc).strftime("%Y-%m-%d")
            self._base_fields["rtc"].setText(f"{day} {fmt_time(rtc)} ({fmt_offset(rtc - now)})")

    def _on_frame(self, f: DecodedFrame) -> None:
        nodes = self._frame_nodes(f)
        rtc = fmt_time(self.mgr.base_info.rtc_at(f.timestamp))
        self._frames.append((f, nodes, rtc))
        if len(self._frames) > MAX_ROWS:
            self._frames.pop(0)
        if not self._paused and self._matches(f, nodes):
            self._append_log_row(f, nodes, rtc)

    def _append_log_row(self, f: DecodedFrame, nodes: str, rtc: str) -> None:
        if f.service == "EMCY":
            tint = ROW_TINTS["EMCY"]
        else:
            tint = ROW_TINTS["TX"] if f.direction == "TX" else ROW_TINTS["RX"]

        if self.tbl_log.rowCount() >= MAX_ROWS:
            self.tbl_log.removeRow(0)
        r = self.tbl_log.rowCount()
        self.tbl_log.insertRow(r)
        vals = [fmt_time(f.timestamp, ms=True), rtc, f.direction, f"0x{f.arb_id:03X}", f.service, nodes,
                f.raw.hex(" ").upper(), f.summary]
        for c, txt in enumerate(vals):
            item = QTableWidgetItem(txt)
            item.setBackground(tint)
            if c < LOG_COL_CENTERED:
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl_log.setItem(r, c, item)
        self.tbl_log.scrollToBottom()

    def _toggle_pause(self, paused: bool) -> None:
        self._paused = paused
        self.btn_pause.setText(" Reprendre" if paused else " Pause")
        self.btn_pause.setIcon(icon_play("#FFFFFF") if paused else icon_pause())

    def _clear_log(self) -> None:
        self._frames.clear()
        self.tbl_log.setRowCount(0)

    def _rebuild_log(self) -> None:
        self.tbl_log.setRowCount(0)
        for f, nodes, rtc in self._frames:
            if self._matches(f, nodes):
                self._append_log_row(f, nodes, rtc)

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exporter log CANopen", "echolink_debug.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(LOG_COLS)
            for f, nodes, rtc in self._frames:
                ts = datetime.datetime.fromtimestamp(f.timestamp).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                w.writerow([ts, rtc, f.direction, f"0x{f.arb_id:03X}", f.service, nodes,
                            f.raw.hex(" ").upper(), f.summary])