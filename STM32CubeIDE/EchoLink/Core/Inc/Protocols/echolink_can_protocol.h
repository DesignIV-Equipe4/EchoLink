#ifndef INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_
#define INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_

#include <stdint.h>

// Protocol version & table limits
#define CAN_PROTOCOL_VERSION_MAJOR  1U
#define CAN_PROTOCOL_VERSION_MINOR  8U
#define CAN_PROTOCOL_VERSION_PATCH  0U

#define CAN_TABLE_SIZE              16U     // Slots 1..16 (0 = Base / empty)

// CANopen CiA 301 COB-IDs (11-bit: Base + local_node_id [1..127], sorted by priority)
#define CANOPEN_EMCY_BASE           0x080U  // STM32 -> PC   : Emergency / error logs
#define CANOPEN_TIME_BASE           0x100U  // Base  -> PC   : Base RTC + uptime (1 Hz, not CiA TIME)
#define CANOPEN_TPDO1_BASE          0x180U  // STM32 -> PC   : Machine state / outputs / verdict
#define CANOPEN_RPDO1_BASE          0x200U  // PC    -> STM32: Mesh commands
#define CANOPEN_TPDO2_BASE          0x280U  // STM32 -> PC   : LoRa packet debug
#define CANOPEN_START_BASE          0x300U  // Base  -> PC   : Machine start progress / failure (free RPDO2 slot)
#define CANOPEN_TPDO3_BASE          0x380U  // Base  -> PC   : Local base station info
#define CANOPEN_RPDO3_BASE          0x400U  // PC    -> Base : Machine table command
#define CANOPEN_TPDO4_BASE          0x480U  // Base  -> PC   : Machine table entry / reply
#define CANOPEN_RPDO4_BASE          0x500U  // PC    -> Base : Set base RTC (replies with TIME)
#define CANOPEN_HELLO_ACK_BASE      0x580U  // STM32 -> PC   : Connection handshake reply (TSDO slot)
#define CANOPEN_HELLO_BASE          0x600U  // PC    -> STM32: Connection handshake request (RSDO slot)
#define CANOPEN_LORA_RAW_BASE       0x680U  // Base  -> PC   : LoRa packet content, segmented (before its TPDO2)

// Output bitmasks (TPDO1 / RPDO1)
#define CAN_OUT_STARTER             (1U << 0U)
#define CAN_OUT_KEY_ON              (1U << 1U)
#define CAN_OUT_HORN                (1U << 2U)
#define CAN_OUT_WARNING_LIGHT       (1U << 3U)
#define CAN_OUT_ALL_MASK            (0x0FU)

// Frame-specific flags
#define CAN_TPDO1_LOST_BIT          (1U << 7U)  // status_or_phase (base): machine lost (> MACHINE_LOST_MS)
#define CAN_LORA_DIR_TX_BIT         (1U << 7U)  // pkt_kind_dir (TPDO2): 0 = RX, 1 = TX/Forward

// TPDO1 status_or_phase (base): bits 0..2 cmd_status_t | bits 3..6 cmd_result_t | bit 7 lost
// cmd_status_t: 0 NONE, 1 AWAITING_ACK, 2 ACKED, 3 REFUSED, 4 NO_ACK (node.h)
// cmd_result_t: why the last command was REFUSED, 0 OK, 1 ENGINE_TURNING (protocol.h)
#define CAN_TPDO1_CMD_STATUS_MASK   0x07U
#define CAN_TPDO1_CMD_RESULT_SHIFT  3U
#define CAN_TPDO1_CMD_RESULT_MASK   0x0FU

// Bit-packing helpers
#define CAN_PACK_TPDO1_STATUS(status, result, lost) \
    ((uint8_t)(((status) & CAN_TPDO1_CMD_STATUS_MASK) | \
               (((result) & CAN_TPDO1_CMD_RESULT_MASK) << CAN_TPDO1_CMD_RESULT_SHIFT) | \
               ((lost) ? CAN_TPDO1_LOST_BIT : 0U)))
