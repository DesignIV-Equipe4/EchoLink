#ifndef INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_
#define INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_

#include <stdint.h>

#define CAN_PROTOCOL_VERSION_MAJOR      1U
#define CAN_PROTOCOL_VERSION_MINOR      1U
#define CAN_PROTOCOL_VERSION_PATCH      0U

/* CANopen CiA 301 Base COB-IDs (StdId = Base + local_canopen_node_id [1..127]) */
#define CANOPEN_COBID_NMT               0x000U
#define CANOPEN_COBID_EMCY_BASE         0x080U
#define CANOPEN_COBID_TPDO1_BASE        0x180U  /* STM32 A -> PC A : Résultat Engine / IO */
#define CANOPEN_COBID_RPDO1_BASE        0x200U  /* PC A -> STM32 A : Commande Mesh (Engine / IO) */
#define CANOPEN_COBID_TPDO2_BASE        0x280U  /* STM32 B -> PC B : Commande reçue du Mesh */
#define CANOPEN_COBID_RPDO2_BASE        0x300U  /* PC B -> STM32 B : Retour RPM moteur */
#define CANOPEN_COBID_TPDO3_BASE        0x380U  /* STM32 -> PC     : Debug LoRa Mesh */
#define CANOPEN_COBID_RPDO3_BASE        0x400U  /* PC B -> STM32 B : Retour état IO1..IO4 */
#define CANOPEN_COBID_TPDO4_BASE        0x480U  /* STM32 -> PC     : Santé nœud & BMS */
#define CANOPEN_COBID_SDO_TX_BASE       0x580U
#define CANOPEN_COBID_SDO_RX_BASE       0x600U
#define CANOPEN_COBID_HEARTBEAT_BASE    0x700U

/* Object Dictionary Manufacturer-Specific Indices */
#define OD_IDX_PROTOCOL_VERSION         0x2000U
#define OD_IDX_RPM_THRESHOLD            0x2001U
#define OD_IDX_LOCAL_MESH_ID            0x2002U
#define OD_IDX_RADIO_TX_POWER           0x2003U
#define OD_IDX_LOCAL_IO_STATE           0x2004U

/* Flags & IO Bitmasks */
#define ECHOLINK_CMD_FLAG_ACK_REQ       (1U << 0U)
#define ECHOLINK_RPM_FLAG_ABOVE_THRESH  (1U << 0U)

#define ECHOLINK_IO1_BIT                (1U << 0U)
#define ECHOLINK_IO2_BIT                (1U << 1U)
#define ECHOLINK_IO3_BIT                (1U << 2U)
#define ECHOLINK_IO4_BIT                (1U << 3U)
#define ECHOLINK_IO_ALL_MASK            (0x0FU)

typedef enum {
    ECHOLINK_CMD_NONE                 = 0x00U,
    ECHOLINK_CMD_HEARTBEAT            = 0x01U,
    ECHOLINK_CMD_ENGINE_START_REQUEST = 0x02U,
    ECHOLINK_CMD_ENGINE_STOP_REQUEST  = 0x03U,
    ECHOLINK_CMD_MESH_PING            = 0x04U,
    ECHOLINK_CMD_TELEMETRY_REQUEST    = 0x05U,
    ECHOLINK_CMD_IO_SET_REQUEST       = 0x06U,
    ECHOLINK_CMD_IO_GET_REQUEST       = 0x07U
} echolink_cmd_t;

typedef enum {
    ECHOLINK_RES_IDLE                 = 0x00U,
    ECHOLINK_RES_FORWARDED_TO_MESH    = 0x01U,
    ECHOLINK_RES_START_SUCCESS        = 0x02U,
    ECHOLINK_RES_START_FAIL_LOW_RPM   = 0x03U,
    ECHOLINK_RES_START_FAIL_TIMEOUT   = 0x04U,
    ECHOLINK_RES_MESH_UNREACHABLE     = 0x05U,
    ECHOLINK_RES_START_REJECTED       = 0x06U,
    ECHOLINK_RES_IO_UPDATED           = 0x07U,
    ECHOLINK_RES_IO_FAILED            = 0x08U
} echolink_result_status_t;

typedef enum {
    ECHOLINK_ENGINE_OFF               = 0x00U,
    ECHOLINK_ENGINE_CRANKING          = 0x01U,
    ECHOLINK_ENGINE_RUNNING           = 0x02U,
    ECHOLINK_ENGINE_FAULT             = 0x03U
} echolink_engine_state_t;

/* RPDO1 (0x200 + NodeID): PC A -> STM32 A */
typedef struct __attribute__((packed)) {
    uint8_t cmd_id;             /* echolink_cmd_t */
    uint8_t target_mesh_id;     /* 0..255 */
    uint8_t seq_num;
    union {
        uint16_t rpm_threshold;
        struct __attribute__((packed)) {
            uint8_t io_mask;    /* Bits 0..3 : IO1..IO4 */
            uint8_t io_values;  /* Bits 0..3 : 0=OFF, 1=ON */
        } io;
    } param;
    uint8_t  flags;
    uint16_t timeout_ms;
} echolink_rpdo1_cmd_t;

