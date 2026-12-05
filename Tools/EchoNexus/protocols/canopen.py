from __future__ import annotations

import struct
import time
import datetime
from dataclasses import dataclass
from enum import IntEnum
from typing import Any, Optional, Tuple
from protocols.error_codes import DecodedErrCode, ErrModule, decode_err_code
from protocols.j1939 import decode_eec1, id_pgn, id_sa


# CAN_PROTOCOL_VERSION (echolink_can_protocol.h), envoyée dans HELLO
CAN_PROTOCOL_VERSION = (1, 8, 0)

RPM_UNKNOWN = 0xFFFF

OUT_STARTER = 1 << 0
OUT_KEY_ON = 1 << 1
OUT_HORN = 1 << 2
OUT_WARNING_LIGHT = 1 << 3
OUT_ALL_MASK = 0x0F

OUTPUT_DEFS: tuple[tuple[int, str, str], ...] = (
    (OUT_STARTER, "STARTER", "STARTER"),
    (OUT_KEY_ON, "KEY_ON", "ON"),
    (OUT_HORN, "HORN", "HORN"),
    (OUT_WARNING_LIGHT, "WARNING_LIGHT", "WARNING_LIGHT"),
)

LORA_DIR_TX_BIT = 1 << 7
# TPDO1 status_or_phase (base) : bits 0..2 CmdStatus | bits 3..6 CmdResult | bit 7 perdue
TPDO1_CMD_STATUS_MASK = 0x07
TPDO1_CMD_RESULT_SHIFT = 3
TPDO1_CMD_RESULT_MASK = 0x0F
TPDO1_LOST_BIT = 1 << 7  # machine perdue, plus de rapport

INNOMAKER_BACKENDS = ["candle", "gs_usb", "socketcan"]
BITRATES = [125000, 250000, 500000, 1000000]

# Correspondance exacte avec sx1268_lora_bw_t (sx1268.h)
LORA_BW_LABELS: dict[int, str] = {
    0x00: "7.8 kHz",
    0x08: "10.4 kHz",
    0x01: "15.6 kHz",
    0x09: "20.8 kHz",
    0x02: "31.2 kHz",
    0x0A: "41.7 kHz",
    0x03: "62.5 kHz",
    0x04: "125 kHz",
    0x05: "250 kHz",
    0x06: "500 kHz",
}

RADIO_STATE_LABELS: dict[int, str] = {
    0: "IDLE",
    1: "RX",
    2: "TX",
    3: "CAD",
}

RADIO_ERR_LABELS: dict[int, str] = {
    0:  "OK",
    1:  "NULL_PTR",
    2:  "PARAM",
    3:  "FREQ",
    4:  "NO_COMM",
    5:  "BUSY_TO",
    6:  "SPI",
    7:  "CMD_REJ",
    8:  "REG_ERR",
    9:  "CALIB",
    10: "TCXO",
    11: "RF_FAULT",
    12: "OVERFLOW",
}


class CobIdBase(IntEnum):
    EMCY = 0x080
    TIME = 0x100
    TPDO1 = 0x180
    RPDO1 = 0x200
    TPDO2 = 0x280
    START = 0x300  # base -> PC : progression du démarrage (créneau RPDO2 libre)
    TPDO3 = 0x380
    RPDO3 = 0x400
    TPDO4 = 0x480
    RPDO4 = 0x500
    HELLO_ACK = 0x580  # STM32 -> PC : réponse à HELLO (créneau TSDO)
    HELLO = 0x600  # PC -> STM32 : poignée de main à l'ouverture du port (créneau RSDO)
    LORA_RAW = 0x680  # base -> PC : contenu du paquet LoRa en segments, juste avant son TPDO2
    HEARTBEAT = 0x700

class HelloRole(IntEnum):
    MACHINE = 0
    BASE = 1


class CanCommand(IntEnum):
    START = 0
    STOP = 1
    OUTPUT_SET = 2


