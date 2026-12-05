from __future__ import annotations

import time
from typing import Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QVBoxLayout, QWidget

from core.manager import EchoLinkManager
from protocols.canopen import EmcyLogPayload
from protocols.error_codes import ErrModule, ErrSeverity
from ui.base_info_card import fmt_time
from ui.theme import ROW_TINTS
from ui.widgets import Column, LogEntry, LogPanel

ERR_COLS = [
    Column("Heure PC", 96),
    Column("RTC base", 72),
    Column("Source", 170),
    Column("Sévérité", 72),
    Column("Domaine", 76),
    Column("Module", 80),
    Column("Code", 64),
    Column("Détail", 56),
    Column("Description", 0, centered=False),
]
ERR_FILTERS = [
    ["Tous domaines", "HW", "SW"],
    ["Toutes sévérités"] + [s.name for s in ErrSeverity],
    ["Tous modules"] + [m.name for m in ErrModule],
]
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
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 6, 0, 0)
        self.log = LogPanel(
            "Journal d'erreurs", ERR_COLS, ERR_FILTERS,
            "Rechercher (#1, 0x6A01)…", "echolink_errors.csv", max_rows=MAX_ERR_ROWS)
        root.addWidget(self.log)

        self.log.count_changed.connect(self.count_changed.emit)
        self.log.cleared.connect(self.mgr.error_logs.clear)
        self.mgr.emcy_received.connect(self._on_emcy)

    def _on_emcy(self, e: EmcyLogPayload) -> None:
        d, now = e.decoded, time.time()
        vals = [
            fmt_time(now, ms=True),
            fmt_time(e.rtc_epoch),
            self.mgr.node_label(e.source_node_id),
            d.severity_name,
            d.domain_name,
            d.module_name,
            f"0x{e.error_code:04X}",
            f"0x{e.detail_lo:02X}",
            e.full_description,
        ]
        tint = _SEV_TINTS.get(d.severity_id, ROW_TINTS["DEFAULT"])
        self.log.add(LogEntry(now, vals, tint, (d.domain_name, d.severity_name, d.module_name)))
