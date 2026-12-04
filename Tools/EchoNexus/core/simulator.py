from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from PySide6.QtCore import QObject, QTimer, Signal

from protocols.j1939 import encode_eec1

# EEC1 : un vrai ECU l'envoie toutes les 10..50 ms ; 200 ms suffit
# (le STM32 passe le régime à inconnu après 1 s sans EEC1)
EEC1_PERIOD_MS = 200
CRANK_RPM = 120  # régime pendant le lancement


@dataclass
class SimSettings:
    active: bool = False
    start_delay_s: float = 2.0
    attempts_to_start: int = 2
    running_rpm: int = 1250
    fail_rpm: int = 180


class EngineSimulator(QObject):
    """ECU moteur simulé : régime envoyé en continu en J1939 EEC1 au STM32 machine.

    Émission seule : rien n'est lu du STM32. Démarrage / arrêt du moteur à la main.
    """

    tx_requested = Signal(int, bytes, bool)  # (id, données, identifiant 29 bits)
    updated = Signal(str, int, int, int, bool)  # (statut, rpm, essais, progression %, lancement en cours)
    event_logged = Signal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.cfg = SimSettings()
        self._rpm = 0
        self._attempts = 0
        self._status_text = "ARRÊTÉ"
        self._elapsed_ms = 0
        self._delay_ms = 2000

        self._crank_timer = QTimer(self)
        self._crank_timer.setInterval(100)
        self._crank_timer.timeout.connect(self._on_crank_tick)

        self._rpm_stream = QTimer(self)
        self._rpm_stream.setInterval(EEC1_PERIOD_MS)
        self._rpm_stream.timeout.connect(self._send_rpm_frame)

    @property
    def cranking(self) -> bool:
        return self._crank_timer.isActive()

    def apply_settings(self, cfg: SimSettings) -> None:
        self.cfg = cfg
        if cfg.active:
            if not self._rpm_stream.isActive():
                self._rpm_stream.start()
        else:
            self._rpm_stream.stop()

    def start(self) -> None:
        """Lancement : CRANK_RPM pendant le délai, puis régime OK ou échec selon le scénario."""
        if self.cranking:
            return
        self._attempts += 1
        self._rpm = CRANK_RPM
        self._elapsed_ms = 0
        self._delay_ms = max(200, int(self.cfg.start_delay_s * 1000))
        self._status_text = f"DÉMARRAGE (Essai #{self._attempts})"
        self.event_logged.emit(f"Lancement simulé #{self._attempts} ({self.cfg.start_delay_s:.1f} s)...")
        self._emit_ui(0)
        self._send_rpm_frame()
        self._crank_timer.start()

    def stop(self) -> None:
        was_turning = self._rpm > 0 or self.cranking
        self._crank_timer.stop()
        self._rpm = 0
        self._status_text = "ARRÊTÉ"
        self._emit_ui(0)
        self._send_rpm_frame()
        if was_turning:
            self.event_logged.emit("Arrêt moteur simulé -> 0 RPM.")

    def reset(self) -> None:
        self._crank_timer.stop()
        self._rpm = 0
        self._attempts = 0
        self._status_text = "ARRÊTÉ"
        self._emit_ui(0)
        self._send_rpm_frame()
        self.event_logged.emit("Simulateur réinitialisé (0 RPM, essais = 0).")

    def _on_crank_tick(self) -> None:
        self._elapsed_ms += self._crank_timer.interval()
        self._emit_ui(min(99, int(self._elapsed_ms * 100 / self._delay_ms)))
        if self._elapsed_ms >= self._delay_ms:
            self._crank_timer.stop()
            self._finish_crank()

    def _finish_crank(self) -> None:
        success = self.cfg.attempts_to_start > 0 and self._attempts >= self.cfg.attempts_to_start
        if success:
            self._rpm = self.cfg.running_rpm
            self._status_text = "DÉMARRÉ"
            self.event_logged.emit(f"Succès simulé (essai #{self._attempts}) -> {self._rpm} RPM.")
        else:
            self._rpm = self.cfg.fail_rpm
            self._status_text = f"ÉCHEC ESSAI #{self._attempts}"
            self.event_logged.emit(
                f"Échec simulé ({self._attempts}/{self.cfg.attempts_to_start}) -> {self._rpm} RPM."
            )
        self._send_rpm_frame()
        self._emit_ui(100 if success else 0)

    def _send_rpm_frame(self) -> None:
        if not self.cfg.active:
            return
        arb, data = encode_eec1(self._rpm)
        self.tx_requested.emit(arb, data, True)

    def _emit_ui(self, pct: int) -> None:
        self.updated.emit(self._status_text, self._rpm, self._attempts, pct, self.cranking)
