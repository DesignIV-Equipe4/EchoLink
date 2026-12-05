from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import can
from PySide6.QtCore import QObject, QTimer, Signal

from protocols.canopen import CAN_PROTOCOL_VERSION, DecodedFrame, HelloAckPayload, decode_frame, encode_hello

# poignée de main à l'ouverture : HELLO renvoyé toutes les HELLO_RETRY_MS,
# port refermé sans HELLO_ACK après HELLO_ATTEMPTS envois (~1 s)
HELLO_RETRY_MS = 250
HELLO_ATTEMPTS = 4


@dataclass
class CanDevice:
    label: str
    interface: str
    channel: Any
    kwargs: Dict[str, Any] = field(default_factory=dict)


def scan_innomaker(interface: str) -> List[CanDevice]:
    found: List[CanDevice] = []
    if interface == "gs_usb":
        try:
            from gs_usb.gs_usb import GsUsb

            for idx, dev in enumerate(GsUsb.scan()):
                u = dev.gs_usb
                name = getattr(u, "product", None) or f"InnoMaker #{idx}"
                bus, addr = getattr(u, "bus", None), getattr(u, "address", None)
                kw = {"bus": bus, "address": addr} if (bus is not None and addr is not None) else {"index": idx}
                lbl = f"{name} (bus {bus}, addr {addr})" if bus is not None else f"{name} [{idx}]"
                found.append(CanDevice(lbl, "gs_usb", name, kw))
        except Exception:
            pass

    if not found:
        try:
            for idx, cfg in enumerate(can.detect_available_configs(interfaces=[interface])):
                ch = cfg.get("channel", idx)
                extra = {k: v for k, v in cfg.items() if k not in ("interface", "channel")}
                found.append(CanDevice(f"{interface}:{ch}", interface, ch, extra))
        except Exception:
            pass
    return found


