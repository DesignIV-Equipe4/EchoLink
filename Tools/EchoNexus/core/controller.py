from __future__ import annotations

from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from config.canopen_od import (
    CMD_FLAG_ACK_REQ,
    IO_ALL_MASK,
    MeshCommand,
    MeshResultStatus,
    NmtCommand,
)
from core.can_driver import CanDriver
from core.engine_simulator import EngineSimulator, SimulatorConfig
from core.protocol import (
    DecodedFrame,
    EmcyPayload,
    IncomingMeshCommandPayload,
    LoraMeshDebugPayload,
    MeshResultPayload,
    NodeHealthPayload,
    encode_nmt,
    encode_rpdo1_engine_cmd,
    encode_rpdo1_io_cmd,
    encode_sdo_read,
    encode_sdo_write_u32,
)


class EchoLinkController(QObject):
    frame_logged = Signal(object)
    result_received = Signal(object)             # MeshResultPayload (Engine ou IO)
    io_confirmed = Signal(int, int, float)       # (mesh_node_id, actual_io_state, timestamp)
    mesh_debug_received = Signal(object, float)
    node_health_received = Signal(object, float)
    emcy_received = Signal(object, float)
    pipeline_step_changed = Signal(int, str)
    status_toast = Signal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.driver = CanDriver(self)
        self.simulator = EngineSimulator(self)

        self.master_canopen_id = 1
        self._seq_counter = 0
        self._active_seq: Optional[int] = None
        self._active_target_mesh: Optional[int] = None

        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.timeout.connect(self._on_request_timeout)

        self.driver.frame_decoded.connect(self._on_can_frame)
        self.driver.error_occurred.connect(self.status_toast.emit)
        self.simulator.send_can_requested.connect(self._on_simulator_tx)

    def send_engine_command(
        self,
        cmd_id: MeshCommand,
        target_mesh_id: int,
        rpm_threshold: int,
        timeout_ms: int,
    ) -> bool:
        self._seq_counter = (self._seq_counter + 1) & 0xFF
        arb_id, data = encode_rpdo1_engine_cmd(
            canopen_node_id=self.master_canopen_id,
            cmd_id=cmd_id,
            target_mesh_id=target_mesh_id,
            seq_num=self._seq_counter,
            rpm_threshold=rpm_threshold,
            flags=CMD_FLAG_ACK_REQ,
            timeout_ms=timeout_ms,
        )
        return self._dispatch_rpdo1(arb_id, data, target_mesh_id, timeout_ms)

    def send_io_set_request(
        self,
        target_mesh_id: int,
        io_mask: int,
        io_values: int,
        timeout_ms: int = 4000,
    ) -> bool:
        self._seq_counter = (self._seq_counter + 1) & 0xFF
        arb_id, data = encode_rpdo1_io_cmd(
            canopen_node_id=self.master_canopen_id,
            cmd_id=MeshCommand.IO_SET_REQUEST,
            target_mesh_id=target_mesh_id,
            seq_num=self._seq_counter,
            io_mask=io_mask & IO_ALL_MASK,
            io_values=io_values & IO_ALL_MASK,
            flags=CMD_FLAG_ACK_REQ,
            timeout_ms=timeout_ms,
        )
        return self._dispatch_rpdo1(arb_id, data, target_mesh_id, timeout_ms)

    def send_io_get_request(self, target_mesh_id: int, timeout_ms: int = 4000) -> bool:
        self._seq_counter = (self._seq_counter + 1) & 0xFF
        arb_id, data = encode_rpdo1_io_cmd(
            canopen_node_id=self.master_canopen_id,
            cmd_id=MeshCommand.IO_GET_REQUEST,
            target_mesh_id=target_mesh_id,
            seq_num=self._seq_counter,
            io_mask=IO_ALL_MASK,
            io_values=0,
            flags=CMD_FLAG_ACK_REQ,
            timeout_ms=timeout_ms,
        )
        return self._dispatch_rpdo1(arb_id, data, target_mesh_id, timeout_ms)

    def _dispatch_rpdo1(self, arb_id: int, data: bytes, target_mesh_id: int, timeout_ms: int) -> bool:
        ok = self.driver.send_frame(arb_id, data)
        if ok:
            self._active_seq = self._seq_counter
            self._active_target_mesh = target_mesh_id
            self.pipeline_step_changed.emit(1, f"RPDO1 envoyé vers STM32#{self.master_canopen_id}")
            self._watchdog.start(timeout_ms + 1000)
        return ok

    def send_nmt(self, cmd: NmtCommand, target_node_id: int = 0) -> bool:
        return self.driver.send_frame(*encode_nmt(cmd, target_node_id))

    def send_sdo_read(self, node_id: int, index: int, subindex: int) -> bool:
        return self.driver.send_frame(*encode_sdo_read(node_id, index, subindex))

    def send_sdo_write(self, node_id: int, index: int, subindex: int, value: int) -> bool:
        return self.driver.send_frame(*encode_sdo_write_u32(node_id, index, subindex, value))

    def configure_simulator(self, cfg: SimulatorConfig) -> None:
        self.simulator.update_config(cfg)

    def _on_simulator_tx(self, arb_id: int, data: bytes) -> None:
        self.pipeline_step_changed.emit(4, "Réponse envoyée du PC B vers STM32 distant")
        self.driver.send_frame(arb_id, data)

    def _on_can_frame(self, frame: DecodedFrame) -> None:
        self.frame_logged.emit(frame)
        if frame.direction == "TX":
            return

        payload = frame.payload
        if isinstance(payload, IncomingMeshCommandPayload):
            self.pipeline_step_changed.emit(3, f"Reçu sur STM32 distant -> PC B (Mesh#{payload.source_mesh_id})")
            self.simulator.handle_incoming_command(payload, frame.canopen_node_id)

        elif isinstance(payload, MeshResultPayload):
            if payload.status_code == MeshResultStatus.FORWARDED_TO_MESH:
                self.pipeline_step_changed.emit(2, f"Transmis dans le mesh LoRa vers Mesh#{payload.remote_mesh_id}")
            else:
                self._watchdog.stop()
                self._active_seq = None
                self.pipeline_step_changed.emit(5, f"Verdict reçu : {payload.status_code.name}")
                if payload.status_code == MeshResultStatus.IO_UPDATED:
                    self.io_confirmed.emit(payload.remote_mesh_id, payload.actual_io_state, frame.timestamp)
            self.result_received.emit(payload)

        elif isinstance(payload, LoraMeshDebugPayload):
            self.mesh_debug_received.emit(payload, frame.timestamp)

        elif isinstance(payload, NodeHealthPayload):
            self.node_health_received.emit(payload, frame.timestamp)

        elif isinstance(payload, EmcyPayload):
            self.emcy_received.emit(payload, frame.timestamp)
            self.status_toast.emit(frame.summary)

    def _on_request_timeout(self) -> None:
        if self._active_seq is None:
            return
        timeout_res = MeshResultPayload(
            status_code=MeshResultStatus.START_FAIL_TIMEOUT,
            remote_mesh_id=self._active_target_mesh or 0,
            seq_num=self._active_seq,
            reported_rpm=0,
            actual_io_state=0,
            applied_io_mask=0,
            attempt_count=0,
            roundtrip_ms=0,
        )
        self._active_seq = None
        self.pipeline_step_changed.emit(5, "Timeout PC : aucune réponse du STM32 initiateur")
        self.result_received.emit(timeout_res)