# Table machines (base) : ID local 1..16 <-> ID machine LoRa 32 bits, 0 = vide
MACHINE_TABLE_SIZE = 16


class TableCmd(IntEnum):
    SET = 0
    DELETE = 1
    CLEAR = 2
    READ = 3


class TableStatus(IntEnum):
    OK = 0
    INVALID_ID = 1
    FLASH_ERR = 2
    INVALID_CMD = 3


class MachineState(IntEnum):
    STOPPED = 0
    STARTING = 1
    RUNNING = 2
    START_FAILED = 3
    STOPPING = 4
    STOP_FAILED = 5


# libellés de l'interface (badges, fil d'activité) ; le débogage garde les noms du protocole
MACHINE_STATE_LABELS: dict[int, str] = {
    MachineState.STOPPED: "ARRÊTÉ",
    MachineState.STARTING: "DÉMARRAGE",
    MachineState.RUNNING: "DÉMARRÉ",
    MachineState.START_FAILED: "ÉCHEC DÉMARRAGE",
    MachineState.STOPPING: "ARRÊT EN COURS",
    MachineState.STOP_FAILED: "ÉCHEC ARRÊT",
}


class CmdStatus(IntEnum):  # lora-comm node.h
    NONE = 0
    AWAITING_ACK = 1
    ACKED = 2  # acceptée
    REFUSED = 3  # acquittée mais pas exécutée : CmdResult dit pourquoi
    NO_ACK = 4


class CmdResult(IntEnum):  # lora-comm protocol.h
    OK = 0  # acceptée, ou déjà faite
    ENGINE_TURNING = 1  # START refusé : moteur en rotation, relais non touchés


CMD_RESULT_LABELS: dict[int, str] = {
    CmdResult.OK: "OK",
    CmdResult.ENGINE_TURNING: "MOTEUR EN ROTATION",
}


def fmt_cmd_status(status: CmdStatus, result: int) -> str:
    """CMD pour l'affichage : REFUSED porte sa raison."""
    if status == CmdStatus.REFUSED:
        return f"REFUSED ({CMD_RESULT_LABELS.get(result, f'raison {result}')})"
    return status.name


class StartPhase(IntEnum):  # lora-comm protocol.h
    NONE = 0  # pas en démarrage
    CHECK = 1  # contact mis, attente de la 1re lecture J1939 : doit être 0
    HORN = 2
    CRANK = 3  # démarreur, jusqu'à crank_rpm ou start_attempt_ms
    CRANK_HOLD = 4  # crank_rpm atteint, démarreur maintenu crank_hold_ms
    SETTLE = 5  # retour au contact, puis vérification du régime
    PAUSE = 6  # tentative échouée, contact coupé avant la suivante


START_PHASE_LABELS: dict[int, str] = {
    StartPhase.NONE: "--",
    StartPhase.CHECK: "VÉRIF. J1939",
    StartPhase.HORN: "KLAXON",
    StartPhase.CRANK: "LANCEMENT",
    StartPhase.CRANK_HOLD: "MAINTIEN DÉMARREUR",
    StartPhase.SETTLE: "STABILISATION",
    StartPhase.PAUSE: "PAUSE",
}


class StartFail(IntEnum):  # lora-comm protocol.h : pourquoi le dernier essai a échoué
    NONE = 0
    NO_J1939 = 1  # CHECK : aucune lecture J1939 dans start_check_ms
    ENGINE_TURNING = 2  # CHECK : première lecture différente de 0
    TURNED_IN_HORN = 3  # HORN : moteur tourné pendant l'avertissement
    NO_CATCH = 4  # CRANK : crank_rpm jamais atteint dans start_attempt_ms
    NOT_RUNNING = 5  # SETTLE : sous running_rpm une fois stabilisé
    J1939_LOST = 6  # toute phase : J1939 perdu après avoir été lu


