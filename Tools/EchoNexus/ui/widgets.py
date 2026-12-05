"""Briques communes de l'interface : carte, tableau, badge, journal."""
from __future__ import annotations

import csv
import datetime
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Deque, List, Optional, Sequence, Tuple

from PySide6.QtCore import QEvent, QObject, QSize, Qt, QTimer, Signal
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
    QSizePolicy,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from ui.icons import icon_clear, icon_export, icon_pause, icon_play
from ui.theme import pill_preset

CARD_MARGINS = (16, 12, 16, 14)
CARD_SPACING = 10
ROW_HEIGHT = 26
CONTROL_HEIGHT = 34


class Card(QFrame):
    """Carte : en-tête (titre, widgets à gauche puis à droite) et corps vertical."""

    def __init__(self, title: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, objectName="Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(*CARD_MARGINS)
        self.body.setSpacing(CARD_SPACING)
        self.header = QHBoxLayout()
        self.header.setSpacing(8)
        if title:
            self.header.addWidget(QLabel(title, objectName="Title"))
        self.header.addStretch()
        self.body.addLayout(self.header)

    def add_left(self, w: QWidget) -> None:
        """Après le titre."""
        self.header.insertWidget(self.header.count() - 1, w)

    def add_right(self, w: QWidget) -> None:
        self.header.addWidget(w)


@dataclass(frozen=True)
class Column:
    title: str
    width: int = 0          # 0 = colonne extensible
    centered: bool = True


def make_table(columns: Sequence[Column], rows: int = 0) -> QTableWidget:
    """Tableau en lecture seule, sélection par ligne, largeurs fixes (sauf colonnes à 0)."""
    tbl = QTableWidget(rows, len(columns))
    tbl.setHorizontalHeaderLabels([c.title for c in columns])
    tbl.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    tbl.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # pas de cadre de cellule courante
    tbl.verticalHeader().setVisible(False)
    tbl.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)
    hdr = tbl.horizontalHeader()
    hdr.setHighlightSections(False)
    # largeurs fixes : ResizeToContents recalculerait tout le tableau à chaque ligne
    for c, col in enumerate(columns):
        if col.width:
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Interactive)
            tbl.setColumnWidth(c, col.width)
        else:
            hdr.setSectionResizeMode(c, QHeaderView.ResizeMode.Stretch)
    return tbl


def table_item(text: str, centered: bool = True, tint: Optional[QColor] = None) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    if centered:
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
    else:
        item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    if tint is not None:
        item.setBackground(tint)
    return item


def pill(text: str = "", preset: str = "neutral") -> QLabel:
    lbl = QLabel(text)
    lbl.setStyleSheet(pill_preset(preset))
    # hauteur du texte : pas étiré par un voisin plus haut dans l'en-tête
    lbl.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    return lbl


def set_pill(lbl: QLabel, text: str, preset: str) -> None:
    lbl.setText(text)
    lbl.setStyleSheet(pill_preset(preset))


def field(caption: str, w: QWidget) -> QVBoxLayout:
    """Libellé discret au-dessus d'un champ de saisie."""
    w.setFixedHeight(CONTROL_HEIGHT)
    col = QVBoxLayout()
    col.setSpacing(5)
    col.addWidget(QLabel(caption, objectName="Muted"))
    col.addWidget(w)
    return col