#define CAN_PACK_SF_TTL(sf, ttl)    ((uint8_t)((((sf) & 0x0FU) << 4U) | ((ttl) & 0x0FU)))
#define CAN_PACK_LORA_RAW_SEG(idx, count) ((uint8_t)(((idx) & 0x0FU) | (((count) & 0x0FU) << 4U)))
#define CAN_PACK_SF_BW(sf, bw)     ((uint8_t)((((bw) & 0x0FU) << 4U) | ((sf) & 0x0FU)))
#define CAN_PACK_RADIO_FLAGS(state, boost, is_base, err) \
    ((uint8_t)(((state) & 0x03U) | (((boost) ? 1U : 0U) << 2U) | (((is_base) ? 1U : 0U) << 3U) | (((err) & 0x0FU) << 4U)))

// Enums
typedef enum {
    CAN_CMD_START   = 0U,   // PAYLOAD_START
    CAN_CMD_STOP    = 1U,   // PAYLOAD_STOP
    CAN_CMD_IO_SET  = 2U    // Force output states (STARTER / KEY_ON / HORN / WARNING_LIGHT)
} echolink_can_cmd_t;

typedef enum {
    CAN_HELLO_ROLE_MACHINE = 0U,
    CAN_HELLO_ROLE_BASE    = 1U
} echolink_can_hello_role_t;

typedef enum {
    CAN_TBL_SET    = 0U,   // Assign slot local_id = machine_id, cleared from other slots (0 = delete)
    CAN_TBL_DELETE  = 1U,   // Empty slot local_id
    CAN_TBL_CLEAR   = 2U,   // Empty all slots
    CAN_TBL_READ    = 3U    // Reply: 16x TPDO4 (local_id 1..16)
} echolink_can_tbl_cmd_t;

typedef enum {
    CAN_TBL_OK          = 0U,
    CAN_TBL_INVALID_ID  = 1U,   // local_id out of range [1..16]
    CAN_TBL_FLASH_ERR   = 2U,   // Save failed, RAM unchanged
    CAN_TBL_INVALID_CMD = 3U
} echolink_can_tbl_status_t;

// RPDO1 (4B) : PC -> STM32 (Mesh control)
typedef struct __attribute__((packed)) {
    uint8_t cmd;            // echolink_can_cmd_t
    uint8_t target_id;      // Mesh node ID (0..255)
    uint8_t out_mask;       // Bits 0..3: targeted outputs
    uint8_t out_vals;       // Bits 0..3: 0 = OFF, 1 = ON
} can_rpdo1_cmd_t;

// TPDO1 (8B) : STM32 -> PC (Machine state)
typedef struct __attribute__((packed)) {
    uint8_t  machine_id;      // Mesh node ID (0..255)
    uint8_t  state;           // machine_state_t (protocol.h)
    uint8_t  status_or_phase; // Base: CAN_PACK_TPDO1_STATUS (cmd_status_t, cmd_result_t, lost) | Machine: start_phase_t
    uint8_t  outputs;         // Bits 0..3: CAN_OUT_*
    uint16_t rpm;             // RPM_UNKNOWN = 0xFFFF
    int8_t   rssi_dbm;        // Latest LoRa RSSI
    int8_t   snr_db;          // Latest LoRa SNR
} can_tpdo1_state_t;

// START (8B) : STM32 Base -> PC (Machine start progress, sent with TPDO1 on change)
// fail, lora-comm start_fail_t: 0 NONE, 1 NO_J1939, 2 ENGINE_TURNING, 3 TURNED_IN_HORN,
// 4 NO_CATCH, 5 NOT_RUNNING, 6 J1939_LOST
typedef struct __attribute__((packed)) {
    uint8_t  machine_id;      // Local ID (1..16)
    uint8_t  state;           // machine_state_t, as TPDO1 (frame self-contained)
    uint8_t  phase;           // start_phase_t: STARTING = current, START_FAILED = where it ended, else NONE
    uint8_t  attempt;         // Start attempt, 1-based (0 when not starting)
    uint8_t  max_attempts;    // node_config_t.start_attempts (same firmware constants as the machine)
    uint8_t  fail;            // start_fail_t of the last failed attempt of this start (NONE otherwise)
    uint8_t  reserved[2];
} can_start_info_t;

