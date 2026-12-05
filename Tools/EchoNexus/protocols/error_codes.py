from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class ErrModule(IntEnum):
    SYS = 0x1
    RADIO = 0x2
    CAN = 0x3
    BMS = 0x4
    MESH = 0x5
    ENGINE = 0x6


class ErrSeverity(IntEnum):
    INFO = 0x0
    WARN = 0x1
    ERROR = 0x2
    FATAL = 0x3


# Correspondance exacte avec Systems/err_codes.h
ENGINE_REASONS: dict[int, str] = {
    0x01: "RPM inconnu pendant PHASE_SETTLE (perte CAN/J1939)",
    0x02: "Échec démarrage : tous les essais ont échoué",  # détail = StartFail
    0x03: "Timeout d'arrêt moteur (moteur encore en rotation)",
    0x04: "Démarrage refusé : moteur déjà en rotation",
    0x05: "Moteur coupé par la machine en marche",  # détail : 1 = J1939 perdu, 0 = calage
}

MESH_REASONS: dict[int, str] = {
    0x01: "Timeout ACK LoRa (nœud injoignable)",
    0x02: "File TX LoRa saturée (paquet rejeté)",
    0x03: "Erreur CRC ou décodage paquet LoRa",
    0x04: "Table des machines pleine sur la base",
    0x05: "Commande refusée par la machine (détail = CmdResult)",
}

RADIO_REASONS: dict[int, str] = {
    0x01: "NULL_PTR",
    0x02: "INVALID_PARAM",
    0x03: "INVALID_FREQ",
    0x04: "NOT_COMMUNICATING (SPI)",
    0x05: "BUSY_TIMEOUT",
    0x06: "SPI_BUS",
    0x07: "CMD_REJECTED",
    0x08: "REG_MISMATCH",
    0x09: "CALIBRATION",
    0x0A: "TCXO_FAULT",
    0x0B: "RF_FAULT",
    0x0C: "BUFFER_OVERFLOW",
    0xF0: "RX CRC ou Header invalide",
    0xF1: "RX Timeout matériel",
    0xF2: "TX Timeout matériel",
}

CAN_REASONS: dict[int, str] = {
    0x01: "ISOW1044 NULL_PTR",
    0x02: "Erreur périphérique bxCAN",
    0x03: "Mailboxes TX CAN pleines (bus saturé)",
}

BMS_REASONS: dict[int, str] = {
    0x01: "NULL_PTR",
    0x02: "INVALID_PARAM",
    0x03: "UART Timeout",
    0x04: "UART Busy",
    0x05: "UART TX",
    0x06: "UART RX",
    0x07: "Start flag invalide",
    0x08: "Adresse réponse invalide",
    0x09: "Commande réponse invalide",
    0x0A: "Longueur trame invalide",
    0x0B: "Checksum BMS invalide",
    0x0C: "Configuration cellules/temp absente",
    0xF0: "Défaut interne BMS actif (fault_code)",
}

_REASON_TABLES: dict[int, dict[int, str]] = {
    ErrModule.ENGINE: ENGINE_REASONS,
    ErrModule.MESH: MESH_REASONS,
    ErrModule.RADIO: RADIO_REASONS,
    ErrModule.CAN: CAN_REASONS,
    ErrModule.BMS: BMS_REASONS,
}


@dataclass(frozen=True)
class DecodedErrCode:
    raw: int
    module_id: int
    severity_id: int
    is_hw: bool
    reason_id: int
    module_name: str
    severity_name: str
    domain_name: str
    description: str


def decode_err_code(code: int) -> DecodedErrCode:
    mod = (code >> 12) & 0x0F
    sev = (code >> 10) & 0x03
    is_hw = bool((code >> 9) & 0x01)
    reason = code & 0xFF

    try:
        mod_name = ErrModule(mod).name
    except ValueError:
        mod_name = f"MOD_{mod:#X}"

    try:
        sev_name = ErrSeverity(sev).name
    except ValueError:
        sev_name = f"SEV_{sev}"

    desc = _REASON_TABLES.get(mod, {}).get(reason, f"Code raison 0x{reason:02X}")
    return DecodedErrCode(
        raw=code,
        module_id=mod,
        severity_id=sev,
        is_hw=is_hw,
        reason_id=reason,
        module_name=mod_name,
        severity_name=sev_name,
        domain_name="HW" if is_hw else "SW",
        description=desc,
    )