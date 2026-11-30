from __future__ import annotations

import csv
import datetime
from typing import List, Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.controller import EchoLinkController
from core.protocol import DecodedFrame


SNIFFER_COLS = ["Heure", "Dir", "COB-ID", "Service", "Node", "DLC", "Données (Hex)", "Décodage"]
MAX_SNIFFER_ROWS = 1000


class CanSnifferPanel(QWidget):
    def __init__(self, controller: EchoLinkController, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.ctrl = controller
        self._paused = False
        self._history: List[DecodedFrame] = []
        self._build_ui()
        self.ctrl.frame_logged.connect(self._on_frame)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        # Barre de filtres & actions
        bar = QHBoxLayout()
        self.cmb_service = QComboBox()
        self.cmb_service.addItems(["TOUS", "RPDO1", "RPDO3", "TPDO1", "TPDO2", "RPDO2", "TPDO3", "TPDO4", "NMT", "HB", "EMCY", "SDO_RX", "SDO_TX", "RAW"])
        self.txt_filter = QLineEdit()
        self.txt_filter.setPlaceholderText("Filtrer texte / COB-ID (ex: 0x201, Mesh#42)...")
        self.btn_pause = QPushButton("Pause")
        self.btn_pause.setCheckable(True)
        self.btn_clear = QPushButton("Vider")
        self.btn_export = QPushButton("Exporter CSV")

        bar.addWidget(QLabel("Service :"))
        bar.addWidget(self.cmb_service)
        bar.addWidget(self.txt_filter, stretch=1)
        bar.addWidget(self.btn_pause)
        bar.addWidget(self.btn_clear)
        bar.addWidget(self.btn_export)
        layout.addLayout(bar)

        # Tableau des trames
        self.table = QTableWidget(0, len(SNIFFER_COLS))
        self.table.setHorizontalHeaderLabels(SNIFFER_COLS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        for col in range(len(SNIFFER_COLS) - 1):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(len(SNIFFER_COLS) - 1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, stretch=1)

        # Barre d'injection SDO rapide
        sdo_box = QGroupBox("Accès rapide CANopen SDO (Lecture / Écriture Object Dictionary)")
        sdo_row = QHBoxLayout(sdo_box)
        self.spin_sdo_node = QSpinBox()
        self.spin_sdo_node.setRange(1, 127)
        self.spin_sdo_node.setValue(1)
        self.txt_sdo_idx = QLineEdit("2000")
        self.txt_sdo_idx.setMaximumWidth(70)
        self.txt_sdo_sub = QLineEdit("00")
        self.txt_sdo_sub.setMaximumWidth(50)
        self.txt_sdo_val = QLineEdit("0")
        self.txt_sdo_val.setMaximumWidth(100)
        self.btn_sdo_rd = QPushButton("SDO Read")
        self.btn_sdo_wr = QPushButton("SDO Write (u32)")

        sdo_row.addWidget(QLabel("Node :"))
        sdo_row.addWidget(self.spin_sdo_node)
        sdo_row.addWidget(QLabel("Index (hex) : 0x"))
        sdo_row.addWidget(self.txt_sdo_idx)
        sdo_row.addWidget(QLabel("Sub : 0x"))
        sdo_row.addWidget(self.txt_sdo_sub)
        sdo_row.addWidget(QLabel("Valeur (dec) :"))
        sdo_row.addWidget(self.txt_sdo_val)
        sdo_row.addWidget(self.btn_sdo_rd)
        sdo_row.addWidget(self.btn_sdo_wr)
        sdo_row.addStretch()
        layout.addWidget(sdo_box)

        # Connexions
        self.btn_pause.toggled.connect(self._toggle_pause)
        self.btn_clear.clicked.connect(self._clear_all)
        self.btn_export.clicked.connect(self._export_csv)
        self.cmb_service.currentTextChanged.connect(self._rebuild_view)
        self.txt_filter.textChanged.connect(self._rebuild_view)
        self.btn_sdo_rd.clicked.connect(self._send_sdo_read)
        self.btn_sdo_wr.clicked.connect(self._send_sdo_write)

    def _toggle_pause(self, checked: bool) -> None:
        self._paused = checked
        self.btn_pause.setText("Reprendre" if checked else "Pause")

    def _clear_all(self) -> None:
        self._history.clear()
        self.table.setRowCount(0)

    def _matches_filter(self, frame: DecodedFrame) -> bool:
        srv = self.cmb_service.currentText()
        if srv != "TOUS" and frame.func_name != srv:
            return False
        q = self.txt_filter.text().strip().lower()
        if not q:
            return True
        haystack = f"0x{frame.arb_id:03x} {frame.func_name} {frame.summary} {frame.raw_data.hex(' ')}".lower()
        return q in haystack

    def _on_frame(self, frame: DecodedFrame) -> None:
        self._history.append(frame)
        if len(self._history) > MAX_SNIFFER_ROWS:
            self._history.pop(0)
        if self._paused or not self._matches_filter(frame):
            return
        self._append_row(frame)

    def _append_row(self, frame: DecodedFrame) -> None:
        if self.table.rowCount() >= MAX_SNIFFER_ROWS:
            self.table.removeRow(0)
        row = self.table.rowCount()
        self.table.insertRow(row)
        t_str = datetime.datetime.fromtimestamp(frame.timestamp).strftime("%H:%M:%S.%f")[:-3]
        vals = [
            t_str,
            frame.direction,
            f"0x{frame.arb_id:03X}",
            frame.func_name,
            str(frame.canopen_node_id),
            str(frame.dlc),
            frame.raw_data.hex(" ").upper(),
            frame.summary,
        ]
        bg = QColor("#1b2a38") if frame.direction == "TX" else QColor("#1e2620")
        for col, text in enumerate(vals):
            item = QTableWidgetItem(text)
            item.setBackground(bg)
            if col in (0, 1, 2, 3, 4, 5):
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, col, item)
        self.table.scrollToBottom()

    def _rebuild_view(self) -> None:
        self.table.setRowCount(0)
        for frame in self._history:
            if self._matches_filter(frame):
                self._append_row(frame)

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exporter log CANopen", "echolink_can_log.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(SNIFFER_COLS)
            for f in self._history:
                t_str = datetime.datetime.fromtimestamp(f.timestamp).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                writer.writerow([t_str, f.direction, f"0x{f.arb_id:03X}", f.func_name, f.canopen_node_id, f.dlc, f.raw_data.hex(" ").upper(), f.summary])

    def _send_sdo_read(self) -> None:
        try:
            idx = int(self.txt_sdo_idx.text(), 16)
            sub = int(self.txt_sdo_sub.text(), 16)
            self.ctrl.send_sdo_read(self.spin_sdo_node.value(), idx, sub)
        except ValueError:
            self.ctrl.status_toast.emit("Index/Subindex SDO invalide (format hex attendu).")

    def _send_sdo_write(self) -> None:
        try:
            idx = int(self.txt_sdo_idx.text(), 16)
            sub = int(self.txt_sdo_sub.text(), 16)
            val = int(self.txt_sdo_val.text(), 10)
            self.ctrl.send_sdo_write(self.spin_sdo_node.value(), idx, sub, val)
        except ValueError:
            self.ctrl.status_toast.emit("Paramètres SDO invalides.")