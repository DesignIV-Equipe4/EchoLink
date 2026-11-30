from __future__ import annotations

import datetime
from typing import Dict, Optional

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGroupBox,
    QHeaderView,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.controller import EchoLinkController
from core.protocol import EmcyPayload, LoraMeshDebugPayload, NodeHealthPayload


NODE_COLUMNS = [
    "Mesh ID",
    "RSSI (dBm)",
    "SNR (dB)",
    "TX (dBm)",
    "Hops/TTL",
    "Radio / Boost",
    "IO1–IO4",
    "SOC (%)",
    "Tension (V)",
    "Temp (°C)",
    "Voisins",
    "Fautes",
    "MAJ",
]


class MeshDebugPanel(QWidget):
    def __init__(self, controller: EchoLinkController, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.ctrl = controller
        self._node_rows: Dict[int, int] = {}
        self._build_ui()
        self._connect_signals()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)

        nodes_box = QGroupBox("État temps réel des nœuds du Mesh LoRa (TPDO1 / TPDO3 / TPDO4)")
        nodes_layout = QVBoxLayout(nodes_box)

        self.table = QTableWidget(0, len(NODE_COLUMNS))
        self.table.setHorizontalHeaderLabels(NODE_COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        nodes_layout.addWidget(self.table)
        layout.addWidget(nodes_box, stretch=2)

        log_box = QGroupBox("Journal de routage LoRa & alertes EMCY")
        log_layout = QVBoxLayout(log_box)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.btn_clear = QPushButton("Effacer le journal")
        self.btn_clear.clicked.connect(self.log_view.clear)
        log_layout.addWidget(self.log_view)
        log_layout.addWidget(self.btn_clear, alignment=Qt.AlignmentFlag.AlignRight)
        layout.addWidget(log_box, stretch=1)

    def _connect_signals(self) -> None:
        self.ctrl.mesh_debug_received.connect(self._on_mesh_debug)
        self.ctrl.node_health_received.connect(self._on_node_health)
        self.ctrl.io_confirmed.connect(self._on_io_confirmed)
        self.ctrl.emcy_received.connect(self._on_emcy)

    def _ensure_row(self, mesh_id: int) -> int:
        if mesh_id not in self._node_rows:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self._node_rows[mesh_id] = row
            self._set_cell(row, 0, f"#{mesh_id}")
        return self._node_rows[mesh_id]

    def _set_cell(self, row: int, col: int, text: str) -> None:
        item = QTableWidgetItem(text)
        item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table.setItem(row, col, item)

    def _on_mesh_debug(self, dbg: LoraMeshDebugPayload, ts: float) -> None:
        t_str = datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S.%f")[:-3]
        row = self._ensure_row(dbg.src_mesh_id)
        boost_txt = "BOOST" if dbg.rx_boosted else "STD"
        rstate_txt = dbg.radio_state.name if hasattr(dbg.radio_state, "name") else str(dbg.radio_state)
        ptype_txt = dbg.pkt_type.name if hasattr(dbg.pkt_type, "name") else str(dbg.pkt_type)

        self._set_cell(row, 1, f"{dbg.rssi_dbm}")
        self._set_cell(row, 2, f"{dbg.snr_db:+d}")
        self._set_cell(row, 3, f"{dbg.tx_power_dbm}")
        self._set_cell(row, 4, f"{dbg.hops}/{dbg.ttl}")
        self._set_cell(row, 5, f"{rstate_txt} ({boost_txt})")
        self._set_cell(row, 12, t_str)

        self.log_view.appendPlainText(
            f"[{t_str}] [{ptype_txt}] Mesh#{dbg.src_mesh_id} -> Mesh#{dbg.dst_mesh_id} | "
            f"RSSI={dbg.rssi_dbm} dBm | SNR={dbg.snr_db:+d} dB | TX={dbg.tx_power_dbm} dBm | "
            f"Hops={dbg.hops}, TTL={dbg.ttl} | Seq={dbg.seq_num}"
        )

    def _on_io_confirmed(self, mesh_id: int, io_state: int, ts: float) -> None:
        t_str = datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S.%f")[:-3]
        row = self._ensure_row(mesh_id)
        bits = "".join("1" if (io_state & (1 << i)) else "0" for i in range(4))
        self._set_cell(row, 6, bits)
        self._set_cell(row, 12, t_str)

    def _on_node_health(self, h: NodeHealthPayload, ts: float) -> None:
        t_str = datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S.%f")[:-3]
        row = self._ensure_row(h.mesh_node_id)
        self._set_cell(row, 7, f"{h.soc_percent} %")
        self._set_cell(row, 8, f"{h.pack_voltage_v:.1f} V")
        self._set_cell(row, 9, f"{h.max_temp_c} °C")
        self._set_cell(row, 10, str(h.active_neighbors))
        self._set_cell(row, 11, f"R:{h.radio_error}/B:0x{h.bms_fault_code:02X}")
        self._set_cell(row, 12, t_str)

    def _on_emcy(self, emcy: EmcyPayload, ts: float) -> None:
        t_str = datetime.datetime.fromtimestamp(ts).strftime("%H:%M:%S.%f")[:-3]
        self.log_view.appendPlainText(
            f"[{t_str}] [EMCY] Code=0x{emcy.error_code:04X} Reg=0x{emcy.error_register:02X} "
            f"Mesh#{emcy.mesh_src_id} RadioErr={emcy.radio_error} BMSFault=0x{emcy.bms_fault_code:02X}"
        )