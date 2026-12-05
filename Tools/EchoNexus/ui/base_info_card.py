from __future__ import annotations

import datetime
from typing import Dict, Optional

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QGridLayout, QLabel, QWidget

from core.manager import BaseStationInfo, EchoLinkManager
from protocols.canopen import LORA_BW_LABELS, RADIO_ERR_LABELS, RADIO_STATE_LABELS, fmt_sf
from ui.widgets import Card, pill, set_pill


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


# (clé, libellé) : 4 colonnes x 2 lignes
_FIELDS = [
    ("mod", "Modulation"),
    ("freq", "Fréquence"),
    ("tx_pwr", "Puissance TX"),
    ("rstate", "État radio"),
    ("machines", "Nœuds"),
    ("lora_cnt", "Paquets LoRa"),
    ("seen", "Dernière télémétrie"),
    ("rtc", "RTC (écart au PC)"),
]
_COLS = 4


class BaseInfoCard(Card):
    """Carte EchoLink branchée en CAN : radio LoRa, nœuds, RTC (TPDO3 / TIME)."""

    def __init__(self, mgr: EchoLinkManager, parent: Optional[QWidget] = None) -> None:
        super().__init__("Carte EchoLink", parent)
        self.mgr = mgr
        self._fields: Dict[str, QLabel] = {}
        self._build_ui()

        self.mgr.base_info_updated.connect(self._on_base_info)
        self.mgr.bus.connection_changed.connect(self._on_conn_changed)
        self._on_base_info(self.mgr.base_info)

        # RTC base : avance entre deux trames TIME
        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._refresh_clock)
        self._clock.start()
        self._refresh_clock()

    def _build_ui(self) -> None:
        self.lbl_role = pill("NON CONNECTÉE", "muted")
        self.lbl_radio = pill("RADIO : --", "muted")
        self.lbl_radio.setVisible(False)
        self.add_left(self.lbl_role)
        self.add_left(self.lbl_radio)

        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(2)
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
        self.body.addLayout(grid)

    def _on_conn_changed(self, ok: bool, _info: str) -> None:
        if not ok:
            set_pill(self.lbl_role, "NON CONNECTÉE", "muted")
            self.lbl_radio.setVisible(False)
            for lbl in self._fields.values():
                lbl.setText("--")
        self._on_base_info(self.mgr.base_info)

    def _on_base_info(self, b: BaseStationInfo) -> None:
        f = self._fields
        f["lora_cnt"].setText(f"{b.lora_tx_count} TX · {b.lora_rx_count} RX")
        if not (b.has_telemetry and self.mgr.bus.connected):
            return

        if b.is_base:
            set_pill(self.lbl_role, "BASE", "info")
        else:
            set_pill(self.lbl_role, f"MACHINE {self.mgr.node_label(b.local_mesh_id)}", "neutral")
        err_txt = RADIO_ERR_LABELS.get(b.radio_error, f"ERR({b.radio_error})")
        set_pill(self.lbl_radio, f"RADIO : {err_txt}", "success" if b.radio_error == 0 else "danger")
        self.lbl_radio.setVisible(True)

        bw_txt = LORA_BW_LABELS.get(b.bw_code, f"BW({b.bw_code})")
        f["mod"].setText(f"{fmt_sf(b.sf)} · {bw_txt}")
        f["freq"].setText(f"{b.freq_mhz:.1f} MHz" if b.freq_mhz > 0 else "--")
        f["tx_pwr"].setText(f"{b.tx_pwr_dbm} dBm{' · RX boost' if b.rx_boosted else ''}")
        f["rstate"].setText(RADIO_STATE_LABELS.get(b.radio_state, str(b.radio_state)))
        f["machines"].setText(f"{b.active_machines} actifs · {self.mgr.lost_count()} perdus")
        f["machines"].setToolTip(f"{b.tx_dropped} paquets rejetés (file TX LoRa pleine)")
        f["seen"].setText(fmt_time(b.last_seen))

    def _refresh_clock(self) -> None:
        b = self.mgr.base_info
        lbl = self._fields["rtc"]
        if b.rtc_rx_time == 0.0 or not self.mgr.bus.connected:
            lbl.setText("--")
            return
        if b.rtc_epoch == 0:
            lbl.setText("RTC arrêtée")
            return
        now = datetime.datetime.now().timestamp()
        rtc = b.rtc_at(now)
        dt = datetime.datetime.fromtimestamp(rtc)
        # date seulement si elle n'est pas celle du PC
        day = "" if dt.date() == datetime.date.today() else dt.strftime("%Y-%m-%d ")
        lbl.setText(f"{day}{fmt_time(rtc)} ({fmt_offset(rtc - now)})")
        lbl.setToolTip(dt.strftime("%Y-%m-%d %H:%M:%S"))
