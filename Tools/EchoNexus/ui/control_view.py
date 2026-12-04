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

from core.manager import EchoLinkManager, MeshNodeInfo
from core.simulator import SimSettings
from protocols.canopen import CmdStatus, MACHINE_TABLE_SIZE, MachineState, OUTPUT_DEFS, RPM_UNKNOWN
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
        self._sim_out_pills: list[tuple[int, str, QLabel]] = []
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

        self.lbl_rf_pill = QLabel("RF : -- dBm")
        self.lbl_rf_pill.setStyleSheet(pill_preset("muted"))

        top.addWidget(lbl_target)
        top.addWidget(self.cmb_target)
        top.addSpacing(6)
        top.addWidget(self.lbl_state_pill)
        top.addWidget(self.lbl_cmd_pill)
        top.addStretch()
        top.addWidget(self.lbl_rf_pill)
        hl.addLayout(top)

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
        self.lbl_sim_attempts = QLabel("Essais : 0", objectName="Muted")

        self.btn_sim_reset = QPushButton("  Réinitialiser")
        self.btn_sim_reset.setIcon(icon_reset("#E5E7EB"))
        self.btn_sim_reset.setIconSize(QSize(14, 14))
        self.btn_sim_reset.setFixedHeight(34)

        top.addWidget(self.lbl_sim_rpm)
        top.addSpacing(6)
        top.addWidget(self.lbl_sim_pill)
        top.addWidget(self.lbl_sim_attempts)
        top.addStretch()
        top.addWidget(self.btn_sim_reset)
        hl.addLayout(top)

        self.sim_progress = QProgressBar()
        self.sim_progress.setRange(0, 100)
        self.sim_progress.setTextVisible(False)
        hl.addWidget(self.sim_progress)

        # 4 voyants des 4 pins de sortie
        pills_row = QHBoxLayout()
        pills_row.setSpacing(8)
        for bit, name, _ in OUTPUT_DEFS:
            p = QLabel(f"{name}: OFF")
            p.setStyleSheet(pill_preset("muted"))
            self._sim_out_pills.append((bit, name, p))
            pills_row.addWidget(p)
        pills_row.addStretch()
        hl.addLayout(pills_row)
        lay.addWidget(hero)

        # Carte paramètres
        cfg_card = QFrame(objectName="Card")
        cl = QHBoxLayout(cfg_card)
        cl.setContentsMargins(18, 14, 18, 16)
        cl.setSpacing(12)

        self.cmb_attempts = QComboBox()
        self.cmb_attempts.addItem("1 essai (succès direct)", 1)
        self.cmb_attempts.addItem("2 essais (échec 1er, succès 2e)", 2)
        self.cmb_attempts.addItem("Échec permanent", 0)
        self.cmb_attempts.setCurrentIndex(1)
        self.cmb_attempts.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.cmb_attempts.setMinimumWidth(240)

        self.spin_delay = QDoubleSpinBox()
        self.spin_delay.setRange(0.2, 15.0)
        self.spin_delay.setSingleStep(0.5)
        self.spin_delay.setValue(2.0)
        self.spin_delay.setSuffix(" s")

        self.spin_thresh = QSpinBox()
        self.spin_thresh.setRange(100, 5000)
        self.spin_thresh.setValue(600)
        self.spin_thresh.setSuffix(" RPM")

        self.spin_ok_rpm = QSpinBox()
        self.spin_ok_rpm.setRange(200, 5000)
        self.spin_ok_rpm.setValue(1250)
        self.spin_ok_rpm.setSuffix(" RPM")

        self.spin_fail_rpm = QSpinBox()
        self.spin_fail_rpm.setRange(0, 2000)
        self.spin_fail_rpm.setValue(180)
        self.spin_fail_rpm.setSuffix(" RPM")

        for lbl, w, stretch in [
            ("Scénario", self.cmb_attempts, 2),
            ("Délai", self.spin_delay, 1),
            ("Seuil", self.spin_thresh, 1),
            ("RPM OK", self.spin_ok_rpm, 1),
            ("RPM Fail", self.spin_fail_rpm, 1),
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

        for w in [self.cmb_attempts, self.spin_delay, self.spin_thresh, self.spin_ok_rpm, self.spin_fail_rpm]:
            if hasattr(w, "valueChanged"):
                w.valueChanged.connect(self._push_sim_settings)
            else:
                w.currentIndexChanged.connect(self._push_sim_settings)

        self.mgr.bus.connection_changed.connect(lambda ok, _: self._set_controls_enabled(ok))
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
        self.mgr.sim.apply_settings(
            SimSettings(
                active=self.btn_mode_sim.isChecked(),
                canopen_node_id=self.mgr.local_can_id,
                start_delay_s=self.spin_delay.value(),
                attempts_to_start=int(self.cmb_attempts.currentData()),
                rpm_threshold=self.spin_thresh.value(),
                running_rpm=self.spin_ok_rpm.value(),
                fail_rpm=self.spin_fail_rpm.value(),
            )
        )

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
        if node.lost:
            text, preset = f"PERDU ({text})", "danger"
        self.lbl_state_pill.setText(text)
        self.lbl_state_pill.setStyleSheet(pill_preset(preset))

        cmd_preset = "success" if node.cmd_status == CmdStatus.ACKED else ("danger" if node.cmd_status == CmdStatus.NO_ACK else "muted")
        self.lbl_cmd_pill.setText(f"CMD : {node.cmd_status.name}")
        self.lbl_cmd_pill.setStyleSheet(pill_preset(cmd_preset))

        self.lbl_rf_pill.setText(f"RF : {node.rssi_dbm} dBm · {node.snr_db:+d} dB")
        self.lbl_base_rpm.setText("-- RPM" if node.rpm == RPM_UNKNOWN else f"{node.rpm} RPM")

        for bit, name, btn in self._out_buttons:
            is_on = bool(node.outputs & bit)
            btn.blockSignals(True)
            btn.setChecked(is_on)
            btn.setText(f"{name}\n{'ON' if is_on else 'OFF'}")
            btn.blockSignals(False)

    def _on_sim_updated(self, status: str, rpm: int, attempts: int, pct: int, outputs: int) -> None:
        self.lbl_sim_rpm.setText(f"{rpm} RPM")
        self.lbl_sim_pill.setText(status)
        preset = "success" if "DÉMARRÉ" in status else ("danger" if "ÉCHEC" in status else ("warn" if "DÉMARRAGE" in status else "neutral"))
        self.lbl_sim_pill.setStyleSheet(pill_preset(preset))
        self.lbl_sim_attempts.setText(f"Essais : {attempts}")
        self.sim_progress.setValue(pct)

        for bit, name, lbl in self._sim_out_pills:
            on = bool(outputs & bit)
            lbl.setText(f"{name}: {'ON' if on else 'OFF'}")
            lbl.setStyleSheet(pill_preset("success_bright" if on else "muted"))

    def _append_feed(self, msg: str) -> None:
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.txt_feed.appendPlainText(f"[{ts}] {msg}")