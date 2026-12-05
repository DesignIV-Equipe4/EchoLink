from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.manager import EchoLinkManager
from protocols.canopen import MACHINE_TABLE_SIZE
from ui.widgets import CONTROL_HEIGHT, Card, Column, make_table, pill, set_pill, table_item

COLS = [Column("ID local", 90), Column("ID machine (hex)", 0), Column("ID machine (déc.)", 0)]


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

        card = Card("Appairage des machines")
        self.lbl_state = pill("NON CONNECTÉ", "muted")
        self.btn_read = QPushButton("Relire la table")
        self.btn_read.setFixedHeight(CONTROL_HEIGHT)
        card.add_left(self.lbl_state)
        card.add_right(self.btn_read)

        hint = QLabel(
            "La base n'accepte que les machines de cette table. ID machine : inscrit sur le boîtier ; "
            "un ID déjà appairé quitte son ancien emplacement.",
            objectName="Muted",
        )
        hint.setWordWrap(True)
        card.body.addWidget(hint)

        self.tbl = make_table(COLS, rows=MACHINE_TABLE_SIZE)
        self.tbl.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        card.body.addWidget(self.tbl, stretch=1)

        form = QHBoxLayout()
        form.setSpacing(8)
        self.spin_local = QSpinBox()
        self.spin_local.setRange(1, MACHINE_TABLE_SIZE)
        self.spin_local.setPrefix("#")
        self.spin_local.setMinimumWidth(70)
        self.txt_machine = QLineEdit()
        self.txt_machine.setPlaceholderText("ID machine : décimal ou 0x…")
        self.btn_set = QPushButton("Appairer", objectName="Primary")
        self.btn_delete = QPushButton("Supprimer")
        self.btn_clear = QPushButton("Tout effacer", objectName="Danger")
        for w in (self.spin_local, self.txt_machine, self.btn_set, self.btn_delete, self.btn_clear):
            w.setFixedHeight(CONTROL_HEIGHT)
        form.addWidget(QLabel("ID local", objectName="Muted"))
        form.addWidget(self.spin_local)
        form.addWidget(self.txt_machine, stretch=1)
        form.addWidget(self.btn_set)
        form.addWidget(self.btn_delete)
        form.addWidget(self.btn_clear)
        card.body.addLayout(form)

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
                self.tbl.setItem(i, c, table_item(txt))
        if not self.mgr.bus.connected:
            set_pill(self.lbl_state, "NON CONNECTÉ", "muted")
        elif self.mgr.table_loaded:
            used = sum(1 for m in self.mgr.machine_table if m)
            set_pill(self.lbl_state, f"{used} / {MACHINE_TABLE_SIZE} APPAIRÉES", "muted")
        else:
            set_pill(self.lbl_state, "TABLE NON LUE", "warn")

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
