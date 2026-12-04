"""J1939 (identifiants 29 bits) : seul EEC1 / régime moteur est utilisé.

Miroir de la section J1939 de echolink_can_protocol.h. Le PC B simule l'ECU moteur :
il envoie EEC1, le STM32 machine en tire le régime (fw_engine_rpm).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Optional, Tuple

PGN_EEC1 = 0xF004           # Electronic Engine Controller 1, PGN 61444
EEC1_PRIORITY = 3
ENGINE_SA = 0x00            # adresse source du moteur #1
SPEED_RES_RPM = 0.125       # SPN 190 : 0,125 rpm/bit
RAW16_VALID_MAX = 0xFAFF    # au-delà : 0xFExx erreur, 0xFFxx non disponible
RAW16_NOT_AVAILABLE = 0xFFFF
NA = 0xFF                   # octet « non disponible »


def j1939_id(pgn: int, sa: int, priority: int = EEC1_PRIORITY) -> int:
    return ((priority & 0x7) << 26) | ((pgn & 0x3FFFF) << 8) | (sa & 0xFF)


def id_pgn(arb_id: int) -> int:
    """PGN d'un identifiant ; en PDU1 (PF < 240) l'octet PS est l'adresse destination, hors PGN."""
    pgn = (arb_id >> 8) & 0x3FFFF
    return pgn if ((pgn >> 8) & 0xFF) >= 240 else pgn & 0x3FF00


def id_sa(arb_id: int) -> int:
    return arb_id & 0xFF


def rpm_to_raw(rpm: Optional[float]) -> int:
    """None = régime non disponible (0xFFFF)."""
    if rpm is None:
        return RAW16_NOT_AVAILABLE
    return max(0, min(RAW16_VALID_MAX, int(round(rpm / SPEED_RES_RPM))))


def encode_eec1(rpm: Optional[float], sa: int = ENGINE_SA) -> Tuple[int, bytes]:
    """EEC1 avec seulement le régime (octets 3..4) ; couples, mode démarreur etc. à « non disponible »."""
    data = struct.pack("<BBBHBBB", NA, NA, NA, rpm_to_raw(rpm), NA, NA, NA)
    return j1939_id(PGN_EEC1, sa), data


@dataclass
class EngineSpeedPayload:
    sa: int
    raw: int
    rpm: Optional[float]    # None : erreur / non disponible

    @property
    def rpm_text(self) -> str:
        if self.rpm is not None:
            return f"{self.rpm:g} RPM"
        return "ERREUR" if (self.raw >> 8) == 0xFE else "N/D"


def decode_eec1(arb_id: int, data: bytes) -> Optional[EngineSpeedPayload]:
    if id_pgn(arb_id) != PGN_EEC1 or len(data) < 8:
        return None
    (raw,) = struct.unpack_from("<H", data, 3)
    rpm = raw * SPEED_RES_RPM if raw <= RAW16_VALID_MAX else None
    return EngineSpeedPayload(id_sa(arb_id), raw, rpm)
