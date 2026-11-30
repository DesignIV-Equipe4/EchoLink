from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import can
from PySide6.QtCore import QObject, Signal

from core.protocol import DecodedFrame, decode_can_frame


@dataclass
class DetectedCanDevice:
    label: str
    interface: str
    channel: Any
    extra_kwargs: Dict[str, Any] = field(default_factory=dict)


def scan_innomaker_devices(interface: str) -> List[DetectedCanDevice]:
    """Détecte les dongles InnoMaker USB2CAN branchés selon le backend."""
    devices: List[DetectedCanDevice] = []

    if interface == "gs_usb":
        try:
            from gs_usb.gs_usb import GsUsb

            for idx, dev in enumerate(GsUsb.scan()):
                usb_dev = dev.gs_usb
                product = getattr(usb_dev, "product", None) or f"InnoMaker #{idx}"
                bus = getattr(usb_dev, "bus", None)
                addr = getattr(usb_dev, "address", None)
                extra: Dict[str, Any] = {"index": idx}
                if bus is not None and addr is not None:
                    extra = {"bus": bus, "address": addr}
                label = f"{product} (bus={bus}, addr={addr})" if bus is not None else f"{product} [index={idx}]"
                devices.append(DetectedCanDevice(label=label, interface="gs_usb", channel=product, extra_kwargs=extra))
        except Exception:
            pass

    if not devices:
        try:
            configs = can.detect_available_configs(interfaces=[interface])
            for idx, cfg in enumerate(configs):
                ch = cfg.get("channel", idx)
                extra = {k: v for k, v in cfg.items() if k not in ("interface", "channel")}
                devices.append(
                    DetectedCanDevice(
                        label=f"{interface}:{ch}",
                        interface=interface,
                        channel=ch,
                        extra_kwargs=extra,
                    )
                )
        except Exception:
            pass

    return devices


class CanDriver(QObject):
    frame_decoded = Signal(object)
    connection_changed = Signal(bool, str)
    error_occurred = Signal(str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._bus: Optional[can.BusABC] = None
        self._rx_thread: Optional[threading.Thread] = None
        self._running = False
        self._tx_lock = threading.Lock()

    @property
    def is_connected(self) -> bool:
        return self._bus is not None and self._running

    def connect_bus(
        self,
        interface: str,
        channel: Any,
        bitrate: int,
        extra_kwargs: Optional[Dict[str, Any]] = None,
    ) -> bool:
        self.disconnect_bus()
        try:
            kwargs: Dict[str, Any] = {"interface": interface, "bitrate": bitrate}
            if extra_kwargs:
                kwargs.update(extra_kwargs)

            if interface == "gs_usb":
                # gs_usb sous Windows accepte soit (bus + address), soit index entier
                if "bus" not in kwargs and "address" not in kwargs and "index" not in kwargs:
                    try:
                        kwargs["index"] = int(channel)
                    except (TypeError, ValueError):
                        kwargs["index"] = 0
                kwargs["channel"] = channel if isinstance(channel, str) and channel else "InnoMaker USB2CAN"
            elif interface == "candle":
                kwargs["ignore_config"] = True
                kwargs["channel"] = int(channel) if str(channel).isdigit() else channel
            else:
                # socketcan (ex: "can0")
                kwargs["channel"] = str(channel)

            self._bus = can.Bus(**kwargs)
            info = f"InnoMaker ({interface}:{kwargs.get('channel')}) @ {bitrate // 1000} kbps"
            self._running = True
            self._rx_thread = threading.Thread(
                target=self._rx_loop, name="EchoLinkInnoMakerRx", daemon=True
            )
            self._rx_thread.start()
            self.connection_changed.emit(True, info)
            return True
        except Exception as exc:
            self._bus = None
            self._running = False
            self.error_occurred.emit(f"Échec connexion InnoMaker ({interface}) : {exc}")
            self.connection_changed.emit(False, "Déconnecté")
            return False

    def disconnect_bus(self) -> None:
        self._running = False
        if self._rx_thread is not None and self._rx_thread.is_alive():
            self._rx_thread.join(timeout=0.5)
        self._rx_thread = None
        if self._bus is not None:
            try:
                self._bus.shutdown()
            except Exception:
                pass
            self._bus = None
        self.connection_changed.emit(False, "Déconnecté")

    def send_frame(self, arb_id: int, data: bytes) -> bool:
        if not self.is_connected or self._bus is None:
            self.error_occurred.emit("Dongle InnoMaker non connecté.")
            return False
        msg = can.Message(arbitration_id=arb_id, data=data, is_extended_id=False)
        try:
            with self._tx_lock:
                self._bus.send(msg)
            decoded = decode_can_frame(arb_id, bytes(data), direction="TX", timestamp=time.time())
            self.frame_decoded.emit(decoded)
            return True
        except Exception as exc:
            self.error_occurred.emit(f"Erreur TX CAN (0x{arb_id:03X}) : {exc}")
            return False

    def _rx_loop(self) -> None:
        while self._running and self._bus is not None:
            try:
                msg = self._bus.recv(timeout=0.05)
                if msg is None or msg.is_extended_id:
                    continue
                decoded = decode_can_frame(
                    msg.arbitration_id,
                    bytes(msg.data),
                    direction="RX",
                    timestamp=msg.timestamp or time.time(),
                )
                self.frame_decoded.emit(decoded)
            except Exception as exc:
                if self._running:
                    self.error_occurred.emit(f"Erreur RX CAN : {exc}")
                    time.sleep(0.2)