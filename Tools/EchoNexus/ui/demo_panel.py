from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from config.canopen_od import IO_ALL_MASK, MeshCommand, MeshResultStatus, NmtCommand
from core.controller import EchoLinkController
from core.engine_simulator import SimulatorConfig
from core.protocol import MeshResultPayload, format_io_bits


PIPELINE_LABELS = [
    "1. PC A (CAN)",
    "2. STM32 A",
    "3. Mesh LoRa",
    "4. STM32 B",
    "5. PC B (Sim)",
    "6. Verdict",
]


class DemoPanel(QWidget):
    def __init__(self, controller: EchoLinkController, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.ctrl = controller
        self._step_labels: list[QLabel] = []
        self._remote_io_badges: list[QLabel] = []
        self._remote_io_checks: list[QCheckBox] = []
        self._sim_io_badges: list[QLabel] = []
        self._build_ui()
        self._connect_signals()
        self._push_sim_config()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        pipe_box = QGroupBox("Chaîne d'exécution temps réel")
        pipe_layout = QHBoxLayout(pipe_box)
        for text in PIPELINE_LABELS:
            lbl = QLabel(text)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(self._step_style("idle"))
            self._step_labels.append(lbl)
            pipe_layout.addWidget(lbl)
        root.addWidget(pipe_box)

        columns = QHBoxLayout()
        columns.addWidget(self._build_initiator_group(), stretch=1)
        columns.addWidget(self._build_simulator_group(), stretch=1)
        root.addLayout(columns, stretch=1)

    def _build_initiator_group(self) -> QGroupBox:
        box = QGroupBox("Poste Initiateur (PC A -> STM32 A)")
        layout = QVBoxLayout(box)
        form = QFormLayout()

        self.spin_target_mesh = QSpinBox()
        self.spin_target_mesh.setRange(0, 255)
        self.spin_target_mesh.setValue(42)

        self.spin_master_thresh = QSpinBox()
        self.spin_master_thresh.setRange(100, 5000)
        self.spin_master_thresh.setSingleStep(50)
        self.spin_master_thresh.setValue(600)
        self.spin_master_thresh.setSuffix(" RPM")

        self.spin_timeout = QSpinBox()
        self.spin_timeout.setRange(1000, 30000)
        self.spin_timeout.setSingleStep(500)
        self.spin_timeout.setValue(6000)
        self.spin_timeout.setSuffix(" ms")

        form.addRow("ID Nœud cible Mesh (0–255) :", self.spin_target_mesh)
        form.addRow("Seuil RPM démarrage :", self.spin_master_thresh)
        form.addRow("Timeout commande :", self.spin_timeout)
        layout.addLayout(form)

        # Boutons Moteur & Réseau
        btn_row = QHBoxLayout()
        self.btn_start_req = QPushButton("ENGINE_START_REQUEST")
        self.btn_start_req.setStyleSheet("background-color: #1f6feb; font-weight: bold; padding: 8px;")
        self.btn_stop_req = QPushButton("ENGINE_STOP")
        self.btn_ping = QPushButton("Ping Mesh")
        self.btn_nmt_start = QPushButton("NMT Start All")
        btn_row.addWidget(self.btn_start_req)
        btn_row.addWidget(self.btn_stop_req)
        btn_row.addWidget(self.btn_ping)
        btn_row.addWidget(self.btn_nmt_start)
        layout.addLayout(btn_row)

        # ---- Bloc IO1..IO4 ----
        io_box = QGroupBox("Requêtes changement d'état IO1 – IO4 (Mesh distant)")
        io_layout = QVBoxLayout(io_box)
        grid = QGridLayout()

        for i in range(4):
            io_num = i + 1
            bit = 1 << i

            lbl_name = QLabel(f"IO{io_num}")
            lbl_name.setStyleSheet("font-weight: bold;")

            badge = QLabel("INCONNU")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setMinimumWidth(75)
            badge.setStyleSheet(self._io_badge_style(None))
            self._remote_io_badges.append(badge)

            btn_on = QPushButton(f"IO{io_num} ON")
            btn_on.setStyleSheet("background-color: #1f6feb;")
            btn_on.clicked.connect(lambda _=False, b=bit: self._send_single_io(b, b))

            btn_off = QPushButton(f"IO{io_num} OFF")
            btn_off.clicked.connect(lambda _=False, b=bit: self._send_single_io(b, 0))

            chk_batch = QCheckBox("ON (lot)")
            self._remote_io_checks.append(chk_batch)

            grid.addWidget(lbl_name, i, 0)
            grid.addWidget(badge, i, 1)
            grid.addWidget(btn_on, i, 2)
            grid.addWidget(btn_off, i, 3)
            grid.addWidget(chk_batch, i, 4)

        io_layout.addLayout(grid)

        io_batch_row = QHBoxLayout()
        self.btn_apply_all_io = QPushButton("Appliquer IO1–IO4 (1 trame)")
        self.btn_get_io = QPushButton("Lire état IO1–IO4 (GET)")
        io_batch_row.addWidget(self.btn_apply_all_io)
        io_batch_row.addWidget(self.btn_get_io)
        io_layout.addLayout(io_batch_row)
        layout.addWidget(io_box)

        # Bandeau de verdict
        self.lbl_verdict = QLabel("EN ATTENTE D'UNE COMMANDE")
        self.lbl_verdict.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_verdict.setStyleSheet(
            "background-color: #2d333b; border-radius: 6px; padding: 12px; font-size: 14px; font-weight: bold;"
        )
        layout.addWidget(self.lbl_verdict)

        self.lbl_verdict_details = QLabel("Détails : --")
        self.lbl_verdict_details.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.lbl_verdict_details)

        layout.addStretch()
        return box

    def _build_simulator_group(self) -> QGroupBox:
        box = QGroupBox("Simulateur d'Engin & IO (PC B connecté au STM32 B)")
        layout = QVBoxLayout(box)
        form = QFormLayout()

        self.chk_sim_enabled = QCheckBox("Activer la réponse automatique (à cocher uniquement sur PC B)")
        self.chk_sim_enabled.setChecked(False)

        self.spin_sim_can_id = QSpinBox()
        self.spin_sim_can_id.setRange(1, 127)
        self.spin_sim_can_id.setValue(1)

        self.spin_sim_delay = QDoubleSpinBox()
        self.spin_sim_delay.setRange(0.2, 15.0)
        self.spin_sim_delay.setSingleStep(0.5)
        self.spin_sim_delay.setValue(2.0)
        self.spin_sim_delay.setSuffix(" s")

        self.cmb_scenario = QComboBox()
        self.cmb_scenario.addItem("1 demande -> Succès immédiat", 1)
        self.cmb_scenario.addItem("2 demandes -> Échec au 1er essai, succès au 2e", 2)
        self.cmb_scenario.addItem("Échec permanent (simule panne)", 0)
        self.cmb_scenario.setCurrentIndex(1)

        self.spin_sim_thresh = QSpinBox()
        self.spin_sim_thresh.setRange(100, 5000)
        self.spin_sim_thresh.setValue(600)
        self.spin_sim_thresh.setSuffix(" RPM")

        self.spin_success_rpm = QSpinBox()
        self.spin_success_rpm.setRange(200, 6000)
        self.spin_success_rpm.setValue(1250)
        self.spin_success_rpm.setSuffix(" RPM")

        self.spin_fail_rpm = QSpinBox()
        self.spin_fail_rpm.setRange(0, 2000)
        self.spin_fail_rpm.setValue(180)
        self.spin_fail_rpm.setSuffix(" RPM")

        form.addRow(self.chk_sim_enabled)
        form.addRow("CANopen Node ID local (STM32 B) :", self.spin_sim_can_id)
        form.addRow("Temps de démarrage simulé :", self.spin_sim_delay)
        form.addRow("Scénario d'essai :", self.cmb_scenario)
        form.addRow("Seuil RPM local :", self.spin_sim_thresh)
        form.addRow("RPM envoyé si succès :", self.spin_success_rpm)
        form.addRow("RPM envoyé si échec :", self.spin_fail_rpm)
        layout.addLayout(form)

        # Voyants IO locaux simulés (PC B)
        sim_io_row = QHBoxLayout()
        sim_io_row.addWidget(QLabel("IO locaux simulés :"))
        for i in range(4):
            lbl = QLabel(f"IO{i + 1}: OFF")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(self._io_badge_style(False))
            self._sim_io_badges.append(lbl)
            sim_io_row.addWidget(lbl)
        layout.addLayout(sim_io_row)

        self.lbl_sim_state = QLabel("État : ARRÊTÉ (OFF) | 0 RPM | Essais : 0")
        self.lbl_sim_state.setStyleSheet("font-weight: bold;")
        self.progress_crank = QProgressBar()
        self.progress_crank.setRange(0, 100)
        self.btn_reset_sim = QPushButton("Réinitialiser moteur / compteur d'essais")

        layout.addWidget(self.lbl_sim_state)
        layout.addWidget(self.progress_crank)
        layout.addWidget(self.btn_reset_sim)

        self.txt_sim_log = QPlainTextEdit()
        self.txt_sim_log.setReadOnly(True)
        self.txt_sim_log.setMaximumHeight(120)
        layout.addWidget(self.txt_sim_log)
        return box

    def _connect_signals(self) -> None:
        self.btn_start_req.clicked.connect(lambda: self._trigger_engine_cmd(MeshCommand.ENGINE_START_REQUEST))
        self.btn_stop_req.clicked.connect(lambda: self._trigger_engine_cmd(MeshCommand.ENGINE_STOP_REQUEST))
        self.btn_ping.clicked.connect(lambda: self._trigger_engine_cmd(MeshCommand.MESH_PING))
        self.btn_nmt_start.clicked.connect(lambda: self.ctrl.send_nmt(NmtCommand.START_REMOTE_NODE, 0))
        self.btn_apply_all_io.clicked.connect(self._send_batch_io)
        self.btn_get_io.clicked.connect(self._send_get_io)
        self.btn_reset_sim.clicked.connect(self.ctrl.simulator.reset_engine)

        for widget in [
            self.chk_sim_enabled,
            self.spin_sim_can_id,
            self.spin_sim_delay,
            self.cmb_scenario,
            self.spin_sim_thresh,
            self.spin_success_rpm,
            self.spin_fail_rpm,
        ]:
            if hasattr(widget, "valueChanged"):
                widget.valueChanged.connect(self._push_sim_config)
            elif hasattr(widget, "stateChanged"):
                widget.stateChanged.connect(self._push_sim_config)
            elif hasattr(widget, "currentIndexChanged"):
                widget.currentIndexChanged.connect(self._push_sim_config)

        self.ctrl.result_received.connect(self._on_result)
        self.ctrl.pipeline_step_changed.connect(self._on_pipeline_step)
        self.ctrl.simulator.state_changed.connect(self._on_sim_state)
        self.ctrl.simulator.io_state_changed.connect(self._on_sim_io_state)
        self.ctrl.simulator.log_message.connect(self.txt_sim_log.appendPlainText)

    def _push_sim_config(self) -> None:
        cfg = SimulatorConfig(
            enabled=self.chk_sim_enabled.isChecked(),
            local_canopen_id=self.spin_sim_can_id.value(),
            start_delay_s=self.spin_sim_delay.value(),
            required_attempts=int(self.cmb_scenario.currentData()),
            rpm_threshold=self.spin_sim_thresh.value(),
            success_rpm=self.spin_success_rpm.value(),
            fail_rpm=self.spin_fail_rpm.value(),
        )
        self.ctrl.configure_simulator(cfg)

    def _trigger_engine_cmd(self, cmd: MeshCommand) -> None:
        self._reset_pipeline()
        ok = self.ctrl.send_engine_command(
            cmd_id=cmd,
            target_mesh_id=self.spin_target_mesh.value(),
            rpm_threshold=self.spin_master_thresh.value(),
            timeout_ms=self.spin_timeout.value(),
        )
        if ok:
            self._set_pending_banner(f"ENVOI {cmd.name} -> Mesh#{self.spin_target_mesh.value()}...")

    def _send_single_io(self, io_mask: int, io_values: int) -> None:
        self._reset_pipeline()
        ok = self.ctrl.send_io_set_request(
            target_mesh_id=self.spin_target_mesh.value(),
            io_mask=io_mask,
            io_values=io_values,
            timeout_ms=self.spin_timeout.value(),
        )
        if ok:
            self._set_pending_banner(
                f"IO_SET ({format_io_bits(io_values, io_mask)}) -> Mesh#{self.spin_target_mesh.value()}..."
            )

    def _send_batch_io(self) -> None:
        values = 0
        for i, chk in enumerate(self._remote_io_checks):
            if chk.isChecked():
                values |= 1 << i
        self._send_single_io(IO_ALL_MASK, values)

    def _send_get_io(self) -> None:
        self._reset_pipeline()
        ok = self.ctrl.send_io_get_request(
            target_mesh_id=self.spin_target_mesh.value(),
            timeout_ms=self.spin_timeout.value(),
        )
        if ok:
            self._set_pending_banner(f"IO_GET -> Mesh#{self.spin_target_mesh.value()}...")

    def _set_pending_banner(self, text: str) -> None:
        self.lbl_verdict.setText(text)
        self.lbl_verdict.setStyleSheet(
            "background-color: #9e6a03; border-radius: 6px; padding: 12px; font-size: 14px; font-weight: bold;"
        )

    def _on_result(self, res: MeshResultPayload) -> None:
        if res.status_code == MeshResultStatus.START_SUCCESS:
            color, text = "#238636", f"RÉUSSITE — Mesh#{res.remote_mesh_id} DÉMARRÉ"
            details = f"RPM reçu : {res.reported_rpm} | Essais : {res.attempt_count} | RTT : {res.roundtrip_ms} ms"
        elif res.status_code == MeshResultStatus.IO_UPDATED:
            color, text = "#238636", f"IO MIS À JOUR — Mesh#{res.remote_mesh_id}"
            details = f"{format_io_bits(res.actual_io_state, IO_ALL_MASK)} | RTT : {res.roundtrip_ms} ms"
            if res.remote_mesh_id == self.spin_target_mesh.value():
                self._update_remote_io_badges(res.actual_io_state)
        elif res.status_code == MeshResultStatus.FORWARDED_TO_MESH:
            color, text = "#1f6feb", f"EN TRANSIT MESH LoRa -> Mesh#{res.remote_mesh_id}..."
            details = f"Séquence #{res.seq_num}"
        else:
            color, text = "#da3633", f"ÉCHEC — {res.status_code.name} (Mesh#{res.remote_mesh_id})"
            details = f"RPM : {res.reported_rpm} | Essais : {res.attempt_count} | RTT : {res.roundtrip_ms} ms"

        self.lbl_verdict.setText(text)
        self.lbl_verdict.setStyleSheet(
            f"background-color: {color}; border-radius: 6px; padding: 12px; font-size: 14px; font-weight: bold;"
        )
        self.lbl_verdict_details.setText(details)

    def _update_remote_io_badges(self, io_state: int) -> None:
        for i, badge in enumerate(self._remote_io_badges):
            is_on = bool(io_state & (1 << i))
            badge.setText("ON" if is_on else "OFF")
            badge.setStyleSheet(self._io_badge_style(is_on))
            self._remote_io_checks[i].setChecked(is_on)

    def _on_sim_io_state(self, io_state: int) -> None:
        for i, lbl in enumerate(self._sim_io_badges):
            is_on = bool(io_state & (1 << i))
            lbl.setText(f"IO{i + 1}: {'ON' if is_on else 'OFF'}")
            lbl.setStyleSheet(self._io_badge_style(is_on))

    def _on_sim_state(self, label: str, rpm: int, attempts: int, pct: int) -> None:
        self.lbl_sim_state.setText(f"État : {label} | {rpm} RPM | Essais : {attempts}")
        self.progress_crank.setValue(pct)

    def _reset_pipeline(self) -> None:
        for lbl in self._step_labels:
            lbl.setStyleSheet(self._step_style("idle"))

    def _on_pipeline_step(self, step_idx: int, _text: str) -> None:
        for idx, lbl in enumerate(self._step_labels):
            mode = "done" if idx < step_idx else ("active" if idx == step_idx else "idle")
            lbl.setStyleSheet(self._step_style(mode))

    @staticmethod
    def _step_style(mode: str) -> str:
        colors = {"idle": "#2d333b", "active": "#1f6feb", "done": "#238636"}
        return f"background-color: {colors[mode]}; border-radius: 5px; padding: 8px; font-weight: bold;"

    @staticmethod
    def _io_badge_style(state: Optional[bool]) -> str:
        if state is True:
            return "background-color: #238636; border-radius: 4px; padding: 4px; font-weight: bold;"
        if state is False:
            return "background-color: #30363d; border-radius: 4px; padding: 4px; font-weight: bold;"
        return "background-color: #21262d; color: #8b949e; border-radius: 4px; padding: 4px;"