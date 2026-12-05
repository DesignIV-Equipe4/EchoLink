from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, List, Optional

from PySide6.QtCore import QObject, QTimer, Signal

from core.can_bus import CanBus
from core.simulator import EngineSimulator
from protocols.canopen import (
    BaseInfoPayload,
    BaseTimePayload,
    CanCommand,
    CmdResult,
    CmdStatus,
    DecodedFrame,
    LoraDebugPayload,
    MachineState,
    MachineStatePayload,
    EmcyLogPayload,
    StartFail,
    StartInfoPayload,
    StartPhase,
    MACHINE_TABLE_SIZE,
    RPM_UNKNOWN,
    TableCmd,
    TableEntryPayload,
    TableStatus,
    encode_rpdo1,
    encode_rpdo3,
    encode_rpdo4,
    fmt_machine_id,
    fmt_outputs,
    fmt_start_fail,
    fmt_start_phase,
)
from protocols.error_codes import ErrSeverity


@dataclass
class MeshNodeInfo:
    mesh_id: int
    state: MachineState = MachineState.STOPPED
    cmd_status: CmdStatus = CmdStatus.NONE
    cmd_result: int = CmdResult.OK  # raison si cmd_status == REFUSED
    rpm: int = RPM_UNKNOWN
    # démarrage (trame START) : phase en cours ou là où il a échoué, essai, cause
    start_state: object = None  # MachineState de la dernière trame START
    start_phase: int = StartPhase.NONE
    start_attempt: int = 0
    start_max_attempts: int = 0
    start_fail: int = StartFail.NONE
    outputs: int = 0
    sf: int = 0
    rssi_dbm: int = 0
    snr_db: int = 0
    last_ttl: int = 0
    tx_pwr_dbm: int = 0
    tx_dropped: int = 0
    last_seen: float = 0.0
    lost: bool = False  # base : plus de rapport LoRa depuis MACHINE_LOST_MS
    last_error_code: int = 0
    last_error_text: str = ""


@dataclass
class BaseStationInfo:
    has_telemetry: bool = False
    local_mesh_id: int = 0
    is_base: bool = True
    sf: int = 0
    bw_code: int = 0x04
    freq_mhz: float = 0.0
    tx_pwr_dbm: int = 0
    radio_state: int = 0
    rx_boosted: bool = False
    radio_error: int = 0
    active_machines: int = 0
    tx_dropped: int = 0
    can_tx_count: int = 0
    can_rx_count: int = 0
    last_seen: float = 0.0
    # trame TIME : RTC base + heure PC à la réception (pour l'extrapoler)
    rtc_epoch: int = 0
    rtc_rx_time: float = 0.0
    uptime_ms: int = 0

    def rtc_at(self, pc_time: float) -> float:
        """RTC base estimée à l'heure PC donnée, 0 si inconnue."""
        if self.rtc_epoch == 0 or self.rtc_rx_time == 0.0:
            return 0.0
        return self.rtc_epoch + (pc_time - self.rtc_rx_time)


# EMCY : machine absente de la table de la base
UNPAIRED_LOCAL_ID = 0xFF

# délai max pour la réponse TPDO4 de la base
TABLE_REPLY_TIMEOUT_MS = 500


