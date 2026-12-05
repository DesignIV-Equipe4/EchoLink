from __future__ import annotations

import html
from collections import OrderedDict
from dataclasses import dataclass
from typing import Dict, Optional, Sequence, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter, QVBoxLayout, QWidget

from core.manager import EchoLinkManager, MeshNodeInfo
from protocols.canopen import (
    BATTERY_SOC_UNKNOWN,
    CMD_RESULT_LABELS,
    LORA_BASE_ID,
    LORA_DEFAULT_TTL,
    LORA_KIND_HELP,
    LORA_SNR_LIMIT_DB,
    RPM_UNKNOWN,
    BaseInfoPayload,
    CmdPayload,
    DecodedFrame,
    EmcyLogPayload,
    HelloAckPayload,
    LoraDebugPayload,
    LoraPayloadKind,
    MachineState,
    MachineStatePayload,
    StartFail,
    StartInfoPayload,
    StartPhase,
    TableCmd,
    TableCmdPayload,
    TableEntryPayload,
    describe_err_detail,
    fmt_cmd_status,
    fmt_outputs,
    fmt_sf,
    fmt_snr_margin,
    fmt_start_fail,
    fmt_start_phase,
    lora_snr_margin,
)
from protocols.error_codes import decode_err_code
from ui.base_info_card import fmt_time
from ui.theme import MUTED, ROW_TINTS
from ui.widgets import Card, Column, LogEntry, LogPanel, make_table, table_item

# commandes LoRa émises retenues pour retrouver celle qu'un REPORT acquitte
MAX_SENT_CMDS = 64

# ---- Nœuds du mesh ----
MESH_COLS = [
    Column("Machine", 150),
    Column("État", 120),
    Column("CMD", 90),
    Column("Démarrage", 160),
    Column("Cause échec", 0),
    Column("RPM", 60),
    Column("Sorties", 110),
    Column("Signal", 170),
    Column("TTL", 44),
    Column("Vu", 70),
]

# ---- Paquets LoRa (TPDO2) ----
LORA_COLS = [
    Column("Heure PC", 96),
    Column("RTC base", 72),
    Column("Dir", 44),
    Column("Type", 96),
    Column("Source → Destination", 0),
    Column("SF", 52),
    Column("TTL", 44),
    Column("RSSI / SNR", 128),
]
LORA_FILTERS = [["Tous les paquets", "TX", "RX"] + [k.name for k in LoraPayloadKind]]

# ---- Trafic CAN (tout sauf TPDO2 / LORA_RAW) ----
CAN_COLS = [
    Column("Heure PC", 96),
    Column("RTC base", 72),
    Column("Dir", 44),
    Column("ID CAN", 92),
    Column("Type", 80),
    Column("Nœud", 170),
    Column("Hex", 200, centered=False),
    Column("Décodage", 0, centered=False),
]
CAN_FILTERS = [["Toutes les trames", "EMCY", "RPDO1", "TPDO1", "START", "TPDO3", "TIME", "RPDO3", "TPDO4", "RPDO4",
                "HELLO", "HELLO_ACK", "HB", "EEC1", "J1939", "RAW"]]


@dataclass
class LoraDetail:
    """Infobulle d'un paquet LoRa, figée à la réception."""
    payload: LoraDebugPayload
    src: str                # libellés de la table machines à la réception
    dst: str
    acked: str = ""         # commande acquittée par ce REPORT ("START émis à 12:03:04.120")


def _rows(rows: Sequence[Tuple[str, str]]) -> str:
    cells = "".join(
        f"<tr><td style='color:{MUTED}; padding-right:10px'>{html.escape(k)}</td><td>{v}</td></tr>"
        for k, v in rows
    )
    return f"<table cellspacing='0' cellpadding='1'>{cells}</table>"


def _section(title: str, rows: Sequence[Tuple[str, str]]) -> str:
    return f"<br><b>{html.escape(title)}</b>{_rows(rows)}"


def _lora_id(machine_id: int) -> str:
    return "BASE" if machine_id == LORA_BASE_ID else f"0x{machine_id:08X}"


def _fmt_error(code: int, detail: int) -> str:
    if code == 0:
        return "aucune"
    d = decode_err_code(code)
    extra = describe_err_detail(code, detail)
    txt = f"[{d.severity_name}/{d.module_name}] {d.description}" + (f" : {extra}" if extra else "")
    return f"{html.escape(txt)} <span style='color:{MUTED}'>(0x{code:04X}, détail {detail})</span>"