// TPDO2 (8B) : STM32 -> PC (LoRa packet debug)
typedef struct __attribute__((packed)) {
    uint8_t src_id;           // packet_header_t.source (0..255)
    uint8_t dst_id;           // packet_header_t.dest (0..255)
    uint8_t pkt_kind_dir;     // Bits 0..6: payload_kind_t | Bit 7: 1 = TX, 0 = RX
    uint8_t sf_ttl;           // Bits 0..3: TTL (0..15) | Bits 4..7: SF (5..12)
    int8_t  rssi_dbm;
    int8_t  snr_db;
    int8_t  tx_pwr_dbm;
    uint8_t tx_dropped;       // node_t.tx_dropped
} can_tpdo2_lora_debug_t;

// LORA_RAW (3..8B) : STM32 Base -> PC (content of the packet its TPDO2 describes)
// The LoRa packet as on air, CRC stripped (lora-comm packet_encode layout: 14 B START / STOP,
// 34 B REPORT), cut in segments queued just before the TPDO2. TXFP keeps them in queue order.
#define CAN_LORA_RAW_SEG_DATA       6U
typedef struct __attribute__((packed)) {
    uint8_t tag;              // Same for every segment of one packet, +1 per packet
    uint8_t seg;              // Bits 0..3: segment index | Bits 4..7: segment count (CAN_PACK_LORA_RAW_SEG)
    uint8_t data[CAN_LORA_RAW_SEG_DATA]; // Fewer bytes in the last segment (DLC)
} can_lora_raw_seg_t;

// TPDO3 (8B) : STM32 Base -> PC (Base station telemetry)
typedef struct __attribute__((packed)) {
    uint8_t  local_mesh_id;   // node_t.my_id (0 = BASE_ID)
    uint8_t  bw_sf;           // Bits 0..3: SF (5..12) | Bits 4..7: sx1268_lora_bw_t
    int8_t   tx_pwr_dbm;      // radio.tx_power_dbm
    uint8_t  radio_flags;     // Bits 0..1: radio_state_t | Bit 2: rx_boosted | Bit 3: is_base | Bits 4..7: radio_error_t
    uint8_t  active_machines; // Paired machines heard within MACHINE_LOST_MS
    uint8_t  tx_dropped;      // node_t.tx_dropped
    uint16_t freq_100khz;     // Frequency in 100 kHz steps
} can_tpdo3_base_info_t;

// RPDO3 (6B) : PC -> STM32 Base (Machine table command)
typedef struct __attribute__((packed)) {
    uint8_t  cmd;             // echolink_can_tbl_cmd_t
    uint8_t  local_id;        // Table slot [1..16], ignored by CLEAR / READ
    uint32_t machine_id;      // 32-bit LoRa ID (SET only)
} can_rpdo3_table_cmd_t;

// TPDO4 (8B) : STM32 Base -> PC (Table reply: 1 per SET/DELETE/CLEAR [+1 if moved], 16 per READ)
typedef struct __attribute__((packed)) {
    uint8_t  cmd;             // echolink_can_tbl_cmd_t being answered
    uint8_t  status;          // echolink_can_tbl_status_t
    uint8_t  local_id;        // Table slot [1..16] (0 if CLEAR)
    uint32_t machine_id;      // 32-bit LoRa ID (0 = empty slot)
    uint8_t  reserved;
} can_tpdo4_table_entry_t;

// RPDO4 (4B) : PC -> STM32 Base (Set RTC on connection; base answers immediately with TIME)
typedef struct __attribute__((packed)) {
    uint32_t rtc_epoch;       // Unix seconds UTC (2000..2099)
} can_rpdo4_rtc_set_t;