class CanBus(QObject):
    """Dongle USB-CAN. Connecté seulement après la poignée de main HELLO / HELLO_ACK :
    sans réponse d'EchoLink, le port est refermé."""

    frame_received = Signal(object)       # DecodedFrame (rien d'autre que HELLO / HELLO_ACK avant connexion)
    connection_changed = Signal(bool, str)
    link_pending = Signal(str)            # port ouvert, HELLO envoyé, attente de HELLO_ACK
    error_occurred = Signal(str)
    _rx = Signal(object)                  # thread RX -> thread Qt

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._bus: Optional[can.BusABC] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.Lock()
        self._linked = False
        self._link_desc = ""
        self._hello_node = 1
        self._hello_nonce = 0
        self._hello_left = 0
        self.peer: Optional[HelloAckPayload] = None  # HELLO_ACK de la connexion en cours

        self._hello_timer = QTimer(self)
        self._hello_timer.setSingleShot(True)
        self._hello_timer.setInterval(HELLO_RETRY_MS)
        self._hello_timer.timeout.connect(self._on_hello_timeout)
        self._rx.connect(self._on_rx)

    @property
    def connected(self) -> bool:
        """EchoLink a répondu : trames décodées et envois autorisés."""
        return self._bus is not None and self._running and self._linked

    @property
    def handshaking(self) -> bool:
        """Port ouvert, HELLO_ACK pas encore reçu."""
        return self._bus is not None and self._running and not self._linked

    def connect_device(self, interface: str, channel: Any, bitrate: int, node_id: int,
                       extra: Optional[Dict[str, Any]] = None) -> bool:
        """Ouvre le port et envoie HELLO ; connection_changed(True) à la réception de HELLO_ACK."""
        self.disconnect_device()
        try:
            kw: Dict[str, Any] = {"interface": interface, "bitrate": bitrate}
            if extra:
                kw.update(extra)

            if interface == "gs_usb":
                if "bus" not in kw and "index" not in kw:
                    kw["index"] = int(channel) if str(channel).isdigit() else 0
                kw["channel"] = str(channel) if channel else "InnoMaker"
            elif interface == "candle":
                kw["ignore_config"] = True
                kw["channel"] = int(channel) if str(channel).isdigit() else channel
            else:
                kw["channel"] = str(channel)

            self._bus = can.Bus(**kw)
            self._running = True
            self._thread = threading.Thread(target=self._rx_loop, daemon=True)
            self._thread.start()
        except Exception as exc:
            self._bus = None
            self._running = False
            self.error_occurred.emit(f"Connexion impossible ({interface}) : {exc}")
            self.connection_changed.emit(False, "Déconnecté")
            return False

        self._link_desc = f"{interface} · {bitrate // 1000} kbps"
        self._hello_node = node_id
        self._hello_nonce = random.randrange(256)
        self._hello_left = HELLO_ATTEMPTS
        self.link_pending.emit(f"{self._link_desc} · attente d'EchoLink sur CAN #{node_id}...")
        self._send_hello()
        return True

    def _send_hello(self) -> None:
        self._hello_left -= 1
        arb, data = encode_hello(self._hello_node, self._hello_nonce)
        # échec d'envoi (personne n'acquitte la trame sur le bus) : même issue qu'une absence de réponse
        self._transmit(arb, data, False, report_errors=False)
        self._hello_timer.start()

    def _on_hello_timeout(self) -> None:
        if not self.handshaking:
            return
        if self._hello_left > 0:
            self._send_hello()
            return
        node, desc = self._hello_node, self._link_desc
        self.disconnect_device()
        major, minor, _ = CAN_PROTOCOL_VERSION
        self.error_occurred.emit(
            f"Aucune réponse d'EchoLink sur CAN #{node} ({desc}) : port refermé. "
            f"Vérifier câble, débit, n° de nœud et firmware (protocole ≥ {major}.{minor})."
        )

    def _on_rx(self, frame: DecodedFrame) -> None:
        if self._linked:
            self.frame_received.emit(frame)
            return
        if not self.handshaking:
            return  # trame encore en file après la fermeture
        p = frame.payload
        if not (isinstance(p, HelloAckPayload) and frame.node_id == self._hello_node
                and p.nonce == self._hello_nonce):
            return  # rien n'est traité tant qu'EchoLink n'a pas répondu
        self._hello_timer.stop()
        self._linked = True
        self.peer = p
        self.frame_received.emit(frame)
        self.connection_changed.emit(True, f"{self._link_desc} · {p.role_text} (protocole {p.version_text})")
        if (p.ver_major, p.ver_minor) != CAN_PROTOCOL_VERSION[:2]:
            major, minor, patch = CAN_PROTOCOL_VERSION
            self.error_occurred.emit(
                f"Protocole CAN différent : EchoLink {p.version_text}, EchoNexus {major}.{minor}.{patch}. "
                "Certaines trames peuvent être mal décodées."
            )
    def disconnect_device(self) -> None:
        self._hello_timer.stop()
        self._linked = False
        self.peer = None
        self._running = False
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=0.4)
        self._thread = None
        if self._bus:
            try:
                self._bus.shutdown()
            except Exception:
                pass
            self._bus = None
        self.connection_changed.emit(False, "Déconnecté")

    def send(self, arb_id: int, data: bytes, extended: bool = False) -> bool:
        if not self.connected:
            self.error_occurred.emit("EchoLink non connecté.")
            return False
        return self._transmit(arb_id, data, extended)

    def _transmit(self, arb_id: int, data: bytes, extended: bool, report_errors: bool = True) -> bool:
        bus = self._bus
        if bus is None:
            return False
        try:
            msg = can.Message(arbitration_id=arb_id, data=data, is_extended_id=extended)
            with self._lock:
                bus.send(msg)
            self.frame_received.emit(decode_frame(arb_id, bytes(data), "TX", time.time(), extended))
            return True
        except Exception as exc:
            if report_errors:
                id_txt = f"0x{arb_id:08X}" if extended else f"0x{arb_id:03X}"
                self.error_occurred.emit(f"Erreur TX {id_txt} : {exc}")
            return False

    def _rx_loop(self) -> None:
        while self._running and self._bus:
            try:
                msg = self._bus.recv(timeout=0.05)
                if msg is None or msg.is_error_frame or msg.is_remote_frame:
                    continue
                # heure PC à la réception : msg.timestamp n'est pas une heure unix
                # (candle : compteur matériel ou time.monotonic(), gs_usb : compteur du dongle)
                frame = decode_frame(msg.arbitration_id, bytes(msg.data), "RX", time.time(), msg.is_extended_id)
                self._rx.emit(frame)  # traité dans le thread Qt (poignée de main, filtre)
            except Exception as exc:
                if self._running:
                    self.error_occurred.emit(f"Erreur RX : {exc}")
                    time.sleep(0.2)