class EchoLinkManager(QObject):
    frame_logged = Signal(object)
    node_updated = Signal(object)
    base_info_updated = Signal(object)
    lora_debug_received = Signal(object, float)
    emcy_received = Signal(object)          # EmcyLogPayload
    activity_event = Signal(str)
    toast = Signal(str)
    machine_table_updated = Signal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.bus = CanBus(self)
        self.sim = EngineSimulator(self)
        self.local_can_id = 1
        self.nodes: Dict[int, MeshNodeInfo] = {}
        self.base_info = BaseStationInfo()
        self.error_logs: List[EmcyLogPayload] = []
        # machine_table[i] = ID machine de l'ID local i + 1, 0 = vide
        self.machine_table: List[int] = [0] * MACHINE_TABLE_SIZE
        self.table_loaded = False
        self._read_seen: set[int] = set()

        self._table_timer = QTimer(self)
        self._table_timer.setSingleShot(True)
        self._table_timer.setInterval(TABLE_REPLY_TIMEOUT_MS)
        self._table_timer.timeout.connect(self._on_table_timeout)

        self.bus.frame_received.connect(self._on_frame)
        self.bus.connection_changed.connect(self._on_connection_changed)
        self.bus.error_occurred.connect(self.toast.emit)
        self.sim.tx_requested.connect(self._send_from_sim)

    # ---- IDs : local 1..16 <-> machine LoRa 32 bits ----

    def lost_count(self) -> int:
        return sum(1 for n in self.nodes.values() if n.lost)

    def machine_id_of(self, local_id: int) -> int:
        """ID machine LoRa de l'ID local, 0 si vide ou hors 1..16."""
        if 1 <= local_id <= MACHINE_TABLE_SIZE:
            return self.machine_table[local_id - 1]
        return 0

    def node_label(self, local_id: int) -> str:
        """Les deux IDs : '#3 · 0x1234ABCD', 'BASE', '#3 · non appairé'."""
        if local_id == 0:
            return "BASE"
        if local_id == UNPAIRED_LOCAL_ID:
            return "non appairé"
        if not 1 <= local_id <= MACHINE_TABLE_SIZE:
            return f"#{local_id} · hors table"
        mid = self.machine_id_of(local_id)
        return f"#{local_id} · 0x{mid:08X}" if mid else f"#{local_id} · non appairé"

    def send_start(self, target_mesh_id: int) -> bool:
        ok = self.bus.send(*encode_rpdo1(self.local_can_id, CanCommand.START, target_mesh_id))
        if ok:
            self.activity_event.emit(f"TX START -> {self.node_label(target_mesh_id)}")
        return ok

    def send_stop(self, target_mesh_id: int) -> bool:
        ok = self.bus.send(*encode_rpdo1(self.local_can_id, CanCommand.STOP, target_mesh_id))
        if ok:
            self.activity_event.emit(f"TX STOP -> {self.node_label(target_mesh_id)}")
        return ok

    def send_output_set(self, target_mesh_id: int, out_mask: int, out_vals: int) -> bool:
        ok = self.bus.send(*encode_rpdo1(self.local_can_id, CanCommand.OUTPUT_SET, target_mesh_id, out_mask, out_vals))
        if ok:
            self.activity_event.emit(f"TX OUTPUT_SET -> {self.node_label(target_mesh_id)} ({fmt_outputs(out_vals, out_mask)})")
        return ok

    # ---- Table machines (base) ----

    def _send_table_cmd(self, cmd: TableCmd, local_id: int = 0, machine_id: int = 0) -> bool:
        ok = self.bus.send(*encode_rpdo3(self.local_can_id, cmd, local_id, machine_id))
        if ok:
            self._table_timer.start()
        return ok

    def table_read(self) -> bool:
        self._read_seen = set()
        return self._send_table_cmd(TableCmd.READ)

    def table_set(self, local_id: int, machine_id: int) -> bool:
        ok = self._send_table_cmd(TableCmd.SET, local_id, machine_id)
        if ok:
            self.activity_event.emit(f"TX TABLE SET #{local_id} = {fmt_machine_id(machine_id)}")
        return ok

    def table_delete(self, local_id: int) -> bool:
        ok = self._send_table_cmd(TableCmd.DELETE, local_id)
        if ok:
            self.activity_event.emit(f"TX TABLE DELETE #{local_id}")
        return ok

    def table_clear(self) -> bool:
        ok = self._send_table_cmd(TableCmd.CLEAR)
        if ok:
            self.activity_event.emit("TX TABLE CLEAR")
        return ok

    def rtc_sync(self) -> bool:
        """RTC de la base = heure du PC ; la base répond par une trame TIME."""
        now = int(time.time())
        ok = self.bus.send(*encode_rpdo4(self.local_can_id, now))
        if ok:
            self.activity_event.emit("TX RÉGLAGE RTC base = heure PC")
        return ok

    def _on_connection_changed(self, connected: bool, _info: str) -> None:
        self.table_loaded = False
        if connected:
            self.machine_table = [0] * MACHINE_TABLE_SIZE
            self._read_seen = set()
            self.rtc_sync()
            self.table_read()
        self.machine_table_updated.emit()

    def _on_table_timeout(self) -> None:
        if self._read_seen:
            self.toast.emit(
                f"Table machines : lecture incomplète ({len(self._read_seen)}/{MACHINE_TABLE_SIZE}), relancer la lecture."
            )
        else:
            self.toast.emit("Table machines : aucune réponse de la base (vérifier CAN # et le rôle base).")

    def _on_table_entry(self, p: TableEntryPayload) -> None:
        self._table_timer.stop()
        if p.status != TableStatus.OK:
            st = p.status.name if isinstance(p.status, TableStatus) else str(p.status)
            self.toast.emit(f"Table machines : erreur {st} (#{p.local_id})")
            return
        if p.cmd == TableCmd.CLEAR:
            self.machine_table = [0] * MACHINE_TABLE_SIZE
        elif 1 <= p.local_id <= MACHINE_TABLE_SIZE:
            self.machine_table[p.local_id - 1] = p.machine_id
        if p.cmd == TableCmd.READ and 1 <= p.local_id <= MACHINE_TABLE_SIZE:
            self._read_seen.add(p.local_id)
            if len(self._read_seen) == MACHINE_TABLE_SIZE:
                self.table_loaded = True
                self._read_seen = set()
            else:
                self._table_timer.start()  # attend la suite de la lecture
        self.machine_table_updated.emit()

    def _send_from_sim(self, arb_id: int, data: bytes, extended: bool) -> None:
        if self.bus.connected:
            self.bus.send(arb_id, data, extended)

    def _get_node(self, mesh_id: int) -> MeshNodeInfo:
        if mesh_id not in self.nodes:
            self.nodes[mesh_id] = MeshNodeInfo(mesh_id=mesh_id)
        return self.nodes[mesh_id]

    @staticmethod
    def _start_event(p: StartInfoPayload) -> str:
        """Ligne du fil pour un changement de progression du démarrage."""
        if p.attempt == 0:
            return ""  # pas de démarrage : l'état (TPDO1) le dit déjà
        if p.state == MachineState.START_FAILED:
            return (f"ÉCHEC DÉMARRAGE après {p.attempt_text} essais, en {fmt_start_phase(p.phase)} : "
                    f"{fmt_start_fail(p.fail)}")
        if p.phase == StartPhase.PAUSE:
            return f"essai {p.attempt_text} échoué : {fmt_start_fail(p.fail)}"
        return f"essai {p.attempt_text} · {fmt_start_phase(p.phase)}"

    def _on_frame(self, frame: DecodedFrame) -> None:
        self.frame_logged.emit(frame)
        if frame.direction == "TX":
            self.base_info.can_tx_count += 1
            self.base_info_updated.emit(self.base_info)
            return

        self.base_info.can_rx_count += 1
        p = frame.payload

        if isinstance(p, MachineStatePayload):
            node = self._get_node(p.machine_id)
            prev = (node.state, node.cmd_status, node.cmd_result, node.lost, node.last_seen)
            node.lost = p.lost
            node.state = p.state if isinstance(p.state, MachineState) else MachineState.STOPPED
            try:
                node.cmd_status = CmdStatus(p.status_or_phase)
            except ValueError:
                node.cmd_status = CmdStatus.NONE
            node.cmd_result = p.cmd_result
            node.rpm = p.rpm
            node.outputs = p.outputs
            node.rssi_dbm = p.rssi_dbm
            node.snr_db = p.snr_db
            node.last_seen = frame.timestamp
            if node.state in (MachineState.RUNNING, MachineState.STOPPED):
                node.last_error_code = 0
                node.last_error_text = ""
            self.node_updated.emit(node)
            # base : TPDO1 sur changement + renvoi complet à la connexion (RPDO4) ; fil seulement si état changé
            if prev[4] == 0.0 or prev[:4] != (node.state, node.cmd_status, node.cmd_result, node.lost):
                self.activity_event.emit(f"{self.node_label(p.machine_id)} : {frame.summary}")

        elif isinstance(p, StartInfoPayload):
            node = self._get_node(p.machine_id)
            prev = (node.start_phase, node.start_attempt, node.start_fail)
            prev_state = node.start_state
            node.start_state = p.state
            node.start_phase = p.phase
            node.start_attempt = p.attempt
            node.start_max_attempts = p.max_attempts
            node.start_fail = p.fail
            self.node_updated.emit(node)
            if (prev, prev_state) != ((p.phase, p.attempt, p.fail), p.state) and frame.direction == "RX":
                msg = self._start_event(p)
                if msg:
                    self.activity_event.emit(f"{self.node_label(p.machine_id)} : {msg}")

        elif isinstance(p, LoraDebugPayload):
            # côté machine de la trame : dst en TX (base -> machine), src en RX
            mesh_id = p.dst_id if p.is_tx else p.src_id
            # TX seul ne crée pas de ligne : la machine n'a encore rien rapporté
            if not 1 <= mesh_id <= MACHINE_TABLE_SIZE or (p.is_tx and mesh_id not in self.nodes):
                self.lora_debug_received.emit(p, frame.timestamp)
                self.base_info_updated.emit(self.base_info)
                return
            node = self._get_node(mesh_id)
            if 5 <= p.sf <= 12:
                node.sf = p.sf
            if not p.is_tx:  # RSSI / SNR mesurés seulement en réception
                node.rssi_dbm = p.rssi_dbm
                node.snr_db = p.snr_db
            node.last_ttl = p.ttl
            node.tx_pwr_dbm = p.tx_pwr_dbm
            node.tx_dropped = p.tx_dropped
            node.last_seen = frame.timestamp
            self.node_updated.emit(node)
            self.lora_debug_received.emit(p, frame.timestamp)

        elif isinstance(p, BaseInfoPayload):
            b = self.base_info
            b.has_telemetry = True
            b.local_mesh_id = p.local_mesh_id
            b.is_base = p.is_base
            b.sf = p.sf
            b.bw_code = p.bw_code
            b.freq_mhz = p.freq_mhz
            b.tx_pwr_dbm = p.tx_pwr_dbm
            b.radio_state = p.radio_state
            b.rx_boosted = p.rx_boosted
            b.radio_error = p.radio_error
            b.active_machines = p.active_machines
            b.tx_dropped = p.tx_dropped
            b.last_seen = frame.timestamp

        elif isinstance(p, BaseTimePayload):
            b = self.base_info
            b.rtc_epoch = p.rtc_epoch
            b.uptime_ms = p.uptime_ms
            b.rtc_rx_time = frame.timestamp

        elif isinstance(p, TableEntryPayload):
            if frame.node_id == self.local_can_id:
                self._on_table_entry(p)
                self.activity_event.emit(frame.summary)

        elif isinstance(p, EmcyLogPayload):
            self.error_logs.append(p)
            if len(self.error_logs) > 1000:
                self.error_logs.pop(0)

            if 1 <= p.source_node_id <= MACHINE_TABLE_SIZE:
                node = self._get_node(p.source_node_id)
                node.last_error_code = p.error_code
                node.last_error_text = f"[{p.decoded.module_name}] {p.full_description}"
                node.last_seen = frame.timestamp
                self.node_updated.emit(node)

            self.emcy_received.emit(p)
            self.activity_event.emit(
                f"ERREUR {self.node_label(p.source_node_id)} [{p.decoded.domain_name}/{p.decoded.module_name}] : "
                f"{p.full_description} (det=0x{p.detail_lo:02X})"
            )
            if p.decoded.severity_id >= ErrSeverity.ERROR:
                self.toast.emit(f"{self.node_label(p.source_node_id)} — {p.decoded.description}")

        self.base_info_updated.emit(self.base_info)