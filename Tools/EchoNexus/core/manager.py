from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from PySide6.QtCore import QObject, Signal

from core.can_bus import CanBus
from core.simulator import EngineSimulator
from protocols.canopen import (
    BaseInfoPayload,
    CanCommand,
    CmdStatus,
    DecodedFrame,
    LoraDebugPayload,
    MachineState,
    MachineStatePayload,
    EmcyLogPayload,
    RPM_UNKNOWN,
    encode_rpdo1,
    fmt_outputs,
)
from protocols.error_codes import ErrSeverity


@dataclass
class MeshNodeInfo:
    mesh_id: int
    state: MachineState = MachineState.STOPPED
    cmd_status: CmdStatus = CmdStatus.NONE
    rpm: int = RPM_UNKNOWN
    outputs: int = 0
    sf: int = 0
    rssi_dbm: int = 0
    snr_db: int = 0
    last_ttl: int = 0
    tx_pwr_dbm: int = 0
    tx_dropped: int = 0
    last_seen: float = 0.0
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


class EchoLinkManager(QObject):
    frame_logged = Signal(object)
    node_updated = Signal(object)
    base_info_updated = Signal(object)
    lora_debug_received = Signal(object, float)
    emcy_received = Signal(object)          # EmcyLogPayload
    activity_event = Signal(str)
    toast = Signal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.bus = CanBus(self)
        self.sim = EngineSimulator(self)
        self.local_can_id = 1
        self.nodes: Dict[int, MeshNodeInfo] = {}
        self.base_info = BaseStationInfo()
        self.error_logs: List[EmcyLogPayload] = []

        self.bus.frame_received.connect(self._on_frame)
        self.bus.error_occurred.connect(self.toast.emit)
        self.sim.tx_requested.connect(self._send_from_sim)

    def send_start(self, target_mesh_id: int) -> bool:
        ok = self.bus.send(*encode_rpdo1(self.local_can_id, CanCommand.START, target_mesh_id))
        if ok:
            self.activity_event.emit(f"TX START -> Mesh#{target_mesh_id}")
        return ok

    def send_stop(self, target_mesh_id: int) -> bool:
        ok = self.bus.send(*encode_rpdo1(self.local_can_id, CanCommand.STOP, target_mesh_id))
        if ok:
            self.activity_event.emit(f"TX STOP -> Mesh#{target_mesh_id}")
        return ok

    def send_output_set(self, target_mesh_id: int, out_mask: int, out_vals: int) -> bool:
        ok = self.bus.send(*encode_rpdo1(self.local_can_id, CanCommand.OUTPUT_SET, target_mesh_id, out_mask, out_vals))
        if ok:
            self.activity_event.emit(f"TX OUTPUT_SET -> Mesh#{target_mesh_id} ({fmt_outputs(out_vals, out_mask)})")
        return ok

    def _send_from_sim(self, arb_id: int, data: bytes) -> None:
        if self.bus.connected:
            self.bus.send(arb_id, data)

    def _get_node(self, mesh_id: int) -> MeshNodeInfo:
        if mesh_id not in self.nodes:
            self.nodes[mesh_id] = MeshNodeInfo(mesh_id=mesh_id)
        return self.nodes[mesh_id]

    def _on_frame(self, frame: DecodedFrame) -> None:
        self.frame_logged.emit(frame)
        if frame.direction == "TX":
            self.base_info.can_tx_count += 1
            self.base_info_updated.emit(self.base_info)
            return

        self.base_info.can_rx_count += 1
        p = frame.payload

        if isinstance(p, MachineStatePayload):
            self.sim.on_stm32_state(p, frame.node_id)

            node = self._get_node(p.machine_id)
            node.state = p.state if isinstance(p.state, MachineState) else MachineState.STOPPED
            try:
                node.cmd_status = CmdStatus(p.status_or_phase)
            except ValueError:
                node.cmd_status = CmdStatus.NONE
            node.rpm = p.rpm
            node.outputs = p.outputs
            node.rssi_dbm = p.rssi_dbm
            node.snr_db = p.snr_db
            node.last_seen = frame.timestamp
            if node.state in (MachineState.RUNNING, MachineState.STOPPED):
                node.last_error_code = 0
                node.last_error_text = ""
            self.node_updated.emit(node)
            self.activity_event.emit(frame.summary)

        elif isinstance(p, LoraDebugPayload):
            node = self._get_node(p.src_id)
            if 5 <= p.sf <= 12:
                node.sf = p.sf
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

        elif isinstance(p, EmcyLogPayload):
            self.error_logs.append(p)
            if len(self.error_logs) > 1000:
                self.error_logs.pop(0)

            if p.source_node_id != 0:
                node = self._get_node(p.source_node_id)
                node.last_error_code = p.error_code
                node.last_error_text = f"[{p.decoded.module_name}] {p.decoded.description}"
                node.last_seen = frame.timestamp
                self.node_updated.emit(node)

            self.emcy_received.emit(p)
            self.activity_event.emit(
                f"ERREUR {p.source_label} [{p.decoded.domain_name}/{p.decoded.module_name}] : "
                f"{p.decoded.description} (det=0x{p.detail_lo:02X})"
            )
            if p.decoded.severity_id >= ErrSeverity.ERROR:
                self.toast.emit(f"{p.source_label} — {p.decoded.description}")

        self.base_info_updated.emit(self.base_info)