// HELLO (4B) : PC -> STM32 (sent on port open; no HELLO_ACK = EchoNexus closes the port)
typedef struct __attribute__((packed)) {
    uint8_t  nonce;           // Echoed in HELLO_ACK
    uint8_t  ver_major;       // EchoNexus CAN_PROTOCOL_VERSION
    uint8_t  ver_minor;
    uint8_t  reserved;
} can_hello_t;

// HELLO_ACK (8B) : STM32 -> PC (base and machine, answers every HELLO)
typedef struct __attribute__((packed)) {
    uint8_t  nonce;           // From HELLO
    uint8_t  ver_major;       // Firmware CAN_PROTOCOL_VERSION
    uint8_t  ver_minor;
    uint8_t  ver_patch;
    uint8_t  role;            // echolink_can_hello_role_t
    uint8_t  reserved[3];
} can_hello_ack_t;

// TIME (8B) : STM32 Base -> PC (Sent at 1 Hz with base telemetry)
typedef struct __attribute__((packed)) {
    uint32_t rtc_epoch;       // Base RTC Unix seconds (0 = not running)
    uint32_t uptime_ms;       // osKernelGetTickCount()
} can_time_t;

// EMCY (8B) : STM32 -> PC (Error log)
typedef struct __attribute__((packed)) {
    uint16_t error_code;      // err_code_t
    uint8_t  source_node_id;  // 0 = Base, 1..255 = Machine
    uint8_t  detail_lo;       // LSB context
    uint32_t rtc_epoch;       // Base RTC timestamp
} can_emcy_log_t;

// J1939 (29-bit) : Engine ECU -> STM32 Machine
// ID layout: priority (3b) << 26 | PGN (18b) << 8 | source address (8b)
#define J1939_ID_PGN(id)            (((id) >> 8U) & 0x3FFFFU)  // PDU2 only (PF >= 240)
#define J1939_ID_SA(id)             ((id) & 0xFFU)
#define J1939_ID_PGN_MASK           (0x3FFFFU << 8U)

// EEC1 (PGN 61444 / 0xF004, 8B, prio 3, SA 0x00) - SPN 190 Engine Speed: bytes 3..4 LE, 0.125 rpm/bit
#define J1939_PGN_EEC1              0xF004U
#define J1939_EEC1_DLC              8U
#define J1939_EEC1_SPEED_BYTE       3U
#define J1939_EEC1_SPEED_DIV        8U      // raw / 8 = rpm
#define J1939_RAW16_VALID_MAX       0xFAFFU // 0xFExx = error, 0xFFxx = not available

// Payload size assertions
_Static_assert(sizeof(can_rpdo1_cmd_t)         == 4U, "RPDO1 size mismatch");
_Static_assert(sizeof(can_tpdo1_state_t)       == 8U, "TPDO1 size mismatch");
_Static_assert(sizeof(can_start_info_t)        == 8U, "START size mismatch");
_Static_assert(sizeof(can_tpdo2_lora_debug_t)  == 8U, "TPDO2 size mismatch");
_Static_assert(sizeof(can_lora_raw_seg_t)      == 8U, "LORA_RAW size mismatch");
_Static_assert(sizeof(can_tpdo3_base_info_t)   == 8U, "TPDO3 size mismatch");
_Static_assert(sizeof(can_rpdo3_table_cmd_t)   == 6U, "RPDO3 size mismatch");
_Static_assert(sizeof(can_tpdo4_table_entry_t) == 8U, "TPDO4 size mismatch");
_Static_assert(sizeof(can_rpdo4_rtc_set_t)     == 4U, "RPDO4 size mismatch");
_Static_assert(sizeof(can_time_t)              == 8U, "TIME size mismatch");
_Static_assert(sizeof(can_hello_t)             == 4U, "HELLO size mismatch");
_Static_assert(sizeof(can_hello_ack_t)         == 8U, "HELLO_ACK size mismatch");
_Static_assert(sizeof(can_emcy_log_t)          == 8U, "EMCY size mismatch");

#endif /* INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_ */