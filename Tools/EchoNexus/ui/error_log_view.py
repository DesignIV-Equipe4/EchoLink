from __future__ import annotations

import csv
from typing import List, Optional

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.manager import EchoLinkManager
from protocols.canopen import EmcyLogPayload
from protocols.error_codes import ErrModule, ErrSeverity
from ui.icons import icon_clear, icon_export
from ui.theme import ROW_TINTS

ERR_COLS = ["Heure RTC (Base)", "Source", "Sévérité", "Domaine", "Module", "Code", "Détail", "Description"]
MAX_ERR_ROWS = 1000

_SEV_TINTS = {
    ErrSeverity.INFO: ROW_TINTS["INFO"],
    ErrSeverity.WARN: ROW_TINTS["WARN"],
    ErrSeverity.ERROR: ROW_TINTS["ERROR"],
    ErrSeverity.FATAL: ROW_TINTS["FATAL"],
}


class ErrorLogView(QWidget):
    count_changed = Signal(int)

    def __init__(self, mgr: EchoLinkManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.mgr = mgr
        self._entries: List[EmcyLogPayload] = []
        self._build_ui()
        self.mgr.emcy_received.connect(self._on_emcy)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 0)
        root.setSpacing(10)

        card = QFrame(objectName="Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("Journal d'erreurs HW / SW", objectName="Title"))
        bar.addStretch()

        self.cmb_dom = QComboBox()
        self.cmb_dom.addItems(["TOUS", "HW", "SW"])

        self.cmb_sev = QComboBox()
        self.cmb_sev.addItems(["TOUTES"] + [s.name for s in ErrSeverity])

        self.cmb_mod = QComboBox()
        self.cmb_mod.addItems(["TOUS"] + [m.name for m in ErrModule])

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText("Filtrer (#1, BASE, RPM, 0x6A01)...")
        self.txt_search.setMaximumWidth(210)

        self.btn_clear = QPushButton(" Vider")
        self.btn_clear.setIcon(icon_clear())
        self.btn_clear.setIconSize(QSize(13, 13))
        self.btn_csv = QPushButton(" CSV")
        self.btn_csv.setIcon(icon_export())
        self.btn_csv.setIconSize(QSize(13, 13))

        for w in (self.cmb_dom, self.cmb_sev, self.cmb_mod, self.txt_search, self.btn_clear, self.btn_csv):
            bar.addWidget(w)
        lay.addLayout(bar)

        self.tbl = QTableWidget(0, len(ERR_COLS))
        self.tbl.setHorizontalHeaderLabels(ERR_COLS)
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        hdr = self.tbl.horizontalHeader()
        for c in range(len(ERR_COLS) - 1):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(len(ERR_COLS) - 1, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl, stretch=1)

        root.addWidget(card, stretch=1)

        self.cmb_dom.currentTextChanged.connect(self._rebuild)
        self.cmb_sev.currentTextChanged.connect(self._rebuild)
        self.cmb_mod.currentTextChanged.connect(self._rebuild)
        self.txt_search.textChanged.connect(self._rebuild)
        self.btn_clear.clicked.connect(self._clear)
        self.btn_csv.clicked.connect(self._export_csv)

    def _matches(self, e: EmcyLogPayload) -> bool:
        d = e.decoded
        if self.cmb_dom.currentText() != "TOUS" and d.domain_name != self.cmb_dom.currentText():
            return False
        if self.cmb_sev.currentText() != "TOUTES" and d.severity_name != self.cmb_sev.currentText():
            return False
        if self.cmb_mod.currentText() != "TOUS" and d.module_name != self.cmb_mod.currentText():
            return False
        q = self.txt_search.text().strip().lower()
        if q:
            hay = f"{self.mgr.node_label(e.source_node_id)} {d.module_name} {d.severity_name} 0x{e.error_code:04x} {e.full_description}".lower()
            if q not in hay:
                return False
        return True

    def _on_emcy(self, e: EmcyLogPayload) -> None:
        self._entries.append(e)
        if len(self._entries) > MAX_ERR_ROWS:
            self._entries.pop(0)
        if self._matches(e):
            self._append_row(e)
        self.count_changed.emit(len(self._entries))

    def _append_row(self, e: EmcyLogPayload) -> None:
        if self.tbl.rowCount() >= MAX_ERR_ROWS:
            self.tbl.removeRow(0)
        r = self.tbl.rowCount()
        self.tbl.insertRow(r)
        d = e.decoded
        vals = [
            e.rtc_str,
            self.mgr.node_label(e.source_node_id),
            d.severity_name,
            d.domain_name,
            d.module_name,
            f"0x{e.error_code:04X}",
            f"0x{e.detail_lo:02X}",
            e.full_description,
        ]
        tint = _SEV_TINTS.get(d.severity_id, ROW_TINTS["DEFAULT"])
        for c, txt in enumerate(vals):
            item = QTableWidgetItem(txt)
            item.setBackground(tint)
            if c < len(ERR_COLS) - 1:
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.tbl.setItem(r, c, item)
        self.tbl.scrollToBottom()

    def _rebuild(self) -> None:
        self.tbl.setRowCount(0)
        for e in self._entries:
            if self._matches(e):
                self._append_row(e)

    def _clear(self) -> None:
        self._entries.clear()
        self.mgr.error_logs.clear()
        self.tbl.setRowCount(0)
        self.count_changed.emit(0)

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Exporter journal d'erreurs", "echolink_errors.csv", "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(ERR_COLS)
            for e in self._entries:
                d = e.decoded
                w.writerow([
                    e.rtc_str, self.mgr.node_label(e.source_node_id), d.severity_name, d.domain_name,
                    d.module_name, f"0x{e.error_code:04X}", f"0x{e.detail_lo:02X}", e.full_description,
                ])