from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import can
from PySide6.QtCore import QObject, Signal

from protocols.canopen import DecodedFrame, decode_frame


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
    frame_received = Signal(object)       # DecodedFrame
    connection_changed = Signal(bool, str)
    error_occurred = Signal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._bus: Optional[can.BusABC] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.Lock()

    @property
    def connected(self) -> bool:
        return self._bus is not None and self._running

    def connect_device(self, interface: str, channel: Any, bitrate: int, extra: Optional[Dict[str, Any]] = None) -> bool:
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
            self.connection_changed.emit(True, f"{interface} · {bitrate // 1000} kbps")
            return True
        except Exception as exc:
            self._bus = None
            self._running = False
            self.error_occurred.emit(f"Connexion impossible ({interface}) : {exc}")
            self.connection_changed.emit(False, "Déconnecté")
            return False

    def disconnect_device(self) -> None:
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
        if not self.connected or not self._bus:
            self.error_occurred.emit("Dongle USB-CAN non connecté.")
            return False
        try:
            msg = can.Message(arbitration_id=arb_id, data=data, is_extended_id=extended)
            with self._lock:
                self._bus.send(msg)
            self.frame_received.emit(decode_frame(arb_id, bytes(data), "TX", time.time(), extended))
            return True
        except Exception as exc:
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
                self.frame_received.emit(frame)
            except Exception as exc:
                if self._running:
                    self.error_occurred.emit(f"Erreur RX : {exc}")
                    time.sleep(0.2)