START_FAIL_LABELS: dict[int, str] = {
    StartFail.NONE: "--",
    StartFail.NO_J1939: "pas de J1939 (ECU muet contact mis)",
    StartFail.ENGINE_TURNING: "moteur déjà en rotation avant lancement",
    StartFail.TURNED_IN_HORN: "moteur tourné pendant le klaxon",
    StartFail.NO_CATCH: "moteur n'a pas pris (crank_rpm non atteint)",
    StartFail.NOT_RUNNING: "moteur retombé après lancement (sous running_rpm)",
    StartFail.J1939_LOST: "J1939 perdu pendant l'essai",
}


def fmt_start_phase(phase: int) -> str:
    return START_PHASE_LABELS.get(phase, f"PHASE {phase}")


def fmt_start_fail(fail: int) -> str:
    return START_FAIL_LABELS.get(fail, f"raison {fail}")


class LoraPayloadKind(IntEnum):
    START = 0
    STOP = 1
    REPORT = 2
    OUTPUT_SET = 3


LORA_KIND_HELP: dict[int, str] = {
    LoraPayloadKind.START: "Commande de démarrage : la machine lance sa séquence (vérif. J1939, klaxon, démarreur).",
    LoraPayloadKind.STOP: "Commande d'arrêt moteur.",
    LoraPayloadKind.REPORT: "Rapport d'état de la machine (état, phase, régime, batterie) ; "
                            "porte l'acquittement quand il répond à une commande.",
    LoraPayloadKind.OUTPUT_SET: "Forçage des sorties (pas encore envoyé en LoRa par le firmware).",
}

# TTL donné à chaque paquet émis (NodeConfig.default_ttl, lora_app.c) ;
# chaque relais le décrémente : relais = LORA_DEFAULT_TTL - TTL reçu
LORA_DEFAULT_TTL = 8

# SNR minimal de démodulation LoRa par SF (SX126x)
LORA_SNR_LIMIT_DB: dict[int, float] = {
    5: -2.5, 6: -5.0, 7: -7.5, 8: -10.0, 9: -12.5, 10: -15.0, 11: -17.5, 12: -20.0,
}


def lora_snr_margin(sf: int, snr_db: int) -> Optional[float]:
    """Marge du SNR sur la limite de démodulation du SF, None si SF inconnu."""
    limit = LORA_SNR_LIMIT_DB.get(sf)
    return None if limit is None else snr_db - limit


def fmt_snr_margin(margin: float) -> str:
    if margin >= 10:
        quality = "bonne"
    elif margin >= 5:
        quality = "correcte"
    elif margin >= 0:
        quality = "faible"
    else:
        quality = "sous la limite"
    return f"{margin:+.1f} dB ({quality})"


@dataclass
class CmdPayload:
    cmd: CanCommand
    target_id: int
    out_mask: int
    out_vals: int


@dataclass
class MachineStatePayload:
    machine_id: int
    state: MachineState
    status_or_phase: int  # CmdStatus (base), bits CmdResult / perdue retirés
    outputs: int
    rpm: int
    rssi_dbm: int
    snr_db: int
    lost: bool = False
    cmd_result: int = CmdResult.OK  # pourquoi la dernière commande a été REFUSED

    @property
    def key_start(self) -> bool:
        return bool(self.outputs & OUT_STARTER)

    @property
    def key_on(self) -> bool:
        return bool(self.outputs & OUT_KEY_ON)

    @property
    def horn(self) -> bool:
        return bool(self.outputs & OUT_HORN)

    @property
    def warning_light(self) -> bool:
        return bool(self.outputs & OUT_WARNING_LIGHT)


@dataclass
class StartInfoPayload:
    machine_id: int
    state: Any  # MachineState (ou int inconnu)
    phase: int  # StartPhase : en cours (STARTING) ou là où il a fini (START_FAILED)
    attempt: int  # 1.., 0 hors démarrage
    max_attempts: int
    fail: int  # StartFail du dernier essai échoué de ce démarrage

    @property
    def attempt_text(self) -> str:
        return f"{self.attempt}/{self.max_attempts}" if self.attempt else "--"


