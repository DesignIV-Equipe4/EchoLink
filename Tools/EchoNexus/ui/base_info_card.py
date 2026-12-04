from __future__ import annotations

import datetime
from typing import Dict, Optional

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from core.manager import BaseStationInfo, EchoLinkManager
from protocols.canopen import LORA_BW_LABELS, RADIO_ERR_LABELS, RADIO_STATE_LABELS, fmt_sf
from ui.theme import pill_preset


def fmt_time(t: float, ms: bool = False) -> str:
    """Heure locale du PC (la RTC base est en secondes unix, affichée pareil)."""
    if t <= 0:
        return "--"
    txt = datetime.datetime.fromtimestamp(t).strftime("%H:%M:%S.%f" if ms else "%H:%M:%S")
    return txt[:-3] if ms else txt


def fmt_offset(seconds: float) -> str:
    """Écart RTC base - PC : '+3 s', '-2 h 05 min', '-336 j'."""
    s = abs(int(round(seconds)))
    sign = "" if s == 0 else ("+" if seconds > 0 else "-")
    if s < 60:
        return f"{sign}{s} s"
    if s < 3600:
        return f"{sign}{s // 60} min {s % 60:02d} s"
    if s < 86400:
        return f"{sign}{s // 3600} h {(s % 3600) // 60:02d} min"
    return f"{sign}{s // 86400} j {(s % 86400) // 3600} h"


# (clé, libellé) : 5 colonnes x 2 lignes
_FIELDS = [
    ("mesh_id", "Mesh ID / CAN #"),
    ("mod", "Modulation (SF / BW)"),
    ("freq", "Fréquence"),
    ("tx_pwr", "TX Power / Boost"),
    ("rstate", "État radio"),
    ("machines", "Nœuds / Drops"),
    ("can_cnt", "Trames CAN (TX / RX)"),
    ("seen", "Dernière MAJ"),
    ("pc_time", "Heure PC"),
    ("rtc", "RTC base (écart PC)"),
]
_COLS = 5


class BaseInfoCard(QFrame):
    """Carte « Poste de base actuel » : télémétrie TPDO3 / TIME du nœud local."""

    def __init__(self, mgr: EchoLinkManager, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent, objectName="Card")
        self.mgr = mgr
        self._fields: Dict[str, QLabel] = {}
        self._build_ui()

        self.mgr.base_info_updated.connect(self._on_base_info)
        self.mgr.bus.connection_changed.connect(self._on_conn_changed)
        self._on_base_info(self.mgr.base_info)

        # horloges PC / RTC base : avancent entre deux trames TIME
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._refresh_clocks)
        self._clock.start()
        self._refresh_clocks()

    def _build_ui(self) -> None:
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        hdr.addWidget(QLabel("Poste de base actuel (local)", objectName="Title"))
        self.lbl_role = QLabel("RÔLE : --")
        self.lbl_role.setStyleSheet(pill_preset("neutral"))
        self.lbl_radio_err = QLabel("RADIO : --")
        self.lbl_radio_err.setStyleSheet(pill_preset("neutral"))
        self.lbl_bus = QLabel("CAN : DÉCONNECTÉ")
        self.lbl_bus.setStyleSheet(pill_preset("neutral"))
        hdr.addSpacing(6)
        hdr.addWidget(self.lbl_role)
        hdr.addWidget(self.lbl_radio_err)
        hdr.addStretch()
        hdr.addWidget(self.lbl_bus)
        lay.addLayout(hdr)

        sep = QFrame()
        sep.setFixedHeight(1)
        sep.setStyleSheet("background-color: #242938;")
        lay.addWidget(sep)

        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(1)
        for idx, (key, caption) in enumerate(_FIELDS):
            row = (idx // _COLS) * 2
            col = idx % _COLS
            if row:
                grid.setRowMinimumHeight(row, 26)  # respiration entre les 2 lignes
            grid.addWidget(QLabel(caption, objectName="Muted"), row, col)
            val = QLabel("--", objectName="MonoValue")
            self._fields[key] = val
            grid.addWidget(val, row + 1, col)
        for c in range(_COLS):
            grid.setColumnStretch(c, 1)
        lay.addLayout(grid)

    def _on_conn_changed(self, ok: bool, info: str) -> None:
        self.lbl_bus.setText(f"CAN : {info}" if ok else "CAN : DÉCONNECTÉ")
        self.lbl_bus.setStyleSheet(pill_preset("success" if ok else "neutral"))
        self._on_base_info(self.mgr.base_info)

    def _on_base_info(self, b: BaseStationInfo) -> None:
        f = self._fields
        f["can_cnt"].setText(f"{b.can_tx_count} TX / {b.can_rx_count} RX")

        if not b.has_telemetry:
            f["mesh_id"].setText(f"-- / CAN #{self.mgr.local_can_id}")
            return

        self.lbl_role.setText(f"RÔLE : {'BASE' if b.is_base else 'MACHINE'}")
        self.lbl_role.setStyleSheet(pill_preset("info" if b.is_base else "neutral"))

        err_txt = RADIO_ERR_LABELS.get(b.radio_error, f"ERR({b.radio_error})")
        self.lbl_radio_err.setText(f"RADIO : {err_txt}")
        self.lbl_radio_err.setStyleSheet(pill_preset("success" if b.radio_error == 0 else "danger"))

        bw_txt = LORA_BW_LABELS.get(b.bw_code, f"BW({b.bw_code})")
        f["mesh_id"].setText(f"{self.mgr.node_label(b.local_mesh_id)} / CAN #{self.mgr.local_can_id}")
        f["mod"].setText(f"{fmt_sf(b.sf)} / {bw_txt}")
        f["freq"].setText(f"{b.freq_mhz:.1f} MHz" if b.freq_mhz > 0 else "--")
        f["tx_pwr"].setText(f"{b.tx_pwr_dbm} dBm · {'BOOST' if b.rx_boosted else 'STD'}")
        f["rstate"].setText(RADIO_STATE_LABELS.get(b.radio_state, str(b.radio_state)))
        f["machines"].setText(f"{b.active_machines} actifs · {self.mgr.lost_count()} perdus · {b.tx_dropped} rejetés")
        f["seen"].setText(fmt_time(b.last_seen))

    def _refresh_clocks(self) -> None:
        now = datetime.datetime.now().timestamp()
        self._fields["pc_time"].setText(fmt_time(now))
        b = self.mgr.base_info
        if b.rtc_rx_time == 0.0:
            self._fields["rtc"].setText("-- (pas de trame TIME)")
        elif b.rtc_epoch == 0:
            self._fields["rtc"].setText("RTC arrêtée")
        else:
            rtc = b.rtc_at(now)
            day = datetime.datetime.fromtimestamp(rtc).strftime("%Y-%m-%d")
            self._fields["rtc"].setText(f"{day} {fmt_time(rtc)} ({fmt_offset(rtc - now)})")