def lora_tooltip(entry: LogEntry) -> str:
    """Paquet LoRa décodé : trajet, contenu (état, démarrage, erreur, batterie) et signal."""
    d: LoraDetail = entry.detail
    p, pkt = d.payload, d.payload.packet
    kind = p.kind.name if isinstance(p.kind, LoraPayloadKind) else f"K{p.kind}"
    e = html.escape
    out = (f"<b>LoRa {'TX' if p.is_tx else 'RX'} · {e(kind)}</b> "
           f"<span style='color:{MUTED}'>— {'émis' if p.is_tx else 'reçu'} par la base</span>")

    # ---- trajet ----
    route = [("Trajet", f"{e(d.src)}  →  {e(d.dst)}")]
    if pkt is not None:
        route.append(("IDs LoRa", f"{_lora_id(pkt.source)}  →  {_lora_id(pkt.dest)}"))
        route.append(("N° paquet", f"0x{pkt.packet_id:08X}"))
    if p.is_tx:
        route.append(("TTL", f"{p.ttl} au départ"))
    else:
        relays = LORA_DEFAULT_TTL - p.ttl
        route.append(("TTL", f"{p.ttl}/{LORA_DEFAULT_TTL} · " +
                      ("reçu en direct" if relays <= 0 else f"relayé {relays} fois")))
    out += _rows(route)

    # ---- contenu ----
    r = pkt.report if pkt is not None else None
    if pkt is None:
        out += (f"<br><span style='color:{MUTED}'>Contenu non reçu (segment LORA_RAW perdu "
                "sur le CAN, ou firmware sans LORA_RAW).</span>")
    elif r is None:
        out += _section("Commande", [("Effet", e(LORA_KIND_HELP.get(pkt.kind, kind)))])
    else:
        state = r.state.name if isinstance(r.state, MachineState) else f"ST({r.state})"
        machine = [("État", state)]
        if r.attempt or r.phase != StartPhase.NONE:
            machine.append(("Démarrage", f"essai {r.attempt or '--'} · {e(fmt_start_phase(r.phase))}"))
        if r.fail != StartFail.NONE:
            machine.append(("Dernier échec", e(fmt_start_fail(r.fail))))
        machine.append(("Régime", "-- (pas de lecture J1939)" if r.rpm == RPM_UNKNOWN else f"{r.rpm} RPM"))
        machine.append(("Erreur", _fmt_error(r.error_code, r.error_detail)))
        if r.ack_id:
            cmd = d.acked or f"commande 0x{r.ack_id:08X}"
            res = CMD_RESULT_LABELS.get(r.result, f"résultat {r.result}")
            machine.append(("Acquitte", f"{e(cmd)} → {e(res)}"))
        else:
            machine.append(("Acquitte", f"<span style='color:{MUTED}'>rien (rapport spontané)</span>"))
        out += _section("Machine", machine)

        if r.soc == BATTERY_SOC_UNKNOWN:
            battery = [("Charge", "inconnue (pas de lecture BMS récente)")]
        else:
            battery = [("Charge", f"{r.soc} %"), ("Tension", f"{r.voltage_dv / 10:.1f} V"),
                       ("Courant", f"{r.current_da / 10:+.1f} A")]
        out += _section("Batterie", battery)

    # ---- signal ----
    if p.is_tx:
        signal = [("Puissance", f"{p.tx_pwr_dbm} dBm"), ("SF", fmt_sf(p.sf))]
    else:
        signal = [("RSSI", f"{p.rssi_dbm} dBm"), ("SNR", f"{p.snr_db:+d} dB")]
        margin = lora_snr_margin(p.sf, p.snr_db)
        if margin is not None:
            signal.append(("Marge SNR", f"{fmt_snr_margin(margin)} sur la limite {fmt_sf(p.sf)} "
                                        f"de {LORA_SNR_LIMIT_DB[p.sf]:+.1f} dB"))
        signal.append(("SF", fmt_sf(p.sf)))
    signal.append(("TX abandonnés", f"{p.tx_dropped} depuis le démarrage de la base (file pleine)"))
    out += _section("Signal", signal)

    if pkt is not None:
        out += f"<br><span style='color:{MUTED}'>Trame LoRa ({len(pkt.raw)} o, sans CRC) : {pkt.raw.hex(' ').upper()}</span>"
    return out