# ---- Contenu LoRa (LORA_RAW) : paquet lora-comm tel qu'émis, sans CRC ----
LORA_BASE_ID = 0  # BASE_ID lora-comm
LORA_RAW_SEG_DATA = 6
BATTERY_SOC_UNKNOWN = 0xFF


@dataclass
class LoraRawSegment:
    tag: int  # identique pour tous les segments d'un paquet
    index: int
    count: int
    data: bytes


@dataclass
class LoraReport:
    ack_id: int  # id du paquet commande acquitté, 0 = rapport spontané
    result: int  # CmdResult de la commande acquittée
    state: Any  # MachineState (ou int)
    phase: int  # StartPhase
    attempt: int  # essai de démarrage, 0 hors démarrage
    fail: int  # StartFail du dernier essai échoué
    rpm: int  # RPM_UNKNOWN si pas de lecture récente
    error_code: int  # 0 = aucune erreur liée
    error_detail: int
    soc: int  # %, BATTERY_SOC_UNKNOWN sans lecture récente
    voltage_dv: int  # 0.1 V
    current_da: int  # 0.1 A, signé


@dataclass
class LoraPacket:
    source: int  # ID LoRa 32 bits, 0 = base
    dest: int
    packet_id: int
    ttl: int
    kind: Any  # LoraPayloadKind (ou int)
    report: Optional[LoraReport]  # REPORT seulement
    raw: bytes


def decode_lora_packet(body: bytes) -> Optional[LoraPacket]:
    """Paquet lora-comm sans CRC (packet_decode, protocol.c), None si invalide."""
    if len(body) < 14:
        return None
    source, dest, pid, ttl, kind = struct.unpack_from("<IIIBB", body)
    report = None
    if kind in (LoraPayloadKind.START, LoraPayloadKind.STOP):
        if len(body) != 14:
            return None
    elif kind == LoraPayloadKind.REPORT:
        if len(body) != 34:
            return None
        (ack, result, state, phase, attempt, fail, rpm, err, det,
         soc, volt, cur) = struct.unpack_from("<IBBBBBHHHBHh", body, 14)
        report = LoraReport(ack, result, _enum(MachineState, state), phase, attempt, fail, rpm,
                            err, det, soc, volt, cur)
    else:
        return None
    return LoraPacket(source, dest, pid, ttl, _enum(LoraPayloadKind, kind), report, bytes(body))


@dataclass
class LoraDebugPayload:
    src_id: int
    dst_id: int
    kind: int
    is_tx: bool
    sf: int
    ttl: int
    rssi_dbm: int
    snr_db: int
    tx_pwr_dbm: int
    tx_dropped: int
    packet: Optional[LoraPacket] = None  # contenu (LORA_RAW), rattaché par le manager


@dataclass
class BaseInfoPayload:
    local_mesh_id: int
    sf: int
    bw_code: int
    tx_pwr_dbm: int
    radio_state: int
    rx_boosted: bool
    is_base: bool
    radio_error: int
    active_machines: int
    tx_dropped: int
    freq_mhz: float


@dataclass
class HelloPayload:
    nonce: int
    ver_major: int
    ver_minor: int


@dataclass
class HelloAckPayload:
    nonce: int
    ver_major: int
    ver_minor: int
    ver_patch: int
    role: Any  # HelloRole (ou int inconnu)

    @property
    def version_text(self) -> str:
        return f"{self.ver_major}.{self.ver_minor}.{self.ver_patch}"

    @property
    def role_text(self) -> str:
        return self.role.name if isinstance(self.role, HelloRole) else f"RÔLE {self.role}"

    @property
    def is_base(self) -> bool:
        return self.role == HelloRole.BASE


