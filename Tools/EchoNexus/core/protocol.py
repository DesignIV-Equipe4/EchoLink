from __future__ import annotations

import struct
import time
from dataclasses import dataclass
from typing import Any, Optional, Tuple

from config.canopen_od import (
    CanOpenFuncCode,
    EngineState,
    MeshCommand,
    MeshPacketType,
    MeshResultStatus,
    NmtCommand,
    NmtState,
    RadioState,
)


def make_cob_id(func_code: CanOpenFuncCode, canopen_node_id: int) -> int:
    if func_code == CanOpenFuncCode.NMT:
        return 0x000
    if not (1 <= canopen_node_id <= 127):
        raise ValueError("CANopen Node ID doit être compris entre 1 et 127.")
    return int(func_code) + canopen_node_id


def split_cob_id(arb_id: int) -> Tuple[int, int]:
    return arb_id & 0x780, arb_id & 0x07F


def format_io_bits(io_state: int, io_mask: int = 0x0F) -> str:
    parts = []
    for i in range(4):
        bit = 1 << i
        if io_mask & bit:
            state = "ON" if (io_state & bit) else "OFF"
            parts.append(f"IO{i + 1}={state}")
    return " ".join(parts) if parts else "AUCUN"


@dataclass
class MeshCommandPayload:
    cmd_id: MeshCommand
    target_mesh_id: int
    seq_num: int
    rpm_threshold: int
    io_mask: int
    io_values: int
    flags: int
    timeout_ms: int


@dataclass
class MeshResultPayload:
    status_code: MeshResultStatus
    remote_mesh_id: int
    seq_num: int
    reported_rpm: int
    actual_io_state: int
    applied_io_mask: int
    attempt_count: int
    roundtrip_ms: int


@dataclass
class IncomingMeshCommandPayload:
    cmd_id: MeshCommand
    source_mesh_id: int
    seq_num: int
    rpm_threshold: int
    io_mask: int
    io_values: int
    hops: int
    rssi_dbm: int
    snr_db: int


@dataclass
class EngineRpmPayload:
    engine_rpm: int
    engine_state: EngineState
    reply_mesh_id: int
    seq_num: int
    flags: int
    reserved: int = 0


@dataclass
class IoReplyPayload:
    actual_io_state: int
    applied_io_mask: int
    status_code: MeshResultStatus
    reply_mesh_id: int
    seq_num: int
    flags: int
    reserved: int = 0


@dataclass
class LoraMeshDebugPayload:
    src_mesh_id: int
    dst_mesh_id: int
    rssi_dbm: int
    snr_db: int
    tx_power_dbm: int
    hops: int
    ttl: int
    radio_state: RadioState
    rx_boosted: bool
    pkt_type: MeshPacketType
    seq_num: int


@dataclass
class NodeHealthPayload:
    mesh_node_id: int
    soc_percent: int
    pack_voltage_v: float
    max_temp_c: int
    radio_error: int
    bms_fault_code: int
    active_neighbors: int


@dataclass
class EmcyPayload:
    error_code: int
    error_register: int
    mesh_src_id: int
    radio_error: int
    bms_fault_code: int
    sub_code: int


@dataclass
class HeartbeatPayload:
    nmt_state: int


@dataclass
class SdoPayload:
    cs: int
    index: int
    subindex: int
    value: int


@dataclass
class DecodedFrame:
    timestamp: float
    direction: str
    arb_id: int
    func_name: str
    canopen_node_id: int
    dlc: int
    raw_data: bytes
    payload: Optional[Any]
    summary: str


# -------------------- ENCODEURS --------------------

def encode_rpdo1_engine_cmd(
    canopen_node_id: int,
    cmd_id: MeshCommand,
    target_mesh_id: int,
    seq_num: int,
    rpm_threshold: int,
    flags: int = 0x01,
    timeout_ms: int = 6000,
) -> Tuple[int, bytes]:
    cob_id = make_cob_id(CanOpenFuncCode.RPDO1, canopen_node_id)
    data = struct.pack(
        "<BBBHBH",
        int(cmd_id) & 0xFF,
        target_mesh_id & 0xFF,
        seq_num & 0xFF,
        rpm_threshold & 0xFFFF,
        flags & 0xFF,
        timeout_ms & 0xFFFF,
    )
    return cob_id, data