/* TPDO1 (0x180 + NodeID): STM32 A -> PC A */
typedef struct __attribute__((packed)) {
    uint8_t status_code;        /* echolink_result_status_t */
    uint8_t remote_mesh_id;     /* 0..255 */
    uint8_t seq_num;
    union {
        uint16_t reported_rpm;
        struct __attribute__((packed)) {
            uint8_t actual_io_state;  /* Bits 0..3 : real state of IO1..IO4 */
            uint8_t applied_io_mask;  /* Bits 0..3 : modified IO */
        } io;
    } value;
    uint8_t  attempt_count;
    uint16_t roundtrip_ms;
} echolink_tpdo1_result_t;

/* TPDO2 (0x280 + NodeID): STM32 B -> PC B */
typedef struct __attribute__((packed)) {
    uint8_t cmd_id;             /* echolink_cmd_t */
    uint8_t source_mesh_id;     /* 0..255 */
    uint8_t seq_num;
    union {
        uint16_t rpm_threshold;
        struct __attribute__((packed)) {
            uint8_t io_mask;
            uint8_t io_values;
        } io;
    } param;
    uint8_t hops;
    int8_t  rssi_dbm;
    int8_t  snr_db;
} echolink_tpdo2_incoming_cmd_t;

/* RPDO2 (0x300 + NodeID): PC B -> STM32 B (Engine RPM) */
typedef struct __attribute__((packed)) {
    uint16_t engine_rpm;
    uint8_t  engine_state;      /* echolink_engine_state_t */
    uint8_t  reply_mesh_id;     /* 0..255 */
    uint8_t  seq_num;
    uint8_t  flags;
    uint16_t reserved;
} echolink_rpdo2_rpm_t;

/* RPDO3 (0x400 + NodeID): PC B -> STM32 B (Confirmation IO1..IO4) */
typedef struct __attribute__((packed)) {
    uint8_t  actual_io_state;   /* Bits 0..3 : real state of IO1..IO4 */
    uint8_t  applied_io_mask;   /* Bits 0..3 : modified IO */
    uint8_t  status_code;       /* ECHOLINK_RES_IO_UPDATED / ECHOLINK_RES_IO_FAILED */
    uint8_t  reply_mesh_id;     /* 0..255 */
    uint8_t  seq_num;
    uint8_t  flags;
    uint16_t reserved;
} echolink_rpdo3_io_reply_t;

/* TPDO3 (0x380 + NodeID): STM32 -> PC (LoRa Mesh Debug) */
typedef struct __attribute__((packed)) {
    uint8_t src_mesh_id;
    uint8_t dst_mesh_id;
    int8_t  rssi_dbm;
    int8_t  snr_db;
    int8_t  tx_power_dbm;
    uint8_t hop_and_ttl;        /* Low nibble: hops, High nibble: TTL */
    uint8_t radio_flags;        /* Bits 0..1: radio_state, Bit 2: rx_boost, Bits 3..7: pkt_type */
    uint8_t seq_num;
} echolink_tpdo3_mesh_debug_t;

/* TPDO4 (0x480 + NodeID): STM32 -> PC (Node & BMS Health) */
typedef struct __attribute__((packed)) {
    uint8_t  mesh_node_id;
    uint8_t  soc_percent;
    uint16_t pack_voltage_dv;   /* 0.1 V */
    int8_t   max_temp_c;
    uint8_t  radio_error;
    uint8_t  bms_fault_code;
    uint8_t  active_neighbors;
} echolink_tpdo4_health_t;

/* EMCY (0x080 + NodeID): STM32 -> PC */
typedef struct __attribute__((packed)) {
    uint16_t error_code;
    uint8_t  error_register;
    uint8_t  mesh_src_id;
    uint8_t  radio_error;
    uint8_t  bms_fault_code;
    uint8_t  sub_code;
    uint8_t  reserved;
} echolink_emcy_t;

_Static_assert(sizeof(echolink_rpdo1_cmd_t) == 8U, "RPDO1 must be 8 bytes");
_Static_assert(sizeof(echolink_tpdo1_result_t) == 8U, "TPDO1 must be 8 bytes");
_Static_assert(sizeof(echolink_tpdo2_incoming_cmd_t) == 8U, "TPDO2 must be 8 bytes");
_Static_assert(sizeof(echolink_rpdo2_rpm_t) == 8U, "RPDO2 must be 8 bytes");
_Static_assert(sizeof(echolink_rpdo3_io_reply_t) == 8U, "RPDO3 must be 8 bytes");
_Static_assert(sizeof(echolink_tpdo3_mesh_debug_t) == 8U, "TPDO3 must be 8 bytes");
_Static_assert(sizeof(echolink_tpdo4_health_t) == 8U, "TPDO4 must be 8 bytes");
_Static_assert(sizeof(echolink_emcy_t) == 8U, "EMCY must be 8 bytes");

#endif /* INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_ */