@dataclass
class BaseTimePayload:
    rtc_epoch: int  # RTC de la base, secondes unix (0 = RTC arrêtée)
    uptime_ms: int


@dataclass
class TableCmdPayload:
    cmd: TableCmd
    local_id: int
    machine_id: int


@dataclass
class TableEntryPayload:
    cmd: TableCmd
    status: TableStatus
    local_id: int
    machine_id: int  # 0 = vide


def fmt_machine_id(machine_id: int) -> str:
    return "--" if machine_id == 0 else f"0x{machine_id:08X} ({machine_id})"


@dataclass
class DecodedFrame:
    timestamp: float
    direction: str
    arb_id: int
    service: str
    node_id: int
    raw: bytes
    payload: Optional[Any]
    summary: str
    extended: bool = False  # identifiant 29 bits (J1939)

    @property
    def id_text(self) -> str:
        return f"0x{self.arb_id:08X}" if self.extended else f"0x{self.arb_id:03X}"

@dataclass
class EmcyLogPayload:
    error_code: int
    source_node_id: int   # 0 = Base, 1..16 = ID local machine, 0xFF = non appairée
    detail_lo: int
    rtc_epoch: int        # Timestamp RTC assigné par la base (0 si absent)
    decoded: DecodedErrCode

    @property
    def source_label(self) -> str:
        return "BASE" if self.source_node_id == 0 else f"Mesh#{self.source_node_id}"

    @property
    def detail_text(self) -> str:
        """Le détail décodé quand le code en définit un, sinon ""."""
        return describe_err_detail(self.error_code, self.detail_lo)

    @property
    def full_description(self) -> str:
        d = self.detail_text
        return f"{self.decoded.description} : {d}" if d else self.decoded.description

    @property
    def rtc_str(self) -> str:
        if self.rtc_epoch == 0:
            return "-- (sans RTC)"
        dt = datetime.datetime.fromtimestamp(self.rtc_epoch, tz=datetime.timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


def describe_err_detail(error_code: int, detail: int) -> str:
    """Détail des codes qui en portent un (echolink_error_code_protocol.h)."""
    mod, reason = (error_code >> 12) & 0x0F, error_code & 0xFF
    if mod == ErrModule.ENGINE:
        if reason == 0x02:  # START_MAX_ROUNDS : StartFail du dernier essai
            return fmt_start_fail(detail)
        if reason == 0x05:  # STALLED : 1 = J1939 perdu
            return "J1939 perdu, moteur coupé" if detail == 1 else "calage (0 RPM)"
    if mod == ErrModule.MESH and reason == 0x05:  # CMD_REFUSED : CmdResult
        return CMD_RESULT_LABELS.get(detail, f"raison {detail}")
    return ""


def cob_id(base: CobIdBase, canopen_node_id: int) -> int:
    return int(base) + (canopen_node_id & 0x7F)


def fmt_sf(sf: int) -> str:
    return f"SF{sf}" if 5 <= sf <= 12 else "--"


def fmt_outputs(bits: int, mask: int = OUT_ALL_MASK, active_only: bool = False) -> str:
    if active_only:
        active = [short for bit, _, short in OUTPUT_DEFS if (mask & bit) and (bits & bit)]
        return " ".join(active) if active else "OFF"
    parts = [f"{name}:{'ON' if (bits & bit) else 'OFF'}" for bit, name, _ in OUTPUT_DEFS if mask & bit]
    return " ".join(parts) if parts else "-"


def encode_rpdo1(node_id: int, cmd: CanCommand, target_id: int, out_mask: int = 0, out_vals: int = 0) -> Tuple[int, bytes]:
    return cob_id(CobIdBase.RPDO1, node_id), struct.pack(
        "<BBBB", int(cmd), target_id & 0xFF, out_mask & OUT_ALL_MASK, out_vals & OUT_ALL_MASK
    )


def encode_rpdo3(node_id: int, cmd: TableCmd, local_id: int = 0, machine_id: int = 0) -> Tuple[int, bytes]:
    return cob_id(CobIdBase.RPDO3, node_id), struct.pack(
        "<BBI", int(cmd), local_id & 0xFF, machine_id & 0xFFFFFFFF
    )


def encode_rpdo4(node_id: int, rtc_epoch: int) -> Tuple[int, bytes]:
    """Réglage RTC de la base : secondes unix UTC."""
    return cob_id(CobIdBase.RPDO4, node_id), struct.pack("<I", rtc_epoch & 0xFFFFFFFF)


def encode_hello(node_id: int, nonce: int) -> Tuple[int, bytes]:
    """Poignée de main : le STM32 répond HELLO_ACK avec le même nonce."""
    major, minor, _ = CAN_PROTOCOL_VERSION
    return cob_id(CobIdBase.HELLO, node_id), struct.pack("<BBBx", nonce & 0xFF, major, minor)


def _fmt_utc(epoch: int) -> str:
    return datetime.datetime.fromtimestamp(epoch, tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def _enum(cls, val: int):
    try:
        return cls(val)
    except ValueError:
        return val


def decode_j1939(arb_id: int, data: bytes, direction: str, now: float) -> DecodedFrame:
    sa = id_sa(arb_id)
    p = decode_eec1(arb_id, data)
    if p is not None:
        summary = f"EEC1 régime {p.rpm_text} (brut 0x{p.raw:04X}) | SA 0x{sa:02X}"
        return DecodedFrame(now, direction, arb_id, "EEC1", sa, data, p, summary, extended=True)
    summary = f"PGN 0x{id_pgn(arb_id):05X} SA 0x{sa:02X} | {data.hex(' ').upper()}"
    return DecodedFrame(now, direction, arb_id, "J1939", sa, data, None, summary, extended=True)


def decode_frame(arb_id: int, data: bytes, direction: str = "RX", ts: Optional[float] = None,
                 extended: bool = False) -> DecodedFrame:
    now = ts if ts is not None else time.time()
    if extended:
        return decode_j1939(arb_id, data, direction, now)
    base, node_id = arb_id & 0x780, arb_id & 0x07F
    n = len(data)

    if base == CobIdBase.RPDO1 and n == 4:
        c, target, mask, vals = struct.unpack("<BBBB", data)
        cmd = _enum(CanCommand, c)
        p = CmdPayload(cmd, target, mask & OUT_ALL_MASK, vals & OUT_ALL_MASK)
        cname = cmd.name if isinstance(cmd, CanCommand) else f"CMD({c})"
        extra = f" [{fmt_outputs(vals, mask)}]" if cmd == CanCommand.OUTPUT_SET else ""
        return DecodedFrame(now, direction, arb_id, "RPDO1", node_id, data, p, f"{cname} -> Mesh#{target}{extra}")

    if base == CobIdBase.TPDO1 and n == 8:
        mid, st_raw, sp, outs, rpm, rssi, snr = struct.unpack("<BBBBHbb", data)
        lost = bool(sp & TPDO1_LOST_BIT)
        result = (sp >> TPDO1_CMD_RESULT_SHIFT) & TPDO1_CMD_RESULT_MASK
        sp &= TPDO1_CMD_STATUS_MASK
        st = _enum(MachineState, st_raw)
        p = MachineStatePayload(mid, st, sp, outs & OUT_ALL_MASK, rpm, rssi, snr, lost, result)
        st_txt = st.name if isinstance(st, MachineState) else f"ST({st_raw})"
        rpm_txt = "--" if rpm == RPM_UNKNOWN else f"{rpm} RPM"
        cmd_st = _enum(CmdStatus, sp)
        sp_txt = fmt_cmd_status(cmd_st, result) if isinstance(cmd_st, CmdStatus) else str(sp)
        if lost:
            st_txt = f"PERDU, dernier état {st_txt}"
        summary = f"Mesh#{mid} {st_txt} ({sp_txt}) | {rpm_txt} | [{fmt_outputs(outs, active_only=True)}] | {rssi}dBm/{snr:+d}dB"
        return DecodedFrame(now, direction, arb_id, "TPDO1", node_id, data, p, summary)

    if base == CobIdBase.START and n == 8:
        mid, st_raw, phase, attempt, max_att, fail = struct.unpack("<BBBBBB2x", data)
        p = StartInfoPayload(mid, _enum(MachineState, st_raw), phase, attempt, max_att, fail)
        if phase == StartPhase.NONE and attempt == 0:
            summary = f"Mesh#{mid} pas de démarrage en cours"
        else:
            summary = f"Mesh#{mid} essai {p.attempt_text} · {fmt_start_phase(phase)}"
            if fail != StartFail.NONE:
                summary += f" | dernier échec : {fmt_start_fail(fail)}"
        return DecodedFrame(now, direction, arb_id, "START", node_id, data, p, summary)

    if base == CobIdBase.TPDO2 and n == 8:
        src, dst, kd, sf_ttl, rssi, snr, pwr, drop = struct.unpack("<BBBBbbbB", data)
        is_tx = bool(kd & LORA_DIR_TX_BIT)
        kind = _enum(LoraPayloadKind, kd & 0x7F)
        ttl = sf_ttl & 0x0F
        sf = (sf_ttl >> 4) & 0x0F
        p = LoraDebugPayload(src, dst, kind, is_tx, sf, ttl, rssi, snr, pwr, drop)
        kname = kind.name if isinstance(kind, LoraPayloadKind) else f"K{kd & 0x7F}"
        d_txt = "TX" if is_tx else "RX"
        summary = f"LoRa {d_txt} [{kname}] #{src}->#{dst} | {fmt_sf(sf)} TTL={ttl} | {rssi}dBm {snr:+d}dB | TX={pwr}dBm | drop={drop}"
        return DecodedFrame(now, direction, arb_id, "TPDO2", node_id, data, p, summary)

    if base == CobIdBase.LORA_RAW and 3 <= n <= 8:
        tag, seg = data[0], data[1]
        p = LoraRawSegment(tag, seg & 0x0F, (seg >> 4) & 0x0F, bytes(data[2:]))
        return DecodedFrame(now, direction, arb_id, "LORA_RAW", node_id, data, p,
                            f"Contenu LoRa #{tag} segment {p.index + 1}/{p.count}")

    if base == CobIdBase.TPDO3 and n == 8:
        mid, bw_sf, pwr, rflags, machines, drop, freq_100k = struct.unpack("<BBbBBBH", data)
        sf = bw_sf & 0x0F
        bw_code = (bw_sf >> 4) & 0x0F
        rstate = rflags & 0x03
        boost = bool((rflags >> 2) & 0x01)
        is_base = bool((rflags >> 3) & 0x01)
        rerr = (rflags >> 4) & 0x0F
        freq_mhz = freq_100k / 10.0
        p = BaseInfoPayload(mid, sf, bw_code, pwr, rstate, boost, is_base, rerr, machines, drop, freq_mhz)
        role_txt = "BASE" if is_base else "MACHINE"
        bw_txt = LORA_BW_LABELS.get(bw_code, f"BW({bw_code})")
        st_txt = RADIO_STATE_LABELS.get(rstate, str(rstate))
        summary = f"Local [{role_txt} #{mid}] {freq_mhz:.1f}MHz {fmt_sf(sf)}/{bw_txt} TX={pwr}dBm {st_txt} | Nœuds={machines} Drop={drop}"
        return DecodedFrame(now, direction, arb_id, "TPDO3", node_id, data, p, summary)

    if base == CobIdBase.RPDO4 and n == 4:
        (rtc,) = struct.unpack("<I", data)
        return DecodedFrame(now, direction, arb_id, "RPDO4", node_id, data, None,
                            f"Réglage RTC base -> {_fmt_utc(rtc)}")

    if base == CobIdBase.TIME and n == 8:
        rtc, up = struct.unpack("<II", data)
        p = BaseTimePayload(rtc, up)
        rtc_txt = "RTC arrêtée" if rtc == 0 else datetime.datetime.fromtimestamp(
            rtc, tz=datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        return DecodedFrame(now, direction, arb_id, "TIME", node_id, data, p,
                            f"Base RTC {rtc_txt} | up {up / 1000:.1f} s")

    if base == CobIdBase.RPDO3 and n == 6:
        c, lid, mid = struct.unpack("<BBI", data)
        cmd = _enum(TableCmd, c)
        p = TableCmdPayload(cmd, lid, mid)
        cname = cmd.name if isinstance(cmd, TableCmd) else f"CMD({c})"
        if cmd == TableCmd.SET:
            summary = f"Table {cname} #{lid} = {fmt_machine_id(mid)}"
        elif cmd == TableCmd.DELETE:
            summary = f"Table {cname} #{lid}"
        else:
            summary = f"Table {cname}"
        return DecodedFrame(now, direction, arb_id, "RPDO3", node_id, data, p, summary)

    if base == CobIdBase.TPDO4 and n == 8:
        c, st_raw, lid, mid, _ = struct.unpack("<BBBIB", data)
        cmd = _enum(TableCmd, c)
        st = _enum(TableStatus, st_raw)
        p = TableEntryPayload(cmd, st, lid, mid)
        cname = cmd.name if isinstance(cmd, TableCmd) else f"CMD({c})"
        st_txt = st.name if isinstance(st, TableStatus) else f"ST({st_raw})"
        slot = "toutes" if cmd == TableCmd.CLEAR else f"#{lid}"
        summary = f"Table {cname} {st_txt} | {slot} = {fmt_machine_id(mid)}"
        return DecodedFrame(now, direction, arb_id, "TPDO4", node_id, data, p, summary)

    if base == CobIdBase.HELLO and n == 4:
        nonce, major, minor = struct.unpack("<BBBx", data)
        return DecodedFrame(now, direction, arb_id, "HELLO", node_id, data, HelloPayload(nonce, major, minor),
                            f"Connexion EchoNexus (protocole {major}.{minor}) nonce=0x{nonce:02X}")

    if base == CobIdBase.HELLO_ACK and n == 8:
        nonce, major, minor, patch, role = struct.unpack("<BBBBB3x", data)
        p = HelloAckPayload(nonce, major, minor, patch, _enum(HelloRole, role))
        return DecodedFrame(now, direction, arb_id, "HELLO_ACK", node_id, data, p,
                            f"EchoLink {p.role_text} (protocole {p.version_text}) nonce=0x{nonce:02X}")

    if base == CobIdBase.HEARTBEAT and n >= 1:
        return DecodedFrame(now, direction, arb_id, "HB", node_id, data, None, f"Heartbeat Node#{node_id} = 0x{data[0]:02X}")

    if base == CobIdBase.EMCY and n == 8:
        err_code, src_id, detail_lo, rtc_epoch = struct.unpack("<HBBI", data)
        dec = decode_err_code(err_code)
        p = EmcyLogPayload(err_code, src_id, detail_lo, rtc_epoch, dec)
        summary = (
            f"EMCY [{dec.severity_name}/{dec.domain_name}] {p.source_label} "
            f"{dec.module_name}: {p.full_description} (0x{err_code:04X}, det=0x{detail_lo:02X})"
        )
        return DecodedFrame(now, direction, arb_id, "EMCY", node_id, data, p, summary)

    return DecodedFrame(now, direction, arb_id, "RAW", node_id, data, None, data.hex(" ").upper())