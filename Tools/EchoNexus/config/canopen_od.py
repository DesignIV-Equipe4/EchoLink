from enum import IntEnum


PROTOCOL_VERSION = (1, 1, 0)


class CanOpenFuncCode(IntEnum):
    NMT = 0x000
    EMCY = 0x080
    TPDO1 = 0x180
    RPDO1 = 0x200
    TPDO2 = 0x280
    RPDO2 = 0x300
    TPDO3 = 0x380
    RPDO3 = 0x400
    TPDO4 = 0x480
    RPDO4 = 0x500
    SDO_TX = 0x580
    SDO_RX = 0x600
    HEARTBEAT = 0x700


class MeshCommand(IntEnum):
    NONE = 0x00
    ENGINE_START_REQUEST = 0x01
    ENGINE_STOP_REQUEST = 0x02
    MESH_PING = 0x03
    TELEMETRY_REQUEST = 0x04
    IO_SET_REQUEST = 0x05
    IO_GET_REQUEST = 0x06


class MeshResultStatus(IntEnum):
    IDLE = 0x00
    FORWARDED_TO_MESH = 0x01
    START_SUCCESS = 0x02
    START_FAIL_LOW_RPM = 0x03
    START_FAIL_TIMEOUT = 0x04
    MESH_UNREACHABLE = 0x05
    START_REJECTED = 0x06
    IO_UPDATED = 0x07
    IO_FAILED = 0x08


class EngineState(IntEnum):
    OFF = 0x00
    CRANKING = 0x01
    RUNNING = 0x02
    FAULT = 0x03


class RadioState(IntEnum):
    IDLE = 0
    RX_RUNNING = 1
    TX_RUNNING = 2
    CAD = 3


class MeshPacketType(IntEnum):
    DATA_CMD = 0
    DATA_REPLY = 1
    ACK = 2
    ROUTE_REQ = 3
    ROUTE_REP = 4
    BEACON = 5


class NmtCommand(IntEnum):
    START_REMOTE_NODE = 0x01
    STOP_REMOTE_NODE = 0x02
    ENTER_PRE_OPERATIONAL = 0x80
    RESET_NODE = 0x81
    RESET_COMMUNICATION = 0x82


class NmtState(IntEnum):
    BOOTUP = 0x00
    STOPPED = 0x04
    OPERATIONAL = 0x05
    PRE_OPERATIONAL = 0x7F


# Indices Object Dictionary
OD_IDX_PROTOCOL_VERSION = 0x2000
OD_IDX_RPM_THRESHOLD = 0x2001
OD_IDX_LOCAL_MESH_ID = 0x2002
OD_IDX_RADIO_TX_POWER = 0x2003
OD_IDX_LOCAL_IO_STATE = 0x2004

# Flags & Masques IO1..IO4
CMD_FLAG_ACK_REQ = 1 << 0
RPM_FLAG_ABOVE_THRESHOLD = 1 << 0

IO1_BIT = 1 << 0
IO2_BIT = 1 << 1
IO3_BIT = 1 << 2
IO4_BIT = 1 << 3
IO_ALL_MASK = 0x0F

# Backends pour InnoMaker USB2CAN (Windows: gs_usb / candle, Linux: socketcan)
INNOMAKER_INTERFACES = [
    "gs_usb",
    "candle",
    "socketcan",
]

SUPPORTED_BITRATES = [125000, 250000, 500000, 1000000]