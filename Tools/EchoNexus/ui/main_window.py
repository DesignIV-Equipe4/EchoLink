from __future__ import annotations

import platform
from typing import List

from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.can_bus import CanDevice, scan_innomaker
from core.manager import BaseStationInfo, EchoLinkManager
from protocols.canopen import BITRATES, INNOMAKER_BACKENDS
from ui.control_view import ControlView
from ui.debug_view import DebugView
from ui.error_log_view import ErrorLogView
from ui.pairing_view import PairingView
from ui.icons import icon_refresh
from ui.theme import STYLESHEET, led_style


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("EchoNexus")
        self.setFixedSize(1080, 800)
        self.setStyleSheet(STYLESHEET)

        self.mgr = EchoLinkManager(self)
        self._devices: List[CanDevice] = []
        self._build_ui()
        self._connect_signals()
        self._scan()

    def _build_ui(self) -> None:
        root_w = QWidget()
        self.setCentralWidget(root_w)
        root = QVBoxLayout(root_w)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(10)

        # ---- En-tête InnoMaker USB2CAN ----
        header = QFrame(objectName="Card")
        hl = QHBoxLayout(header)
        hl.setContentsMargins(14, 10, 14, 10)
        hl.setSpacing(8)

        # Voyant LED circulaire
        self.led = QFrame()
        self.led.setFixedSize(10, 10)
        self._set_led(False)

        title = QLabel("EchoLink", objectName="Title")

        self.cmb_backend = QComboBox()
        self.cmb_backend.addItems(INNOMAKER_BACKENDS)
        self.cmb_backend.setCurrentText("socketcan" if platform.system() == "Linux" else "candle")
        self.cmb_backend.setFixedHeight(34)
        self.cmb_backend.setMinimumWidth(100)

        self.cmb_dev = QComboBox()
        self.cmb_dev.setEditable(True)
        self.cmb_dev.setFixedHeight(34)
        self.cmb_dev.setMinimumWidth(200)

        self.btn_scan = QPushButton(objectName="IconBtn")
        self.btn_scan.setIcon(icon_refresh("#D1D5DB"))
        self.btn_scan.setIconSize(QSize(15, 15))
        self.btn_scan.setFixedSize(34, 34)
        self.btn_scan.setToolTip("Scanner les dongles InnoMaker")

        self.cmb_bitrate = QComboBox()
        for br in BITRATES:
            self.cmb_bitrate.addItem(f"{br // 1000} kbps", br)
        self.cmb_bitrate.setCurrentIndex(2)
        self.cmb_bitrate.setFixedHeight(34)
        self.cmb_bitrate.setMinimumWidth(105)

        self.spin_node = QSpinBox()
        self.spin_node.setRange(1, 127)
        self.spin_node.setValue(1)
        self.spin_node.setPrefix("CAN #")
        self.spin_node.setFixedHeight(34)
        self.spin_node.setMinimumWidth(100)

        self.btn_conn = QPushButton("Connecter", objectName="Success")
        self.btn_conn.setFixedHeight(34)
        self.btn_conn.setMinimumWidth(112)

        hl.addWidget(self.led)
        hl.addSpacing(2)
        hl.addWidget(title)
        hl.addStretch()
        hl.addWidget(self.cmb_backend)
        hl.addWidget(self.cmb_dev)
        hl.addWidget(self.btn_scan)
        hl.addWidget(self.cmb_bitrate)
        hl.addWidget(self.spin_node)
        hl.addWidget(self.btn_conn)
        root.addWidget(header)

        # ---- 2 Onglets ----
        self.tabs = QTabWidget()
        self.control_view = ControlView(self.mgr)
        self.debug_view = DebugView(self.mgr)
        self.error_view = ErrorLogView(self.mgr)
        self.pairing_view = PairingView(self.mgr)
        self.tabs.addTab(self.control_view, "Contrôle")
        self.tabs.addTab(self.pairing_view, "Appairage")
        self.tabs.addTab(self.debug_view, "Débogage Mesh && CAN")
        self.tabs.addTab(self.error_view, "Erreurs (0)")
        root.addWidget(self.tabs, stretch=1)

    def _set_led(self, connected: bool) -> None:
        self.led.setStyleSheet(led_style(connected))

    def _connect_signals(self) -> None:
        self.btn_scan.clicked.connect(self._scan)
        self.cmb_backend.currentTextChanged.connect(lambda _: self._scan())
        self.btn_conn.clicked.connect(self._toggle_conn)
        self.spin_node.valueChanged.connect(self._on_can_id_changed)
        self.mgr.bus.connection_changed.connect(self._on_conn_changed)
        self.mgr.base_info_updated.connect(self._on_device_role_updated)
        self.mgr.toast.connect(lambda m: self.statusBar().showMessage(m, 4500))
        self.error_view.count_changed.connect(lambda n: self.tabs.setTabText(2, f"Erreurs ({n})"))
        self._on_device_role_updated(self.mgr.base_info)

    def _on_device_role_updated(self, info: BaseStationInfo) -> None:
        pairing_index = self.tabs.indexOf(self.pairing_view)
        if pairing_index < 0:
            return
        is_base = info.has_telemetry and info.is_base
        pairing_was_active = self.tabs.currentWidget() is self.pairing_view
        self.tabs.setTabEnabled(pairing_index, is_base)
        if not is_base and pairing_was_active:
            self.tabs.setCurrentWidget(self.control_view)

    def _scan(self) -> None:
        backend = self.cmb_backend.currentText()
        self._devices = scan_innomaker(backend)
        self.cmb_dev.clear()
        if self._devices:
            for d in self._devices:
                self.cmb_dev.addItem(d.label, d)
        else:
            self.cmb_dev.addItem("can0" if backend == "socketcan" else "0", None)

    def _on_can_id_changed(self, val: int) -> None:
        self.mgr.local_can_id = val
        self.mgr.table_loaded = False  # autre nœud CAN : table à relire
        self.mgr.machine_table_updated.emit()
        self.control_view.sync_local_can_id()

    def _toggle_conn(self) -> None:
        if self.mgr.bus.connected:
            self.mgr.bus.disconnect_device()
            return
        backend = self.cmb_backend.currentText()
        br = int(self.cmb_bitrate.currentData())
        dev = self.cmb_dev.currentData()
        if isinstance(dev, CanDevice):
            self.mgr.bus.connect_device(backend, dev.channel, br, dev.kwargs)
        else:
            self.mgr.bus.connect_device(backend, self.cmb_dev.currentText().strip(), br)

    def _on_conn_changed(self, ok: bool, info: str) -> None:
        self._set_led(ok)
        self.btn_conn.setText("Déconnecter" if ok else "Connecter")
        self.btn_conn.setObjectName("Danger" if ok else "Success")
        self.btn_conn.style().unpolish(self.btn_conn)
        self.btn_conn.style().polish(self.btn_conn)
        for w in [self.cmb_backend, self.cmb_dev, self.btn_scan, self.cmb_bitrate]:
            w.setEnabled(not ok)
        self.statusBar().showMessage(info, 4000)

    def closeEvent(self, event) -> None:
        self.mgr.bus.disconnect_device()
        super().closeEvent(event)