class DebugView(QWidget):
    def __init__(self, mgr: EchoLinkManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.mgr = mgr
        self._node_rows: Dict[int, int] = {}
        # commandes LoRa émises (n° paquet -> libellé), pour l'acquittement des REPORT
        self._sent_cmds: "OrderedDict[int, str]" = OrderedDict()
        self._build_ui()

        self.mgr.node_updated.connect(self._on_node)
        self.mgr.frame_logged.connect(self._on_frame)
        self.mgr.machine_table_updated.connect(self._refresh_machine_ids)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 0)

        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)

        mesh_card = Card("Nœuds du mesh LoRa")
        self.tbl_mesh = make_table(MESH_COLS)
        mesh_card.body.addWidget(self.tbl_mesh)
        splitter.addWidget(mesh_card)

        self.lora_log = LogPanel(
            "Paquets LoRa", LORA_COLS, LORA_FILTERS,
            "Rechercher (#2, SF9, REPORT)…", "echolink_lora.csv", tooltip_fn=lora_tooltip)
        splitter.addWidget(self.lora_log)

        self.can_log = LogPanel(
            "Trafic CAN", CAN_COLS, CAN_FILTERS,
            "Rechercher (0x181, #1, 0x1234ABCD)…", "echolink_can.csv",
            tooltip_fn=lambda e: html.escape(e.values[-1]))  # décodage complet, souvent tronqué
        splitter.addWidget(self.can_log)

        splitter.setSizes([160, 260, 260])
        root.addWidget(splitter, stretch=1)

    # ---- Nœuds ----
    def _on_node(self, n: MeshNodeInfo) -> None:
        if n.mesh_id not in self._node_rows:
            r = self.tbl_mesh.rowCount()
            self.tbl_mesh.insertRow(r)
            self._node_rows[n.mesh_id] = r
        r = self._node_rows[n.mesh_id]
        vals = [
            self.mgr.node_label(n.mesh_id),
            f"PERDU ({n.state.name})" if n.lost else n.state.name,
            fmt_cmd_status(n.cmd_status, n.cmd_result),
            "--" if n.start_attempt == 0 else
            f"{n.start_attempt}/{n.start_max_attempts} · {fmt_start_phase(n.start_phase)}",
            "--" if n.start_fail == StartFail.NONE else fmt_start_fail(n.start_fail),
            "--" if n.rpm == RPM_UNKNOWN else str(n.rpm),
            fmt_outputs(n.outputs, active_only=True),
            # rien de reçu de cette machine (ligne créée par une EMCY) : pas de 0 dBm fictif
            "--" if (n.rssi_dbm, n.snr_db) == (0, 0) else f"{n.rssi_dbm} dBm · {n.snr_db:+d} dB · {fmt_sf(n.sf)}",
            str(n.last_ttl) if n.last_ttl else "--",
            fmt_time(n.last_seen),
        ]
        for c, txt in enumerate(vals):
            item = table_item(txt, MESH_COLS[c].centered)
            item.setToolTip(txt)  # texte entier des colonnes étroites
            if n.lost:
                item.setForeground(Qt.GlobalColor.gray)
            self.tbl_mesh.setItem(r, c, item)

    def _refresh_machine_ids(self) -> None:
        # table relue / modifiée : colonne Machine à jour
        for mesh_id, r in self._node_rows.items():
            self.tbl_mesh.setItem(r, 0, table_item(self.mgr.node_label(mesh_id)))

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
            "--" if p.is_tx else f"{p.rssi_dbm} dBm / {p.snr_db:+d} dB",  # mesurés en réception seulement
        ]
        return LogEntry(f.timestamp, vals, ROW_TINTS[radio], (radio, kind), self._lora_detail(f, p))

    def _lora_detail(self, f: DecodedFrame, p: LoraDebugPayload) -> LoraDetail:
        lbl = self.mgr.node_label
        d = LoraDetail(p, lbl(p.src_id), lbl(p.dst_id))
        pkt = p.packet
        if pkt is None:
            return d
        if p.is_tx and pkt.report is None:
            name = pkt.kind.name if isinstance(pkt.kind, LoraPayloadKind) else f"K{pkt.kind}"
            self._sent_cmds[pkt.packet_id] = f"{name} émis à {fmt_time(f.timestamp, ms=True)}"
            while len(self._sent_cmds) > MAX_SENT_CMDS:
                self._sent_cmds.popitem(last=False)
        elif pkt.report is not None and pkt.report.ack_id:
            d.acked = self._sent_cmds.get(pkt.report.ack_id, "")
        return d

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
        if isinstance(p, HelloAckPayload):
            return p.role_text
        if f.extended:
            return f"ECU · SA 0x{f.node_id:02X}"
        if isinstance(p, (TableCmdPayload, TableEntryPayload)):
            # CLEAR, et la requête READ (ses réponses portent chacune un emplacement)
            if p.cmd == TableCmd.CLEAR or (isinstance(p, TableCmdPayload) and p.cmd == TableCmd.READ):
                return "toutes"
            return f"#{p.local_id} · 0x{p.machine_id:08X}" if p.machine_id else f"#{p.local_id} · vide"
        return ""
