from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.manager import EchoLinkManager
from protocols.canopen import MACHINE_TABLE_SIZE

COLS = ["ID local", "ID machine (hex)", "ID machine (déc.)"]


def parse_machine_id(text: str) -> Optional[int]:
    """Décimal (comme affiché au boot du firmware) ou hex avec préfixe 0x."""
    t = text.strip().replace("_", "")
    try:
        val = int(t, 16) if t.lower().startswith("0x") else int(t, 10)
    except ValueError:
        return None
    return val if 1 <= val <= 0xFFFFFFFF else None


class PairingView(QWidget):
    def __init__(self, mgr: EchoLinkManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.mgr = mgr
        self._build_ui()
        self.mgr.machine_table_updated.connect(self._refresh)
        self._refresh()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 0)
        root.setSpacing(10)

        card = QFrame(objectName="Card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("Appairage machines (base)", objectName="Title"))
        bar.addStretch()
        self.lbl_state = QLabel("", objectName="Muted")
        bar.addWidget(self.lbl_state)
        self.btn_read = QPushButton("Relire")
        bar.addWidget(self.btn_read)
        lay.addLayout(bar)

        hint = QLabel(
            "Seules les machines de cette table sont acceptées par la base. "
            "L'id machine est un entier 32 bits (1..4294967295) et inscrit sur le boitier du module EchoLink. "
            "L'id local est un entier 1..16 qui définit le mapping de la machine sur la base localement. "
            "Réassigner un ID machine le retire de son ancien emplacement.",
            objectName="Muted",
        )
        hint.setWordWrap(True)
        lay.addWidget(hint)

        self.tbl = QTableWidget(MACHINE_TABLE_SIZE, len(COLS))
        self.tbl.setHorizontalHeaderLabels(COLS)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.verticalHeader().setDefaultSectionSize(27)  # 16 lignes sans défilement
        self.tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        hdr = self.tbl.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.tbl, stretch=1)

        form = QHBoxLayout()
        form.setSpacing(8)
        self.spin_local = QSpinBox()
        self.spin_local.setRange(1, MACHINE_TABLE_SIZE)
        self.spin_local.setMinimumWidth(70)
        self.txt_machine = QLineEdit()
        self.txt_machine.setPlaceholderText("décimal ou 0x...")
        self.btn_set = QPushButton("Appairer", objectName="Primary")
        self.btn_delete = QPushButton("Supprimer")
        self.btn_clear = QPushButton("Tout effacer", objectName="Danger")
        form.addWidget(QLabel(f"ID local (1–{MACHINE_TABLE_SIZE})", objectName="Muted"))
        form.addWidget(self.spin_local)
        form.addSpacing(6)
        form.addWidget(QLabel("ID machine", objectName="Muted"))
        form.addWidget(self.txt_machine, stretch=1)
        form.addWidget(self.btn_set)
        form.addWidget(self.btn_delete)
        form.addWidget(self.btn_clear)
        lay.addLayout(form)

        root.addWidget(card, stretch=1)

        self.btn_read.clicked.connect(self.mgr.table_read)
        self.btn_set.clicked.connect(self._on_set)
        self.btn_delete.clicked.connect(lambda: self.mgr.table_delete(self.spin_local.value()))
        self.btn_clear.clicked.connect(self._on_clear)
        self.txt_machine.returnPressed.connect(self._on_set)
        self.tbl.itemSelectionChanged.connect(self._on_row_selected)

    def reset(self) -> None:
        self.tbl.clearSelection()
        self.spin_local.setValue(1)
        self.txt_machine.clear()
        self._refresh()

    def _refresh(self) -> None:
        for i, mid in enumerate(self.mgr.machine_table):
            vals = [f"#{i + 1}", f"0x{mid:08X}" if mid else "--", str(mid) if mid else "--"]
            for c, txt in enumerate(vals):
                item = QTableWidgetItem(txt)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.tbl.setItem(i, c, item)
        if not self.mgr.bus.connected:
            self.lbl_state.setText("Non connecté")
        elif self.mgr.table_loaded:
            used = sum(1 for m in self.mgr.machine_table if m)
            self.lbl_state.setText(f"{used}/{MACHINE_TABLE_SIZE} appairées")
        else:
            self.lbl_state.setText("Table non lue")

    def _on_row_selected(self) -> None:
        rows = self.tbl.selectionModel().selectedRows()
        if not rows:
            return
        i = rows[0].row()
        self.spin_local.setValue(i + 1)
        mid = self.mgr.machine_table[i]
        self.txt_machine.setText(str(mid) if mid else "")

    def _on_set(self) -> None:
        mid = parse_machine_id(self.txt_machine.text())
        if mid is None:
            self.mgr.toast.emit("ID machine invalide (1..4294967295, décimal ou 0x hex).")
            return
        self.mgr.table_set(self.spin_local.value(), mid)

    def _on_clear(self) -> None:
        ans = QMessageBox.question(
            self, "Tout effacer", "Effacer toute la table des machines sur la base ?"
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.mgr.table_clear()
