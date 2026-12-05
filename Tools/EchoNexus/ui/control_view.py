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
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.manager import BaseStationInfo, EchoLinkManager, MeshNodeInfo
from core.simulator import EEC1_PERIOD_MS, SimSettings
from protocols.canopen import (
    CmdStatus,
    MACHINE_TABLE_SIZE,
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
from ui.theme import pill_preset


STATE_VISUALS = {
    MachineState.STOPPED: ("ARRÊTÉ", "neutral"),
    MachineState.STARTING: ("DÉMARRAGE...", "warn"),
    MachineState.RUNNING: ("DÉMARRÉ", "success"),
    MachineState.START_FAILED: ("ÉCHEC DÉMARRAGE", "danger"),
    MachineState.STOPPING: ("ARRÊT EN COURS", "warn"),
    MachineState.STOP_FAILED: ("ÉCHEC ARRÊT", "danger"),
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

        # ---- Sélecteur de rôle ----
        role_row = QHBoxLayout()
        role_card = QFrame(objectName="SegContainer")
        rc_lay = QHBoxLayout(role_card)
        rc_lay.setContentsMargins(5, 5, 5, 5)
        rc_lay.setSpacing(6)

        self.btn_mode_base = QPushButton("Poste Base", objectName="SegBtn")
        self.btn_mode_sim = QPushButton("Poste Simulateur", objectName="SegBtn")
        for b in (self.btn_mode_base, self.btn_mode_sim):
            b.setCheckable(True)
            b.setFixedHeight(32)
            b.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.btn_mode_base.setChecked(True)

        grp = QButtonGroup(self)
        grp.addButton(self.btn_mode_base, 0)
        grp.addButton(self.btn_mode_sim, 1)

        rc_lay.addWidget(self.btn_mode_base)
        rc_lay.addWidget(self.btn_mode_sim)
        role_row.addWidget(role_card)
        role_row.addStretch()
        root.addLayout(role_row)

        # ---- Poste de base actuel (télémétrie du nœud local) ----
        self.base_card = BaseInfoCard(self.mgr)
        root.addWidget(self.base_card)

        # ---- Pages Base / Simulateur ----
        self.stack = QStackedWidget()
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        self.stack.addWidget(self._build_base_page())
        self.stack.addWidget(self._build_sim_page())
        root.addWidget(self.stack, stretch=0)

        # ---- Journal d'activité ----
        feed_card = QFrame(objectName="Card")
        fl = QVBoxLayout(feed_card)
        fl.setContentsMargins(16, 12, 16, 14)
        fl.setSpacing(8)
        fl.addWidget(QLabel("Activité récente", objectName="Muted"))
        self.txt_feed = QPlainTextEdit()
        self.txt_feed.setReadOnly(True)
        self.txt_feed.setMinimumHeight(80)
        fl.addWidget(self.txt_feed, stretch=1)
        root.addWidget(feed_card, stretch=1)

    def _build_base_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        # Carte principale : Cible + Verdict + RPM + Actions
        hero = QFrame(objectName="Card")
        hl = QVBoxLayout(hero)
        hl.setContentsMargins(18, 16, 18, 16)
        hl.setSpacing(14)
        self.lbl_last_err = QLabel("")
        self.lbl_last_err.setStyleSheet(pill_preset("danger"))
        self.lbl_last_err.setVisible(False)
        hl.addWidget(self.lbl_last_err)

        top = QHBoxLayout()
        top.setSpacing(10)
        lbl_target = QLabel("Machine cible", objectName="Muted")

        # machines appairées sur la base (onglet Appairage), donnée = ID local 1..16
        self.cmb_target = QComboBox()
        self.cmb_target.setPlaceholderText("Aucune machine appairée")
        self.cmb_target.setFixedHeight(32)
        self.cmb_target.setMinimumWidth(200)

        self.lbl_state_pill = QLabel("EN ATTENTE")
        self.lbl_state_pill.setStyleSheet(pill_preset("neutral"))

        self.lbl_cmd_pill = QLabel("CMD : --")
        self.lbl_cmd_pill.setStyleSheet(pill_preset("muted"))

        # démarrage : essai / phase, visible pendant STARTING et après START_FAILED
        self.lbl_start_pill = QLabel("")
        self.lbl_start_pill.setVisible(False)

        self.lbl_rf_pill = QLabel("RF : -- dBm")
        self.lbl_rf_pill.setStyleSheet(pill_preset("muted"))

        top.addWidget(lbl_target)
        top.addWidget(self.cmb_target)
        top.addSpacing(6)
        top.addWidget(self.lbl_state_pill)
        top.addWidget(self.lbl_cmd_pill)
        top.addWidget(self.lbl_start_pill)
        top.addStretch()
        top.addWidget(self.lbl_rf_pill)
        hl.addLayout(top)

        # cause du dernier essai échoué de ce démarrage
        self.lbl_start_fail = QLabel("")
        self.lbl_start_fail.setVisible(False)
        hl.addWidget(self.lbl_start_fail)

        mid = QHBoxLayout()
        mid.setSpacing(10)
        self.lbl_base_rpm = QLabel("-- RPM", objectName="BigMetric")

        self.btn_start = QPushButton("  Démarrer (ENGINE_START)", objectName="Primary")
        self.btn_start.setIcon(icon_play("#FFFFFF"))
        self.btn_start.setIconSize(QSize(13, 13))
        self.btn_start.setFixedHeight(40)

        self.btn_stop = QPushButton("  Arrêter (STOP)", objectName="Danger")
        self.btn_stop.setIcon(icon_stop("#FFFFFF"))
        self.btn_stop.setIconSize(QSize(12, 12))
        self.btn_stop.setFixedHeight(40)

        mid.addWidget(self.lbl_base_rpm)
        mid.addStretch()
        mid.addWidget(self.btn_start)
        mid.addWidget(self.btn_stop)
        hl.addLayout(mid)
        lay.addWidget(hero)

        # Carte Sorties fonctionnelles (STARTER, KEY_ON, HORN, WARNING_LIGHT)
        out_card = QFrame(objectName="Card")
        ol = QVBoxLayout(out_card)
        ol.setContentsMargins(18, 14, 18, 16)
        ol.setSpacing(10)
        ol.addWidget(QLabel("Contrôle manuel des sorties relais", objectName="Muted"))

        out_row = QHBoxLayout()
        out_row.setSpacing(10)
        for bit, name, _ in OUTPUT_DEFS:
            btn = QPushButton(f"{name}\nOFF", objectName="IoTile")
            btn.setCheckable(True)
            btn.setFixedHeight(60)
            btn.clicked.connect(lambda checked, b=bit, n=name, button=btn: self._on_output_clicked(b, n, button, checked))
            self._out_buttons.append((bit, name, btn))
            out_row.addWidget(btn)
        ol.addLayout(out_row)
        lay.addWidget(out_card)
        return page

    def _build_sim_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        hero = QFrame(objectName="Card")
        hl = QVBoxLayout(hero)
        hl.setContentsMargins(18, 16, 18, 16)
        hl.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.lbl_sim_rpm = QLabel("0 RPM", objectName="BigMetric")
        self.lbl_sim_pill = QLabel("ARRÊTÉ")
        self.lbl_sim_pill.setStyleSheet(pill_preset("neutral"))
        self.lbl_sim_attempts = QLabel("Lancements : 0", objectName="Muted")

        self.btn_sim_start = QPushButton("  Démarrer moteur", objectName="Primary")
        self.btn_sim_start.setIcon(icon_play("#FFFFFF"))
        self.btn_sim_start.setIconSize(QSize(13, 13))
        self.btn_sim_start.setFixedHeight(40)
        self.btn_sim_start.setToolTip("Lance la montée vers le seuil ou les transitions d'échec en boucle.")

        self.btn_sim_stop = QPushButton("  Arrêter moteur", objectName="Danger")
        self.btn_sim_stop.setIcon(icon_stop("#FFFFFF"))
        self.btn_sim_stop.setIconSize(QSize(12, 12))
        self.btn_sim_stop.setFixedHeight(40)
        self.btn_sim_stop.setToolTip("Régime à 0 RPM.")

        self.btn_sim_stall = QPushButton("  Stall", objectName="Warning")
        self.btn_sim_stall.setFixedHeight(40)
        self.btn_sim_stall.setToolTip("Émet 0 RPM en continu. Démarrer moteur interrompt le mode Stall.")

        self.btn_sim_reset = QPushButton(objectName="IconBtn")
        self.btn_sim_reset.setIcon(icon_reset("#E5E7EB"))
        self.btn_sim_reset.setIconSize(QSize(15, 15))
        self.btn_sim_reset.setFixedSize(40, 40)
        self.btn_sim_reset.setToolTip("Réinitialiser : 0 RPM, compteur d'essais à 0.")

        top.addWidget(self.lbl_sim_rpm)
        top.addSpacing(6)
        top.addWidget(self.lbl_sim_pill)
        top.addWidget(self.lbl_sim_attempts)
        top.addStretch()
        top.addWidget(self.btn_sim_start)
        top.addWidget(self.btn_sim_stall)
        top.addWidget(self.btn_sim_stop)
        top.addWidget(self.btn_sim_reset)
        hl.addLayout(top)

        self.sim_progress = QProgressBar()
        self.sim_progress.setRange(0, 100)
        self.sim_progress.setTextVisible(False)
        hl.addWidget(self.sim_progress)

        # trame envoyée en continu au STM32 machine (rien n'est lu en retour)
        info_row = QHBoxLayout()
        info_row.setSpacing(8)
        self.lbl_sim_stream = QLabel("EEC1 : INACTIF")
        self.lbl_sim_stream.setStyleSheet(pill_preset("muted"))
        info_row.addWidget(self.lbl_sim_stream)
        info_row.addStretch()
        eec1_id, _ = encode_eec1(0)
        self.lbl_sim_j1939 = QLabel(objectName="Muted")
        self.lbl_sim_j1939.setToolTip(
            "ECU simulé : J1939 EEC1 (PGN 0xF004), régime SPN 190 en 0,125 rpm/bit.\n"
            "Le STM32 machine passe le régime à inconnu après 1 s sans EEC1.")
        self._eec1_head = f"J1939 EEC1 · ID 0x{eec1_id:08X} · {1000 // EEC1_PERIOD_MS} Hz"
        self.lbl_sim_j1939.setText(f"{self._eec1_head} · brut 0x{rpm_to_raw(0):04X}")
        info_row.addWidget(self.lbl_sim_j1939)
        hl.addLayout(info_row)
        lay.addWidget(hero)

        # Carte paramètres
        cfg_card = QFrame(objectName="Card")
        cl = QHBoxLayout(cfg_card)
        cl.setContentsMargins(18, 14, 18, 16)
        cl.setSpacing(12)

        self.cmb_result = QComboBox()
        self.cmb_result.addItem("Pass", True)
        self.cmb_result.addItem("Fail", False)
        self.cmb_result.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.cmb_result.setMinimumWidth(120)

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
            "En Pass, le régime atteint puis maintient ce seuil. En Fail, il reste en dessous. "
            "Le firmware détecte le moteur tournant au-dessus de 500 RPM."
        )

        for lbl, w, stretch in [
            ("Résultat", self.cmb_result, 1),
            ("Durée transition / cycle", self.spin_delay, 2),
            ("RPM seuil", self.spin_rpm_threshold, 1),
        ]:
            w.setFixedHeight(34)
            col = QVBoxLayout()
            col.setSpacing(5)
            col.addWidget(QLabel(lbl, objectName="Muted"))
            col.addWidget(w)
            cl.addLayout(col, stretch=stretch)

        lay.addWidget(cfg_card)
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
        self.base_card.setVisible(True)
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

    def _refresh_sim_stream(self) -> None:
        if not self.btn_mode_sim.isChecked():
            text, preset = "EEC1 : INACTIF", "muted"
        elif not self.mgr.bus.connected:
            text, preset = "EEC1 : CAN DÉCONNECTÉ", "warn"
        else:
            text, preset = "EEC1 : EN ÉMISSION", "success"
        self.lbl_sim_stream.setText(text)
        self.lbl_sim_stream.setStyleSheet(pill_preset(preset))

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
        self.lbl_state_pill.setText("EN ATTENTE")
        self.lbl_state_pill.setStyleSheet(pill_preset("neutral"))
        self.lbl_cmd_pill.setText("CMD : --")
        self.lbl_cmd_pill.setStyleSheet(pill_preset("muted"))
        self.lbl_start_pill.setVisible(False)
        self.lbl_start_fail.setVisible(False)
        self.lbl_rf_pill.setText("RF : -- dBm")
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

        text, preset = STATE_VISUALS.get(node.state, ("INCONNU", "neutral"))
        # l'état décrit nos relais : relais coupés et moteur qui tourne = pas par nous
        if node.state in (MachineState.STOPPED, MachineState.START_FAILED) and node.rpm not in (0, RPM_UNKNOWN):
            text, preset = f"{text} · MOTEUR TOURNE (HORS COMMANDE)", "warn"
        if node.lost:
            text, preset = f"PERDU ({text})", "danger"
        self.lbl_state_pill.setText(text)
        self.lbl_state_pill.setStyleSheet(pill_preset(preset))

        cmd_preset = {
            CmdStatus.ACKED: "success",
            CmdStatus.REFUSED: "warn",
            CmdStatus.NO_ACK: "danger",
        }.get(node.cmd_status, "muted")
        self.lbl_cmd_pill.setText(f"CMD : {fmt_cmd_status(node.cmd_status, node.cmd_result)}")
        self.lbl_cmd_pill.setStyleSheet(pill_preset(cmd_preset))

        self._show_start(node)

        self.lbl_rf_pill.setText(f"RF : {node.rssi_dbm} dBm · {node.snr_db:+d} dB")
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
            self.lbl_start_pill.setText(text)
            self.lbl_start_pill.setStyleSheet(pill_preset(preset))
            self.lbl_start_pill.setVisible(True)
        else:
            self.lbl_start_pill.setVisible(False)

        if (starting or failed) and node.start_fail != StartFail.NONE:
            what = "Cause de l'échec" if failed else "Essai précédent échoué"
            self.lbl_start_fail.setText(f"{what} : {fmt_start_fail(node.start_fail)}")
            self.lbl_start_fail.setStyleSheet(pill_preset("danger" if failed else "warn"))
            self.lbl_start_fail.setVisible(True)
        else:
            self.lbl_start_fail.setVisible(False)

    def _on_sim_updated(self, status: str, rpm: int, attempts: int, pct: int, cranking: bool) -> None:
        self.lbl_sim_rpm.setText(f"{rpm} RPM")
        self.lbl_sim_pill.setText(status)
        preset = "success" if "DÉMARRÉ" in status else ("danger" if "ÉCHEC" in status else ("warn" if "DÉMARRAGE" in status else "neutral"))
        self.lbl_sim_pill.setStyleSheet(pill_preset(preset))
        self.lbl_sim_attempts.setText(f"Essais : {attempts}")
        self.sim_progress.setValue(pct)
        self.lbl_sim_j1939.setText(f"{self._eec1_head} · brut 0x{rpm_to_raw(rpm):04X}")
        self.btn_sim_start.setEnabled(self.mgr.bus.connected and not cranking)
        self.btn_sim_stall.setEnabled(self.mgr.bus.connected and not cranking and not self.mgr.sim.stalling)
        self.btn_sim_stop.setEnabled(self.mgr.bus.connected)

    def _append_feed(self, msg: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.txt_feed.appendPlainText(f"[{ts}] {msg}")