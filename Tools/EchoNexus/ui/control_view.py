from __future__ import annotations

import datetime
from typing import Optional

from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.manager import EchoLinkManager, MeshNodeInfo
from core.simulator import EEC1_PERIOD_MS, SimSettings
from protocols.canopen import (
    CmdStatus,
    MACHINE_STATE_LABELS,
    MachineState,
    OUTPUT_DEFS,
    RPM_UNKNOWN,
    StartFail,
    fmt_cmd_status,
    fmt_start_fail,
    fmt_start_phase,
)
from protocols.j1939 import encode_eec1, rpm_to_raw
from ui.base_info_card import BaseInfoCard
from ui.icons import icon_play, icon_reset, icon_stop
from ui.widgets import Card, FitStack, field, pill, set_pill


# lignes gardées dans le fil d'activité
FEED_MAX_LINES = 1000

# badge du statut simulateur (textes de core/simulator.py)
SIM_STATUS_PRESETS = {
    "DÉMARRÉ": "success",
    "DÉMARRAGE": "warn",
    "ÉCHEC EN BOUCLE": "danger",
    "STALL": "warn",
}

STATE_PRESETS = {
    MachineState.STOPPED: "neutral",
    MachineState.STARTING: "warn",
    MachineState.RUNNING: "success",
    MachineState.START_FAILED: "danger",
    MachineState.STOPPING: "warn",
    MachineState.STOP_FAILED: "danger",
}


