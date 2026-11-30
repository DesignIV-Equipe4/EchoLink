from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from config.canopen_od import (
    EngineState,
    IO_ALL_MASK,
    MeshCommand,
    MeshResultStatus,
    RPM_FLAG_ABOVE_THRESHOLD,
)
from core.protocol import (
    IncomingMeshCommandPayload,
    encode_rpdo2_rpm,
    encode_rpdo3_io_reply,
    format_io_bits,
)


@dataclass
class SimulatorConfig:
    enabled: bool = False
    local_canopen_id: int = 1
    start_delay_s: float = 2.0
    required_attempts: int = 2
    rpm_threshold: int = 600
    success_rpm: int = 1250
    fail_rpm: int = 180


class EngineSimulator(QObject):
    send_can_requested = Signal(int, bytes)
    state_changed = Signal(str, int, int, int)  # (label, rpm, attempts, progress_pct)
    io_state_changed = Signal(int)              # bitmask IO1..IO4
    log_message = Signal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.cfg = SimulatorConfig()
        self._engine_state = EngineState.OFF
        self._current_rpm = 0
        self._attempt_count = 0
        self._local_io_state = 0x00
        self._pending_cmd: Optional[IncomingMeshCommandPayload] = None
        self._elapsed_ms = 0
        self._total_delay_ms = 2000

        self._crank_timer = QTimer(self)
        self._crank_timer.setInterval(100)
        self._crank_timer.timeout.connect(self._on_crank_tick)

    def update_config(self, cfg: SimulatorConfig) -> None:
        self.cfg = cfg

    def reset_engine(self) -> None:
        self._crank_timer.stop()
        self._engine_state = EngineState.OFF
        self._current_rpm = 0
        self._attempt_count = 0
        self._pending_cmd = None
        self.state_changed.emit("ARRÊTÉ (OFF)", 0, 0, 0)
        self.log_message.emit("Simulateur réinitialisé (essais = 0).")

    def handle_incoming_command(self, cmd: IncomingMeshCommandPayload, rx_canopen_id: int) -> None:
        if not self.cfg.enabled or rx_canopen_id != self.cfg.local_canopen_id:
            return

        # --- Gestion des commandes IO1..IO4 ---
        if cmd.cmd_id == MeshCommand.IO_SET_REQUEST:
            mask = cmd.io_mask & IO_ALL_MASK
            vals = cmd.io_values & IO_ALL_MASK
            self._local_io_state = (self._local_io_state & (~mask & IO_ALL_MASK)) | (vals & mask)
            self.io_state_changed.emit(self._local_io_state)
            arb_id, data = encode_rpdo3_io_reply(
                canopen_node_id=self.cfg.local_canopen_id,
                actual_io_state=self._local_io_state,
                applied_io_mask=mask,
                status_code=MeshResultStatus.IO_UPDATED,
                reply_mesh_id=cmd.source_mesh_id,
                seq_num=cmd.seq_num,
            )
            self.send_can_requested.emit(arb_id, data)
            self.log_message.emit(
                f"IO_SET_REQUEST de Mesh#{cmd.source_mesh_id} appliqué -> {format_io_bits(self._local_io_state)}"
            )
            return

        if cmd.cmd_id == MeshCommand.IO_GET_REQUEST:
            arb_id, data = encode_rpdo3_io_reply(
                canopen_node_id=self.cfg.local_canopen_id,
                actual_io_state=self._local_io_state,
                applied_io_mask=IO_ALL_MASK,
                status_code=MeshResultStatus.IO_UPDATED,
                reply_mesh_id=cmd.source_mesh_id,
                seq_num=cmd.seq_num,
            )
            self.send_can_requested.emit(arb_id, data)
            self.log_message.emit(
                f"IO_GET_REQUEST de Mesh#{cmd.source_mesh_id} -> {format_io_bits(self._local_io_state)}"
            )
            return

        # --- Gestion arrêt moteur ---
        if cmd.cmd_id == MeshCommand.ENGINE_STOP_REQUEST:
            self.reset_engine()
            arb_id, data = encode_rpdo2_rpm(
                self.cfg.local_canopen_id, 0, EngineState.OFF, cmd.source_mesh_id, cmd.seq_num, 0
            )
            self.send_can_requested.emit(arb_id, data)
            self.log_message.emit(f"Arrêt moteur demandé par Mesh#{cmd.source_mesh_id} -> 0 RPM envoyé.")
            return

        # --- Gestion démarrage moteur ---
        if cmd.cmd_id != MeshCommand.ENGINE_START_REQUEST:
            return

        if self._crank_timer.isActive():
            self.log_message.emit("Démarrage déjà en cours, requête ignorée.")
            return

        self._attempt_count += 1
        self._pending_cmd = cmd
        self._engine_state = EngineState.CRANKING
        self._current_rpm = 120
        self._elapsed_ms = 0
        self._total_delay_ms = max(200, int(self.cfg.start_delay_s * 1000))

        self.log_message.emit(
            f"Reçu ENGINE_START_REQUEST de Mesh#{cmd.source_mesh_id} (seq={cmd.seq_num}) | "
            f"Essai #{self._attempt_count} | Délai {self.cfg.start_delay_s:.1f}s..."
        )
        self.state_changed.emit(
            f"DÉMARRAGE EN COURS (Essai #{self._attempt_count})",
            self._current_rpm,
            self._attempt_count,
            5,
        )
        self._crank_timer.start()

    def _on_crank_tick(self) -> None:
        self._elapsed_ms += self._crank_timer.interval()
        pct = min(99, int((self._elapsed_ms / self._total_delay_ms) * 100))
        self.state_changed.emit(
            f"DÉMARRAGE EN COURS (Essai #{self._attempt_count})",
            self._current_rpm,
            self._attempt_count,
            pct,
        )
        if self._elapsed_ms >= self._total_delay_ms:
            self._crank_timer.stop()
            self._finish_start_sequence()

    def _finish_start_sequence(self) -> None:
        if self._pending_cmd is None:
            return
        cmd = self._pending_cmd
        self._pending_cmd = None

        should_succeed = (
            self.cfg.required_attempts > 0 and self._attempt_count >= self.cfg.required_attempts
        )
        active_threshold = cmd.rpm_threshold if cmd.rpm_threshold > 0 else self.cfg.rpm_threshold

        if should_succeed:
            self._current_rpm = max(self.cfg.success_rpm, active_threshold + 100)
            self._engine_state = EngineState.RUNNING
            flags = RPM_FLAG_ABOVE_THRESHOLD
            label = f"DÉMARRÉ ({self._current_rpm} RPM)"
        else:
            self._current_rpm = min(self.cfg.fail_rpm, max(0, active_threshold - 50))
            self._engine_state = EngineState.FAULT
            flags = 0
            label = f"ÉCHEC DÉMARRAGE ({self._current_rpm} RPM < {active_threshold})"

        arb_id, data = encode_rpdo2_rpm(
            canopen_node_id=self.cfg.local_canopen_id,
            engine_rpm=self._current_rpm,
            engine_state=self._engine_state,
            reply_mesh_id=cmd.source_mesh_id,
            seq_num=cmd.seq_num,
            flags=flags,
        )
        self.send_can_requested.emit(arb_id, data)
        self.state_changed.emit(label, self._current_rpm, self._attempt_count, 100)
        self.log_message.emit(f"{label} -> RPM envoyé via RPDO2 vers STM32.")