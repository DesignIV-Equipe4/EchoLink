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
    should_pass: bool = True
    rpm_threshold: int = 1250


class EngineSimulator(QObject):
    """ECU moteur simulé : régime envoyé en J1939 EEC1 au STM32 machine.

    Émission seule : rien n'est lu du STM32. Démarrage / arrêt du moteur à la main.
    Rien n'est émis au repos : seuls Démarrer et Stall ouvrent le flux EEC1,
    Arrêter et Réinitialiser le coupent (le STM32 voit alors un régime inconnu).
    """

    tx_requested = Signal(int, bytes, bool)  # (id, données, identifiant 29 bits)
    updated = Signal(str, int, int, int, bool)  # (statut, rpm, essais, progression %, lancement en cours)
    event_logged = Signal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self.cfg = SimSettings()
        self._rpm = 0
        self._stalling = False
        self._emitting = False  # flux EEC1 voulu (Démarrer / Stall)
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

    @property
    def stalling(self) -> bool:
        return self._stalling

    @property
    def streaming(self) -> bool:
        """Vrai si des trames EEC1 partent réellement sur le bus."""
        return self.cfg.active and self._emitting

    def apply_settings(self, cfg: SimSettings) -> None:
        self.cfg = cfg
        self._sync_stream()

    def _sync_stream(self) -> None:
        if self.streaming:
            if not self._rpm_stream.isActive():
                self._rpm_stream.start()
        else:
            self._rpm_stream.stop()

    def start(self) -> None:
        """Simule un démarrage Pass jusqu'au seuil ou un échec en boucle sous le seuil."""
        if self.cranking:
            return
        self._stalling = False
        self._attempts += 1
        self._rpm = CRANK_RPM
        self._elapsed_ms = 0
        self._delay_ms = max(200, int(self.cfg.start_delay_s * 1000))
        if self.cfg.should_pass:
            self._status_text = "DÉMARRAGE"
            self.event_logged.emit(f"Démarrage simulé #{self._attempts} vers {self.cfg.rpm_threshold} RPM...")
        else:
            self._status_text = "ÉCHEC EN BOUCLE"
            self.event_logged.emit(f"Échec simulé #{self._attempts} en boucle sous {self.cfg.rpm_threshold} RPM...")
        self._crank_timer.start()
        self._emitting = True
        self._sync_stream()
        self._emit_ui(0)
        self._send_rpm_frame()

    def stall(self) -> None:
        """Émet 0 RPM en continu tant que le mode Stall n'est pas arrêté."""
        if self.cranking:
            return
        self._stalling = True
        self._rpm = 0
        self._status_text = "STALL"
        self._emitting = True
        self._sync_stream()
        self.event_logged.emit("Mode STALL simulé -> émission continue à 0 RPM.")
        self._emit_ui(0)
        self._send_rpm_frame()

    def stop(self) -> None:
        """Coupe l'émission EEC1 : aucune trame, pas même un dernier 0 RPM."""
        was_emitting = self._emitting
        was_stalling = self._stalling
        self._stalling = False
        self._emitting = False
        self._crank_timer.stop()
        self._sync_stream()
        self._rpm = 0
        self._status_text = "ARRÊTÉ"
        self._emit_ui(0)
        if was_stalling:
            self.event_logged.emit("Mode STALL arrêté -> émission EEC1 coupée.")
        elif was_emitting:
            self.event_logged.emit("Arrêt moteur simulé -> émission EEC1 coupée.")

    def reset(self) -> None:
        self._crank_timer.stop()
        self._stalling = False
        self._emitting = False
        self._sync_stream()
        self._rpm = 0
        self._attempts = 0
        self._status_text = "ARRÊTÉ"
        self._emit_ui(0)
        self.event_logged.emit("Simulateur réinitialisé (émission coupée, essais = 0).")

    def _on_crank_tick(self) -> None:
        self._elapsed_ms += self._crank_timer.interval()
        if self.cfg.should_pass:
            progress = min(100, int(self._elapsed_ms * 100 / self._delay_ms))
            fraction = min(1.0, self._elapsed_ms / self._delay_ms)
            self._rpm = CRANK_RPM + int((self.cfg.rpm_threshold - CRANK_RPM) * fraction)
            if self._elapsed_ms >= self._delay_ms:
                self._crank_timer.stop()
                self._finish_pass()
            else:
                self._emit_ui(progress)
            return

        cycle_position = (self._elapsed_ms % self._delay_ms) / self._delay_ms
        cycle_level = 1.0 - abs(2.0 * cycle_position - 1.0)
        max_rpm = max(0, self.cfg.rpm_threshold - 1)
        min_rpm = min(CRANK_RPM, max_rpm)
        self._rpm = min_rpm + int((max_rpm - min_rpm) * cycle_level)
        self._emit_ui(int(cycle_position * 100))

    def _finish_pass(self) -> None:
        self._rpm = self.cfg.rpm_threshold
        self._status_text = "DÉMARRÉ"
        self.event_logged.emit(f"Succès simulé -> seuil atteint à {self._rpm} RPM.")
        self._send_rpm_frame()
        self._emit_ui(100)

    def _send_rpm_frame(self) -> None:
        if not self.streaming:
            return
        arb, data = encode_eec1(self._rpm)
        self.tx_requested.emit(arb, data, True)

    def _emit_ui(self, pct: int) -> None:
        self.updated.emit(self._status_text, self._rpm, self._attempts, pct, self.cranking)