class ControlView(QWidget):
    def __init__(self, mgr: EchoLinkManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.mgr = mgr
        self._out_buttons: list[tuple[int, str, QPushButton]] = []
        self._build_ui()
        self._connect_signals()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 0)
        root.setSpacing(12)

        # ---- Carte EchoLink (télémétrie) + rôle de ce PC ----
        self.base_card = BaseInfoCard(self.mgr)
        mode = QFrame(objectName="SegContainer")
        mode.setToolTip("Rôle de ce PC : piloter les machines (base) ou simuler le moteur J1939 d'une machine.")
        m_lay = QHBoxLayout(mode)
        m_lay.setContentsMargins(3, 3, 3, 3)
        m_lay.setSpacing(4)
        self.btn_mode_base = QPushButton("Poste base", objectName="SegBtn")
        self.btn_mode_sim = QPushButton("Poste simulateur", objectName="SegBtn")
        grp = QButtonGroup(self)
        for i, b in enumerate((self.btn_mode_base, self.btn_mode_sim)):
            b.setCheckable(True)
            b.setFixedHeight(28)
            grp.addButton(b, i)
            m_lay.addWidget(b)
        self.btn_mode_base.setChecked(True)
        self.base_card.add_right(mode)
        root.addWidget(self.base_card)

        # ---- Pages base / simulateur ----
        self.stack = FitStack()
        self.stack.addWidget(self._build_base_page())
        self.stack.addWidget(self._build_sim_page())
        root.addWidget(self.stack)

        # ---- Journal d'activité ----
        feed_card = Card("Activité")
        self.txt_feed = QPlainTextEdit()
        self.txt_feed.setReadOnly(True)
        self.txt_feed.setMaximumBlockCount(FEED_MAX_LINES)  # plus ancienne ligne effacée au-delà
        self.txt_feed.setMinimumHeight(80)
        feed_card.body.addWidget(self.txt_feed, stretch=1)
        root.addWidget(feed_card, stretch=1)

    @staticmethod
    def _action_button(text: str, style: str, icon=None) -> QPushButton:
        btn = QPushButton(f"  {text}" if icon else text, objectName=style)
        if icon:
            btn.setIcon(icon)
            btn.setIconSize(QSize(12, 12))
        btn.setFixedHeight(40)
        return btn

    def _build_base_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # ---- Machine cible : état, régime, commandes ----
        hero = Card("Machine")
        # machines appairées sur la base (onglet Appairage), donnée = ID local 1..16
        self.cmb_target = QComboBox()
        self.cmb_target.setPlaceholderText("Aucune machine appairée")
        self.cmb_target.setFixedHeight(32)
        self.cmb_target.setMinimumWidth(200)
        self.lbl_state_pill = pill("EN ATTENTE")
        # commande en cours ou dernier résultat ; caché tant qu'il n'y en a pas
        self.lbl_cmd_pill = pill("", "muted")
        self.lbl_cmd_pill.setVisible(False)
        # démarrage : essai / phase, visible pendant STARTING et après START_FAILED
        self.lbl_start_pill = pill()
        self.lbl_start_pill.setVisible(False)
        self.lbl_rf_pill = pill("RF : --", "muted")
        for w in (self.cmb_target, self.lbl_state_pill, self.lbl_cmd_pill, self.lbl_start_pill):
            hero.add_left(w)
        hero.add_right(self.lbl_rf_pill)

        self.lbl_last_err = pill("", "danger")
        self.lbl_last_err.setVisible(False)
        hero.body.addWidget(self.lbl_last_err)
        # cause du dernier essai échoué de ce démarrage
        self.lbl_start_fail = pill()
        self.lbl_start_fail.setVisible(False)
        hero.body.addWidget(self.lbl_start_fail)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.lbl_base_rpm = QLabel("-- RPM", objectName="BigMetric")
        self.btn_start = self._action_button("Démarrer", "Primary", icon_play("#FFFFFF"))
        self.btn_stop = self._action_button("Arrêter", "Danger", icon_stop("#FFFFFF"))
        row.addWidget(self.lbl_base_rpm)
        row.addStretch()
        row.addWidget(self.btn_start)
        row.addWidget(self.btn_stop)
        hero.body.addLayout(row)
        lay.addWidget(hero)

        # ---- Sorties relais (STARTER, KEY_ON, HORN, WARNING_LIGHT) ----
        out_card = Card("Sorties relais")
        out_row = QHBoxLayout()
        out_row.setSpacing(10)
        for bit, name, _ in OUTPUT_DEFS:
            btn = QPushButton(f"{name}\nOFF", objectName="IoTile")
            btn.setCheckable(True)
            btn.setFixedHeight(60)
            btn.clicked.connect(lambda checked, b=bit, n=name, button=btn: self._on_output_clicked(b, n, button, checked))
            self._out_buttons.append((bit, name, btn))
            out_row.addWidget(btn)
        out_card.body.addLayout(out_row)
        lay.addWidget(out_card)
        return page

    def _build_sim_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # ECU simulé : régime envoyé en continu au STM32 machine (rien n'est lu en retour)
        hero = Card("Simulateur moteur (J1939)")
        self.lbl_sim_stream = pill("EEC1 : INACTIF", "muted")
        hero.add_left(self.lbl_sim_stream)
        eec1_id, _ = encode_eec1(0)
        # détail J1939 au survol du badge : l'en-tête reste lisible
        self._eec1_tip = (
            f"ECU simulé : J1939 EEC1 (PGN 0xF004), ID 0x{eec1_id:08X}, {1000 // EEC1_PERIOD_MS} Hz.\n"
            "Régime SPN 190 en 0,125 rpm/bit, brut 0x{raw:04X}.\n"
            "Le STM32 machine passe le régime à inconnu après 1 s sans EEC1.")
        self.lbl_sim_stream.setToolTip(self._eec1_tip.format(raw=rpm_to_raw(0)))

        top = QHBoxLayout()
        top.setSpacing(10)
        self.lbl_sim_rpm = QLabel("0 RPM", objectName="BigMetric")
        self.lbl_sim_pill = pill("ARRÊTÉ")
        self.lbl_sim_attempts = pill("ESSAIS : 0", "muted")
        self.btn_sim_start = self._action_button("Démarrer", "Primary", icon_play("#FFFFFF"))
        self.btn_sim_start.setToolTip("Montée jusqu'au seuil (Pass) ou échecs en boucle sous le seuil (Fail).")
        self.btn_sim_stall = self._action_button("Stall", "Warning")
        self.btn_sim_stall.setToolTip("0 RPM en continu ; Démarrer quitte le mode Stall.")
        self.btn_sim_stop = self._action_button("Arrêter", "Danger", icon_stop("#FFFFFF"))
        self.btn_sim_stop.setToolTip("Coupe l'émission EEC1 (rien sur le bus, pas de 0 RPM).")
        self.btn_sim_reset = QPushButton(objectName="IconBtn")
        self.btn_sim_reset.setIcon(icon_reset("#E5E7EB"))
        self.btn_sim_reset.setIconSize(QSize(15, 15))
        self.btn_sim_reset.setFixedSize(40, 40)
        self.btn_sim_reset.setToolTip("Réinitialiser : émission coupée, essais à 0.")
        top.addWidget(self.lbl_sim_rpm)
        top.addSpacing(6)
        top.addWidget(self.lbl_sim_pill)
        top.addWidget(self.lbl_sim_attempts)
        top.addStretch()
        for w in (self.btn_sim_start, self.btn_sim_stall, self.btn_sim_stop, self.btn_sim_reset):
            top.addWidget(w)
        hero.body.addLayout(top)

        self.cmb_result = QComboBox()
        self.cmb_result.addItem("Pass", True)
        self.cmb_result.addItem("Fail", False)
        self.spin_delay = QDoubleSpinBox()
        self.spin_delay.setRange(0.2, 30.0)
        self.spin_delay.setSingleStep(0.5)
        self.spin_delay.setValue(5.0)
        self.spin_delay.setSuffix(" s")
        self.spin_rpm_threshold = QSpinBox()
        self.spin_rpm_threshold.setRange(100, 5000)
        self.spin_rpm_threshold.setValue(450)
        self.spin_rpm_threshold.setSuffix(" RPM")
        self.spin_rpm_threshold.setToolTip(
            "Pass : le régime atteint puis maintient ce seuil. Fail : il reste en dessous. "
            "Le firmware considère le moteur tournant au-dessus de 500 RPM.")
        settings = QHBoxLayout()
        settings.setSpacing(12)
        settings.addLayout(field("Résultat", self.cmb_result), stretch=1)
        settings.addLayout(field("Durée transition / cycle", self.spin_delay), stretch=1)
        settings.addLayout(field("RPM seuil", self.spin_rpm_threshold), stretch=1)
        hero.body.addLayout(settings)

        lay.addWidget(hero)
        return page

    def _connect_signals(self) -> None:
        self.btn_mode_base.toggled.connect(self._on_role_changed)
        self.btn_start.clicked.connect(lambda: self.mgr.send_start(self._target()))
        self.btn_stop.clicked.connect(lambda: self.mgr.send_stop(self._target()))
        self.cmb_target.currentIndexChanged.connect(self._on_target_changed)
        self.mgr.machine_table_updated.connect(self._refresh_targets)
        self.btn_sim_reset.clicked.connect(self.mgr.sim.reset)
        self.btn_sim_start.clicked.connect(self.mgr.sim.start)
        self.btn_sim_stall.clicked.connect(self.mgr.sim.stall)
        self.btn_sim_stop.clicked.connect(self.mgr.sim.stop)

        for w in [self.cmb_result, self.spin_delay, self.spin_rpm_threshold]:
            if hasattr(w, "valueChanged"):
                w.valueChanged.connect(self._push_sim_settings)
            else:
                w.currentIndexChanged.connect(self._push_sim_settings)

        self.mgr.bus.connection_changed.connect(self._on_bus_connection_changed)
        self.mgr.node_updated.connect(self._on_node_updated)
        self.mgr.activity_event.connect(self._append_feed)
        self.mgr.sim.event_logged.connect(self._append_feed)
        self.mgr.sim.updated.connect(self._on_sim_updated)

        self._set_controls_enabled(self.mgr.bus.connected)
        self._refresh_targets()

    def _target(self) -> int:
        """ID local de la machine choisie, 0 si aucune."""
        data = self.cmb_target.currentData()
        return int(data) if data is not None else 0

    def _refresh_targets(self) -> None:
        # garde la sélection si la machine est toujours appairée
        keep = self._target()
        self.cmb_target.blockSignals(True)
        self.cmb_target.clear()
        for i, mid in enumerate(self.mgr.machine_table):
            if mid:
                self.cmb_target.addItem(self.mgr.node_label(i + 1), i + 1)
        idx = self.cmb_target.findData(keep)
        self.cmb_target.setCurrentIndex(idx if idx >= 0 else (0 if self.cmb_target.count() else -1))
        self.cmb_target.blockSignals(False)
        self._on_target_changed()

    def _on_target_changed(self) -> None:
        self._set_controls_enabled(self.mgr.bus.connected)
        self._refresh_selected_node()

    def _on_role_changed(self, is_base: bool) -> None:
        self.stack.setCurrentIndex(0 if is_base else 1)
        self._push_sim_settings()

    def _push_sim_settings(self) -> None:
        self._apply_sim_settings(self.btn_mode_sim.isChecked())

    def _apply_sim_settings(self, active: bool) -> None:
        self.mgr.sim.apply_settings(
            SimSettings(
                active=active,
                start_delay_s=self.spin_delay.value(),
                should_pass=bool(self.cmb_result.currentData()),
                rpm_threshold=self.spin_rpm_threshold.value(),
            )
        )
        self._refresh_sim_stream()

    def _on_bus_connection_changed(self, connected: bool, _info: str) -> None:
        self._set_controls_enabled(connected)
        self._apply_sim_settings(connected and self.btn_mode_sim.isChecked())
        if not connected:
            self.mgr.sim.stop()
            self._clear_node_display()  # pas de valeurs figées d'une session terminée

    def _refresh_sim_stream(self) -> None:
        if not self.btn_mode_sim.isChecked():
            text, preset = "EEC1 : INACTIF", "muted"
        elif not self.mgr.bus.connected:
            text, preset = "EEC1 : CAN DÉCONNECTÉ", "warn"
        elif self.mgr.sim.streaming:
            text, preset = "EEC1 : EN ÉMISSION", "success"
        else:
            text, preset = "EEC1 : SILENCE", "muted"
        set_pill(self.lbl_sim_stream, text, preset)

    def sync_local_can_id(self) -> None:
        self._push_sim_settings()

    def _on_output_clicked(self, bit: int, name: str, btn: QPushButton, checked: bool) -> None:
        ok = self.mgr.send_output_set(self._target(), out_mask=bit, out_vals=bit if checked else 0)
        if not ok:
            btn.blockSignals(True)
            btn.setChecked(not checked)
            btn.setText(f"{name}\n{'ON' if not checked else 'OFF'}")
            btn.blockSignals(False)
            return
        btn.setText(f"{name}\n{'ON' if checked else 'OFF'}")

    def _refresh_selected_node(self) -> None:
        node = self.mgr.nodes.get(self._target())
        if node:
            self._on_node_updated(node)
        else:
            self._clear_node_display()  # pas l'état de la cible précédente

    def _clear_node_display(self) -> None:
        self.lbl_last_err.setVisible(False)
        set_pill(self.lbl_state_pill, "EN ATTENTE", "neutral")
        self.lbl_cmd_pill.setVisible(False)
        self.lbl_start_pill.setVisible(False)
        self.lbl_start_fail.setVisible(False)
        self.lbl_rf_pill.setText("RF : --")
        self.lbl_base_rpm.setText("-- RPM")
        for _bit, name, btn in self._out_buttons:
            btn.blockSignals(True)
            btn.setChecked(False)
            btn.setText(f"{name}\nOFF")
            btn.blockSignals(False)

    def _set_controls_enabled(self, connected: bool) -> None:
        enabled = connected and self._target() != 0
        self.btn_start.setEnabled(enabled)
        self.btn_stop.setEnabled(enabled)
        self.btn_sim_start.setEnabled(connected and not self.mgr.sim.cranking)
        self.btn_sim_stall.setEnabled(connected and not self.mgr.sim.cranking and not self.mgr.sim.stalling)
        self.btn_sim_stop.setEnabled(connected)
        for _bit, name, btn in self._out_buttons:
            btn.setEnabled(enabled)
            if not enabled:
                btn.blockSignals(True)
                btn.setChecked(False)
                btn.setText(f"{name}\nOFF")
                btn.blockSignals(False)

    def _on_node_updated(self, node: MeshNodeInfo) -> None:
        if node.mesh_id != self._target():
            return
        if node.last_error_code != 0:
            self.lbl_last_err.setText(f"Dernier échec (0x{node.last_error_code:04X}) : {node.last_error_text}")
            self.lbl_last_err.setVisible(True)
        else:
            self.lbl_last_err.setVisible(False)

        text = MACHINE_STATE_LABELS.get(node.state, "INCONNU")
        preset = STATE_PRESETS.get(node.state, "neutral")
        # l'état décrit nos relais : relais coupés et moteur qui tourne = pas par nous
        if node.state in (MachineState.STOPPED, MachineState.START_FAILED) and node.rpm not in (0, RPM_UNKNOWN):
            text, preset = f"{text} · MOTEUR TOURNE (HORS COMMANDE)", "warn"
        if node.lost:
            text, preset = f"PERDU ({text})", "danger"
        set_pill(self.lbl_state_pill, text, preset)

        cmd_preset = {
            CmdStatus.ACKED: "success",
            CmdStatus.REFUSED: "warn",
            CmdStatus.NO_ACK: "danger",
        }.get(node.cmd_status, "muted")
        set_pill(self.lbl_cmd_pill, f"CMD : {fmt_cmd_status(node.cmd_status, node.cmd_result)}", cmd_preset)
        self.lbl_cmd_pill.setVisible(node.cmd_status != CmdStatus.NONE)

        self._show_start(node)

        heard = (node.rssi_dbm, node.snr_db) != (0, 0)  # 0/0 : rien reçu de cette machine
        self.lbl_rf_pill.setText(f"RF : {node.rssi_dbm} dBm · {node.snr_db:+d} dB" if heard else "RF : --")
        self.lbl_base_rpm.setText("-- RPM" if node.rpm == RPM_UNKNOWN else f"{node.rpm} RPM")

        for bit, name, btn in self._out_buttons:
            is_on = bool(node.outputs & bit)
            btn.blockSignals(True)
            btn.setChecked(is_on)
            btn.setText(f"{name}\n{'ON' if is_on else 'OFF'}")
            btn.blockSignals(False)

    def _show_start(self, node: MeshNodeInfo) -> None:
        failed = node.state == MachineState.START_FAILED
        starting = node.state == MachineState.STARTING
        if (starting or failed) and node.start_attempt:
            att = f"{node.start_attempt}/{node.start_max_attempts}"
            if failed:
                text, preset = f"ARRÊTÉ EN {fmt_start_phase(node.start_phase)} · ESSAI {att}", "danger"
            else:
                text, preset = f"ESSAI {att} · {fmt_start_phase(node.start_phase)}", "warn"
            set_pill(self.lbl_start_pill, text, preset)
            self.lbl_start_pill.setVisible(True)
        else:
            self.lbl_start_pill.setVisible(False)

        if (starting or failed) and node.start_fail != StartFail.NONE:
            what = "Cause de l'échec" if failed else "Essai précédent échoué"
            set_pill(self.lbl_start_fail, f"{what} : {fmt_start_fail(node.start_fail)}", "danger" if failed else "warn")
            self.lbl_start_fail.setVisible(True)
        else:
            self.lbl_start_fail.setVisible(False)

    def _on_sim_updated(self, status: str, rpm: int, attempts: int, _pct: int, cranking: bool) -> None:
        self.lbl_sim_rpm.setText(f"{rpm} RPM")
        set_pill(self.lbl_sim_pill, status, SIM_STATUS_PRESETS.get(status, "neutral"))
        self.lbl_sim_attempts.setText(f"ESSAIS : {attempts}")
        self.lbl_sim_stream.setToolTip(self._eec1_tip.format(raw=rpm_to_raw(rpm)))
        self._refresh_sim_stream()
        self.btn_sim_start.setEnabled(self.mgr.bus.connected and not cranking)
        self.btn_sim_stall.setEnabled(self.mgr.bus.connected and not cranking and not self.mgr.sim.stalling)
        self.btn_sim_stop.setEnabled(self.mgr.bus.connected)

    def _append_feed(self, msg: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.txt_feed.appendPlainText(f"[{ts}] {msg}")