class FitStack(QStackedWidget):
    """Pile qui prend la hauteur de la page affichée, pas celle de la plus haute."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.currentChanged.connect(lambda _: self.updateGeometry())

    def sizeHint(self) -> QSize:
        w = self.currentWidget()
        return w.sizeHint() if w else super().sizeHint()

    def minimumSizeHint(self) -> QSize:
        w = self.currentWidget()
        return w.minimumSizeHint() if w else super().minimumSizeHint()


# ---- Journal ----

@dataclass
class LogEntry:
    timestamp: float        # heure PC de réception
    values: List[str]       # textes des cellules, figés à la réception (colonne 0 = heure PC)
    tint: QColor
    tags: Tuple[str, ...]   # valeurs reconnues par les filtres déroulants
    detail: Any = None      # données de l'infobulle, rendue seulement au survol


class LogPanel(Card):
    """Journal : titre + compteur, filtres, recherche, pause, vider, export CSV.

    Garde les max_rows dernières entrées. Chaque liste de filters donne un menu déroulant
    dont le 1er élément veut dire « tout ».
    """

    count_changed = Signal(int)
    cleared = Signal()

    def __init__(self, title: str, columns: Sequence[Column], filters: Sequence[Sequence[str]],
                 search_hint: str, csv_name: str, max_rows: int = 800,
                 tooltip_fn: Optional[Callable[[LogEntry], str]] = None,
                 parent: Optional[QWidget] = None) -> None:
        super().__init__(title, parent)
        self._title = title
        self._cols = list(columns)
        self._csv_name = csv_name
        self._max_rows = max_rows
        self._entries: Deque[LogEntry] = deque(maxlen=max_rows)
        self._shown: Deque[LogEntry] = deque()  # entrée de chaque ligne du tableau
        self._tooltip_fn = tooltip_fn
        self._paused = False

        self.lbl_count = pill(f"0 / {max_rows}", "muted")
        self.lbl_count.setToolTip(f"Les {max_rows} dernières lignes sont gardées.")
        self.add_left(self.lbl_count)

        self._filters: List[QComboBox] = []
        for items in filters:
            cmb = QComboBox()
            cmb.addItems(list(items))
            cmb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
            cmb.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # pas de cadre bleu à l'ouverture de l'onglet
            cmb.currentTextChanged.connect(self._rebuild)
            self._filters.append(cmb)
            self.add_right(cmb)

        self.txt_search = QLineEdit()
        self.txt_search.setPlaceholderText(search_hint)
        self.txt_search.setClearButtonEnabled(True)
        self.txt_search.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        # rétrécit quand l'en-tête manque de place (3 filtres du journal d'erreurs)
        self.txt_search.setMinimumWidth(120)
        self.txt_search.setMaximumWidth(220)
        self.btn_pause = QPushButton(" Pause")
        self.btn_pause.setCheckable(True)
        self.btn_pause.setIcon(icon_pause())
        self.btn_clear = QPushButton(" Vider")
        self.btn_clear.setIcon(icon_clear())
        self.btn_csv = QPushButton(" CSV")
        self.btn_csv.setIcon(icon_export())
        for b in (self.btn_pause, self.btn_clear, self.btn_csv):
            b.setIconSize(QSize(13, 13))
        for w in (self.txt_search, self.btn_pause, self.btn_clear, self.btn_csv):
            self.add_right(w)

        self.tbl = make_table(self._cols)
        self.body.addWidget(self.tbl, stretch=1)
        if tooltip_fn is not None:
            self.tbl.viewport().installEventFilter(self)

        self.btn_pause.toggled.connect(self._toggle_pause)
        self.btn_clear.clicked.connect(self.clear)
        self.btn_csv.clicked.connect(self._export_csv)
        self.txt_search.textChanged.connect(self._rebuild)

    # ---- API ----
    def add(self, entry: LogEntry) -> None:
        self._entries.append(entry)
        self._count_changed()
        if not self._paused and self._matches(entry):
            self._append_row(entry)
            self.tbl.scrollToBottom()

    def clear(self) -> None:
        self._entries.clear()
        self._shown.clear()
        self.tbl.setRowCount(0)
        self._count_changed()
        self.cleared.emit()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # lignes ajoutées onglet caché : scrollToBottom n'a pas porté (géométrie pas à jour)
        if not self._paused:
            QTimer.singleShot(0, self.tbl.scrollToBottom)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        # infobulle construite au survol : rien de stocké par cellule
        if event.type() == QEvent.Type.ToolTip and obj is self.tbl.viewport():
            idx = self.tbl.indexAt(event.pos())
            tip = ""
            if idx.isValid() and idx.row() < len(self._shown):
                tip = self._tooltip_fn(self._shown[idx.row()])
            if tip:
                last = self.tbl.model().index(idx.row(), self.tbl.columnCount() - 1)
                row_rect = self.tbl.visualRect(idx).united(self.tbl.visualRect(last))
                QToolTip.showText(event.globalPos(), tip, self.tbl.viewport(), row_rect)
            else:
                QToolTip.hideText()
            return True
        return super().eventFilter(obj, event)

    # ---- interne ----
    def _count_changed(self) -> None:
        n = len(self._entries)
        self.lbl_count.setText(f"{n} / {self._max_rows}")
        self.count_changed.emit(n)

    def _matches(self, e: LogEntry) -> bool:
        for cmb in self._filters:
            if cmb.currentIndex() > 0 and cmb.currentText() not in e.tags:
                return False
        q = self.txt_search.text().strip().lower()
        return not q or q in " ".join(e.values).lower()

    def _append_row(self, e: LogEntry) -> None:
        if self.tbl.rowCount() >= self._max_rows:
            self.tbl.removeRow(0)
            self._shown.popleft()
        r = self.tbl.rowCount()
        self.tbl.insertRow(r)
        self._shown.append(e)
        for c, txt in enumerate(e.values):
            self.tbl.setItem(r, c, table_item(txt, self._cols[c].centered, e.tint))

    def _rebuild(self) -> None:
        self.tbl.setUpdatesEnabled(False)
        self.tbl.setRowCount(0)
        self._shown.clear()
        for e in self._entries:
            if self._matches(e):
                self._append_row(e)
        self.tbl.setUpdatesEnabled(True)
        self.tbl.scrollToBottom()

    def _toggle_pause(self, paused: bool) -> None:
        self._paused = paused
        self.btn_pause.setText(" Reprendre" if paused else " Pause")
        self.btn_pause.setIcon(icon_play("#FFFFFF") if paused else icon_pause())
        if not paused:
            self._rebuild()  # rattrape les lignes reçues pendant la pause

    def _export_csv(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, f"Exporter {self._title}", self._csv_name, "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow([c.title for c in self._cols])
            for e in self._entries:
                # heure PC complète (date + ms) plutôt que l'heure affichée
                ts = datetime.datetime.fromtimestamp(e.timestamp).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
                w.writerow([ts, *e.values[1:]])