def encode_rpdo1_io_cmd(
    canopen_node_id: int,
    cmd_id: MeshCommand,
    target_mesh_id: int,
    seq_num: int,
    io_mask: int,
    io_values: int,
    flags: int = 0x01,
    timeout_ms: int = 4000,
) -> Tuple[int, bytes]:
    cob_id = make_cob_id(CanOpenFuncCode.RPDO1, canopen_node_id)
    data = struct.pack(
        "<BBBBBBH",
        int(cmd_id) & 0xFF,
        target_mesh_id & 0xFF,
        seq_num & 0xFF,
        io_mask & 0x0F,
        io_values & 0x0F,
        flags & 0xFF,
        timeout_ms & 0xFFFF,
    )
    return cob_id, data


def encode_rpdo2_rpm(
    canopen_node_id: int,
    engine_rpm: int,
    engine_state: EngineState,
    reply_mesh_id: int,
    seq_num: int,
    flags: int = 0,
) -> Tuple[int, bytes]:
    cob_id = make_cob_id(CanOpenFuncCode.RPDO2, canopen_node_id)
    data = struct.pack(
        "<HBBBBH",
        engine_rpm & 0xFFFF,
        int(engine_state) & 0xFF,
        reply_mesh_id & 0xFF,
        seq_num & 0xFF,
        flags & 0xFF,
        0,
    )
    return cob_id, data


def encode_rpdo3_io_reply(
    canopen_node_id: int,
    actual_io_state: int,
    applied_io_mask: int,
    status_code: MeshResultStatus,
    reply_mesh_id: int,
    seq_num: int,
    flags: int = 0,
) -> Tuple[int, bytes]:
    cob_id = make_cob_id(CanOpenFuncCode.RPDO3, canopen_node_id)
    data = struct.pack(
        "<BBBBBBH",
        actual_io_state & 0x0F,
        applied_io_mask & 0x0F,
        int(status_code) & 0xFF,
        reply_mesh_id & 0xFF,
        seq_num & 0xFF,
        flags & 0xFF,
        0,
    )
    return cob_id, data


def encode_nmt(cmd: NmtCommand, target_canopen_id: int = 0) -> Tuple[int, bytes]:
    return 0x000, struct.pack("<BB", int(cmd) & 0xFF, target_canopen_id & 0x7F)


def encode_sdo_read(canopen_node_id: int, index: int, subindex: int = 0) -> Tuple[int, bytes]:
    cob_id = make_cob_id(CanOpenFuncCode.SDO_RX, canopen_node_id)
    return cob_id, struct.pack("<BHBI", 0x40, index & 0xFFFF, subindex & 0xFF, 0)


def encode_sdo_write_u32(
    canopen_node_id: int, index: int, subindex: int, value: int
) -> Tuple[int, bytes]:
    cob_id = make_cob_id(CanOpenFuncCode.SDO_RX, canopen_node_id)
    return cob_id, struct.pack("<BHBI", 0x23, index & 0xFFFF, subindex & 0xFF, value & 0xFFFFFFFF)


# -------------------- DÉCODEUR --------------------

def _safe_enum(enum_cls, value: int):
    try:
        return enum_cls(value)
    except ValueError:
        return value


