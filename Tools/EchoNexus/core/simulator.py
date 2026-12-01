from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from protocols.canopen import MachineState, MachineStatePayload, OUT_ALL_MASK, encode_rpdo2


@dataclass
class SimSettings:
    active: bool = False
    canopen_node_id: int = 1
    start_delay_s: float = 2.0
    attempts_to_start: int = 2
    rpm_threshold: int = 600
    running_rpm: int = 1250
    fail_rpm: int = 180


class EngineSimulator(QObject):
    tx_requested = Signal(int, bytes)
    updated = Signal(str, int, int, int, int)  # (status_text, rpm, attempts, progress_pct, outputs)
    event_logged = Signal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.cfg = SimSettings()
        self._rpm = 0
        self._attempts = 0
        self._outputs = 0
        self._status_text = "ARRÊTÉ"
        self._was_starting = False
        self._elapsed_ms = 0
        self._delay_ms = 2000

        self._crank_timer = QTimer(self)
        self._crank_timer.setInterval(100)
        self._crank_timer.timeout.connect(self._on_crank_tick)

        self._rpm_stream = QTimer(self)
        self._rpm_stream.setInterval(500)
        self._rpm_stream.timeout.connect(self._send_rpm_frame)

    def apply_settings(self, cfg: SimSettings) -> None:
        self.cfg = cfg
        if cfg.active:
            if not self._rpm_stream.isActive():
                self._rpm_stream.start()
        else:
            self._rpm_stream.stop()
            self._crank_timer.stop()

    def reset(self) -> None:
        self._crank_timer.stop()
        self._rpm = 0
        self._attempts = 0
        self._was_starting = False
        self._status_text = "ARRÊTÉ"
        self._emit_ui(0)
        self._send_rpm_frame()
        self.event_logged.emit("Simulateur réinitialisé (0 RPM, essais = 0).")

    def on_stm32_state(self, msg: MachineStatePayload, rx_node_id: int) -> None:
        if not self.cfg.active or rx_node_id != self.cfg.canopen_node_id:
            return

        self._outputs = msg.outputs & OUT_ALL_MASK

        if msg.state in (MachineState.STOPPING, MachineState.STOPPED):
            self._was_starting = False
            if self._rpm > 0 or self._crank_timer.isActive():
                self._crank_timer.stop()
                self._rpm = 0
                self._status_text = "ARRÊTÉ"
                self._send_rpm_frame()
                self.event_logged.emit("Arrêt moteur reçu -> 0 RPM envoyé.")
            self._emit_ui(0)
            return

        is_starting = (msg.state == MachineState.STARTING) or msg.key_start
        if is_starting and not self._was_starting and not self._crank_timer.isActive():
            self._was_starting = True
            self._begin_crank()
        elif not is_starting:
            self._was_starting = False
            self._emit_ui(100 if self._rpm >= self.cfg.rpm_threshold else 0)

    def _begin_crank(self) -> None:
        self._attempts += 1
        self._rpm = 120
        self._elapsed_ms = 0
        self._delay_ms = max(200, int(self.cfg.start_delay_s * 1000))
        self._status_text = f"DÉMARRAGE (Essai #{self._attempts})"
        self.event_logged.emit(f"Crank simulé #{self._attempts} ({self.cfg.start_delay_s:.1f} s)...")
        self._emit_ui(5)
        self._send_rpm_frame()
        self._crank_timer.start()

    def _on_crank_tick(self) -> None:
        self._elapsed_ms += self._crank_timer.interval()
        pct = min(99, int(self._elapsed_ms * 100 / self._delay_ms))
        self._emit_ui(pct)
        if self._elapsed_ms >= self._delay_ms:
            self._crank_timer.stop()
            self._finish_crank()

    def _finish_crank(self) -> None:
        success = self.cfg.attempts_to_start > 0 and self._attempts >= self.cfg.attempts_to_start
        if success:
            self._rpm = max(self.cfg.running_rpm, self.cfg.rpm_threshold + 50)
            self._status_text = "DÉMARRÉ"
            self.event_logged.emit(f"Succès simulé (essai #{self._attempts}) -> {self._rpm} RPM.")
        else:
            self._rpm = min(self.cfg.fail_rpm, max(0, self.cfg.rpm_threshold - 50))
            self._status_text = f"ÉCHEC ESSAI #{self._attempts}"
            self.event_logged.emit(
                f"Échec simulé ({self._attempts}/{self.cfg.attempts_to_start}) -> {self._rpm} RPM."
            )
        self._send_rpm_frame()
        self._emit_ui(100 if success else 0)

    def _send_rpm_frame(self) -> None:
        if not self.cfg.active:
            return
        above = self._rpm >= self.cfg.rpm_threshold
        arb, data = encode_rpdo2(self.cfg.canopen_node_id, self._rpm, self._outputs, above)
        self.tx_requested.emit(arb, data)

    def _emit_ui(self, pct: int) -> None:
        self.updated.emit(self._status_text, self._rpm, self._attempts, pct, self._outputs)