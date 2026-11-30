from __future__ import annotations

import platform
from typing import List

from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from config.canopen_od import INNOMAKER_INTERFACES, SUPPORTED_BITRATES
from core.can_driver import DetectedCanDevice, scan_innomaker_devices
from core.controller import EchoLinkController
from ui.can_sniffer_panel import CanSnifferPanel
from ui.demo_panel import DemoPanel
from ui.mesh_debug_panel import MeshDebugPanel


DARK_STYLESHEET = """
QMainWindow, QWidget { background-color: #0d1117; color: #e6edf3; font-family: 'Segoe UI', sans-serif; }
QGroupBox { border: 1px solid #30363d; border-radius: 6px; margin-top: 10px; padding-top: 12px; font-weight: bold; }
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 5px; color: #58a6ff; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QTableWidget {
    background-color: #161b22; border: 1px solid #30363d; border-radius: 4px; padding: 4px; color: #e6edf3;
}
QHeaderView::section { background-color: #21262d; color: #c9d1d9; padding: 5px; border: 1px solid #30363d; }
QPushButton { background-color: #21262d; border: 1px solid #30363d; border-radius: 5px; padding: 6px 12px; }
QPushButton:hover { background-color: #30363d; }
QTabBar::tab { background: #161b22; padding: 8px 16px; border: 1px solid #30363d; border-bottom: none; }
QTabBar::tab:selected { background: #21262d; color: #58a6ff; font-weight: bold; }
"""


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("EchoLink — Interface CANopen / LoRa Mesh (InnoMaker USB2CAN)")
        self.resize(1320, 860)
        self.setStyleSheet(DARK_STYLESHEET)

        self.ctrl = EchoLinkController(self)
        self._detected_devices: List[DetectedCanDevice] = []
        self._build_ui()
        self._connect_signals()
        self._scan_devices()

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        # ---- Barre de connexion InnoMaker USB2CAN ----
        conn_bar = QHBoxLayout()

        self.cmb_iface = QComboBox()
        self.cmb_iface.addItems(INNOMAKER_INTERFACES)
        if platform.system() == "Linux":
            self.cmb_iface.setCurrentText("socketcan")
        else:
            self.cmb_iface.setCurrentText("gs_usb")

        self.cmb_device = QComboBox()
        self.cmb_device.setEditable(True)
        self.cmb_device.setMinimumWidth(240)

        self.btn_scan = QPushButton("Scanner")

        self.cmb_bitrate = QComboBox()
        for br in SUPPORTED_BITRATES:
            self.cmb_bitrate.addItem(f"{br // 1000} kbps", br)
        self.cmb_bitrate.setCurrentIndex(2)  # 500 kbps

        self.spin_master_can_id = QSpinBox()
        self.spin_master_can_id.setRange(1, 127)
        self.spin_master_can_id.setValue(1)

        self.btn_connect = QPushButton("Connecter")
        self.btn_connect.setStyleSheet("background-color: #238636; font-weight: bold;")
        self.lbl_conn_status = QLabel("Déconnecté")

        conn_bar.addWidget(QLabel("Backend InnoMaker :"))
        conn_bar.addWidget(self.cmb_iface)
        conn_bar.addWidget(QLabel("Dongle / Canal :"))
        conn_bar.addWidget(self.cmb_device)
        conn_bar.addWidget(self.btn_scan)
        conn_bar.addWidget(QLabel("Débit :"))
        conn_bar.addWidget(self.cmb_bitrate)
        conn_bar.addWidget(QLabel("Node ID STM32 local :"))
        conn_bar.addWidget(self.spin_master_can_id)
        conn_bar.addWidget(self.btn_connect)
        conn_bar.addWidget(self.lbl_conn_status)
        conn_bar.addStretch()
        root.addLayout(conn_bar)

        # ---- Onglets ----
        self.tabs = QTabWidget()
        self.demo_panel = DemoPanel(self.ctrl)
        self.mesh_panel = MeshDebugPanel(self.ctrl)
        self.sniffer_panel = CanSnifferPanel(self.ctrl)

        self.tabs.addTab(self.demo_panel, "Démo & Contrôle (Moteur / IO1–IO4)")
        self.tabs.addTab(self.mesh_panel, "Debug Mesh LoRa & BMS")
        self.tabs.addTab(self.sniffer_panel, "Sniffer CANopen")
        root.addWidget(self.tabs, stretch=1)

    def _connect_signals(self) -> None:
        self.btn_scan.clicked.connect(self._scan_devices)
        self.cmb_iface.currentTextChanged.connect(lambda _: self._scan_devices())
        self.btn_connect.clicked.connect(self._toggle_connection)
        self.spin_master_can_id.valueChanged.connect(self._on_master_id_changed)
        self.ctrl.driver.connection_changed.connect(self._on_conn_changed)
        self.ctrl.status_toast.connect(lambda msg: self.statusBar().showMessage(msg, 5000))

    def _scan_devices(self) -> None:
        iface = self.cmb_iface.currentText()
        self._detected_devices = scan_innomaker_devices(iface)
        self.cmb_device.clear()

        if self._detected_devices:
            for dev in self._detected_devices:
                self.cmb_device.addItem(dev.label, dev)
            self.statusBar().showMessage(f"{len(self._detected_devices)} dongle(s) InnoMaker détecté(s).", 3000)
        else:
            fallback = "can0" if iface == "socketcan" else "0"
            self.cmb_device.addItem(fallback, None)
            self.statusBar().showMessage("Aucun dongle détecté automatiquement (saisie manuelle possible).", 3000)

    def _on_master_id_changed(self, val: int) -> None:
        self.ctrl.master_canopen_id = val

    def _toggle_connection(self) -> None:
        if self.ctrl.driver.is_connected:
            self.ctrl.driver.disconnect_bus()
            return

        iface = self.cmb_iface.currentText()
        bitrate = int(self.cmb_bitrate.currentData())
        selected = self.cmb_device.currentData()

        if isinstance(selected, DetectedCanDevice):
            self.ctrl.driver.connect_bus(iface, selected.channel, bitrate, selected.extra_kwargs)
        else:
            self.ctrl.driver.connect_bus(iface, self.cmb_device.currentText().strip(), bitrate)

    def _on_conn_changed(self, connected: bool, info: str) -> None:
        self.lbl_conn_status.setText(info)
        self.cmb_iface.setEnabled(not connected)
        self.cmb_device.setEnabled(not connected)
        self.btn_scan.setEnabled(not connected)
        self.cmb_bitrate.setEnabled(not connected)
        if connected:
            self.btn_connect.setText("Déconnecter")
            self.btn_connect.setStyleSheet("background-color: #da3633; font-weight: bold;")
        else:
            self.btn_connect.setText("Connecter")
            self.btn_connect.setStyleSheet("background-color: #238636; font-weight: bold;")

    def closeEvent(self, event) -> None:
        self.ctrl.driver.disconnect_bus()
        super().closeEvent(event)