def decode_can_frame(
    arb_id: int, data: bytes, direction: str = "RX", timestamp: Optional[float] = None
) -> DecodedFrame:
    ts = timestamp if timestamp is not None else time.time()
    func_base, node_id = split_cob_id(arb_id)
    dlc = len(data)

    if arb_id == 0x000 and dlc >= 2:
        cmd = _safe_enum(NmtCommand, data[0])
        cmd_name = cmd.name if isinstance(cmd, NmtCommand) else f"0x{data[0]:02X}"
        target = "ALL" if data[1] == 0 else f"Node {data[1]}"
        return DecodedFrame(ts, direction, arb_id, "NMT", data[1], dlc, data, None, f"NMT {cmd_name} -> {target}")

    if func_base == CanOpenFuncCode.RPDO1 and dlc == 8:
        cmd_raw, target_mesh, seq, param16, flags, timeout_ms = struct.unpack("<BBBHBH", data)
        io_mask = data[3] & 0x0F
        io_vals = data[4] & 0x0F
        cmd = _safe_enum(MeshCommand, cmd_raw)
        payload = MeshCommandPayload(cmd, target_mesh, seq, param16, io_mask, io_vals, flags, timeout_ms)
        cname = cmd.name if isinstance(cmd, MeshCommand) else f"0x{cmd_raw:02X}"
        if cmd in (MeshCommand.IO_SET_REQUEST, MeshCommand.IO_GET_REQUEST):
            io_txt = format_io_bits(io_vals, io_mask) if cmd == MeshCommand.IO_SET_REQUEST else f"mask=0x{io_mask:X}"
            summary = f"{cname} -> Mesh#{target_mesh} ({io_txt}, seq={seq})"
        else:
            summary = f"{cname} -> Mesh#{target_mesh} (seq={seq}, seuil={param16} RPM, to={timeout_ms}ms)"
        return DecodedFrame(ts, direction, arb_id, "RPDO1", node_id, dlc, data, payload, summary)

    if func_base == CanOpenFuncCode.TPDO1 and dlc == 8:
        st_raw, remote_mesh, seq, val16, attempts, rtt = struct.unpack("<BBBHBH", data)
        actual_io = data[3] & 0x0F
        applied_mask = data[4] & 0x0F
        st = _safe_enum(MeshResultStatus, st_raw)
        payload = MeshResultPayload(st, remote_mesh, seq, val16, actual_io, applied_mask, attempts, rtt)
        sname = st.name if isinstance(st, MeshResultStatus) else f"0x{st_raw:02X}"
        if st in (MeshResultStatus.IO_UPDATED, MeshResultStatus.IO_FAILED):
            summary = (
                f"IO Mesh#{remote_mesh}: {sname} | {format_io_bits(actual_io, 0x0F)} "
                f"(modifiés=0x{applied_mask:X}) | RTT={rtt}ms"
            )
        else:
            summary = f"Résultat Mesh#{remote_mesh}: {sname} | {val16} RPM | essais={attempts} | RTT={rtt}ms"
        return DecodedFrame(ts, direction, arb_id, "TPDO1", node_id, dlc, data, payload, summary)

    if func_base == CanOpenFuncCode.TPDO2 and dlc == 8:
        cmd_raw, src_mesh, seq, param16, hops, rssi, snr = struct.unpack("<BBBHBbb", data)
        io_mask = data[3] & 0x0F
        io_vals = data[4] & 0x0F
        cmd = _safe_enum(MeshCommand, cmd_raw)
        payload = IncomingMeshCommandPayload(cmd, src_mesh, seq, param16, io_mask, io_vals, hops, rssi, snr)
        cname = cmd.name if isinstance(cmd, MeshCommand) else f"0x{cmd_raw:02X}"
        if cmd in (MeshCommand.IO_SET_REQUEST, MeshCommand.IO_GET_REQUEST):
            io_txt = format_io_bits(io_vals, io_mask) if cmd == MeshCommand.IO_SET_REQUEST else "GET"
            summary = f"Mesh RX {cname} de Mesh#{src_mesh} ({io_txt}, hops={hops}, {rssi}dBm)"
        else:
            summary = f"Mesh RX {cname} de Mesh#{src_mesh} (seq={seq}, seuil={param16} RPM, hops={hops}, {rssi}dBm)"
        return DecodedFrame(ts, direction, arb_id, "TPDO2", node_id, dlc, data, payload, summary)

    if func_base == CanOpenFuncCode.RPDO2 and dlc == 8:
        rpm, st_raw, reply_mesh, seq, flags, res = struct.unpack("<HBBBBH", data)
        st = _safe_enum(EngineState, st_raw)
        payload = EngineRpmPayload(rpm, st, reply_mesh, seq, flags, res)
        sname = st.name if isinstance(st, EngineState) else f"0x{st_raw:02X}"
        summary = f"Engine RPM={rpm} ({sname}) -> Reply Mesh#{reply_mesh} (seq={seq})"
        return DecodedFrame(ts, direction, arb_id, "RPDO2", node_id, dlc, data, payload, summary)

    if func_base == CanOpenFuncCode.RPDO3 and dlc == 8:
        actual_io, mask, st_raw, reply_mesh, seq, flags, res = struct.unpack("<BBBBBBH", data)
        st = _safe_enum(MeshResultStatus, st_raw)
        payload = IoReplyPayload(actual_io & 0x0F, mask & 0x0F, st, reply_mesh, seq, flags, res)
        sname = st.name if isinstance(st, MeshResultStatus) else f"0x{st_raw:02X}"
        summary = f"IO Reply {sname} ({format_io_bits(actual_io, 0x0F)}) -> Mesh#{reply_mesh} (seq={seq})"
        return DecodedFrame(ts, direction, arb_id, "RPDO3", node_id, dlc, data, payload, summary)

    if func_base == CanOpenFuncCode.TPDO3 and dlc == 8:
        src, dst, rssi, snr, tx_pwr, hop_ttl, rflags, seq = struct.unpack("<BBbbbBBB", data)
        hops = hop_ttl & 0x0F
        ttl = (hop_ttl >> 4) & 0x0F
        rstate = _safe_enum(RadioState, rflags & 0x03)
        rx_boost = bool((rflags >> 2) & 0x01)
        ptype = _safe_enum(MeshPacketType, (rflags >> 3) & 0x1F)
        payload = LoraMeshDebugPayload(src, dst, rssi, snr, tx_pwr, hops, ttl, rstate, rx_boost, ptype, seq)
        pname = ptype.name if isinstance(ptype, MeshPacketType) else f"T{ptype}"
        summary = (
            f"LoRa [{pname}] #{src}->#{dst} | RSSI={rssi}dBm SNR={snr}dB "
            f"TX={tx_pwr}dBm | hops={hops}/ttl={ttl} | seq={seq}"
        )
        return DecodedFrame(ts, direction, arb_id, "TPDO3", node_id, dlc, data, payload, summary)

    if func_base == CanOpenFuncCode.TPDO4 and dlc == 8:
        mid, soc, v_dv, temp, r_err, bms_f, neigh = struct.unpack("<BBHbBBB", data)
        payload = NodeHealthPayload(mid, soc, v_dv / 10.0, temp, r_err, bms_f, neigh)
        summary = (
            f"Santé Mesh#{mid}: SOC={soc}% V={v_dv/10.0:.1f}V T={temp}°C "
            f"Voisins={neigh} RadioErr={r_err} BMSFault=0x{bms_f:02X}"
        )
        return DecodedFrame(ts, direction, arb_id, "TPDO4", node_id, dlc, data, payload, summary)

    if func_base == CanOpenFuncCode.EMCY and node_id != 0 and dlc == 8:
        ec, er, msrc, rerr, bmsf, sub, _ = struct.unpack("<HBBBBBB", data)
        payload = EmcyPayload(ec, er, msrc, rerr, bmsf, sub)
        summary = f"EMCY 0x{ec:04X} (reg=0x{er:02X}) Mesh#{msrc} RadioErr={rerr} BMS=0x{bmsf:02X}"
        return DecodedFrame(ts, direction, arb_id, "EMCY", node_id, dlc, data, payload, summary)

    if func_base == CanOpenFuncCode.HEARTBEAT and dlc >= 1:
        st = _safe_enum(NmtState, data[0])
        sname = st.name if isinstance(st, NmtState) else f"0x{data[0]:02X}"
        payload = HeartbeatPayload(data[0])
        return DecodedFrame(ts, direction, arb_id, "HB", node_id, dlc, data, payload, f"Heartbeat Node {node_id}: {sname}")

    if func_base in (CanOpenFuncCode.SDO_RX, CanOpenFuncCode.SDO_TX) and dlc == 8:
        cs, idx, sub, val = struct.unpack("<BHBI", data)
        fname = "SDO_RX" if func_base == CanOpenFuncCode.SDO_RX else "SDO_TX"
        payload = SdoPayload(cs, idx, sub, val)
        summary = f"{fname} cs=0x{cs:02X} idx=0x{idx:04X}:{sub:02X} val=0x{val:08X} ({val})"
        return DecodedFrame(ts, direction, arb_id, fname, node_id, dlc, data, payload, summary)

    return DecodedFrame(ts, direction, arb_id, "RAW", node_id, dlc, data, None, f"Trame non mappée ({data.hex(' ').upper()})")