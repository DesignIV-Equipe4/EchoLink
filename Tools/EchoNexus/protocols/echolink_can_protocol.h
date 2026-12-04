#ifndef INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_
#define INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_

#include <stdint.h>

#define CAN_PROTOCOL_VERSION_MAJOR  1U
#define CAN_PROTOCOL_VERSION_MINOR  5U
#define CAN_PROTOCOL_VERSION_PATCH  0U

// CANopen CiA 301 Base COB-IDs (StdId = Base + local_node_id [1..127])
#define CANOPEN_TPDO1_BASE          0x180U  // STM32 -> PC : Machine / Outputs / Verdict
#define CANOPEN_RPDO1_BASE          0x200U  // PC A -> STM32 A : Mesh Commands
#define CANOPEN_TPDO2_BASE          0x280U  // STM32 -> PC : LoRa Packet Debug
// 0x300 (RPDO2) free: engine RPM now comes from the ECU as J1939 EEC1, see below
#define CANOPEN_TPDO3_BASE          0x380U  // STM32 -> PC : Local Base Station Info
#define CANOPEN_RPDO3_BASE          0x400U  // PC -> STM32 base : Machine table command
#define CANOPEN_TPDO4_BASE          0x480U  // STM32 base -> PC : Machine table entry / reply
#define CANOPEN_RPDO4_BASE          0x500U  // PC -> STM32 base : Set base RTC (reply: TIME)
#define CANOPEN_EMCY_BASE           0x080U  // STM32 -> PC : Emergency (Error) Messages
#define CANOPEN_TIME_BASE           0x100U  // STM32 base -> PC : Base RTC + uptime (not CiA TIME)

// Machine table (base only): local id 1..16 <-> 32-bit LoRa machine id
// local id 0 = base, machine id 0 = empty slot
#define CAN_TABLE_SIZE              16U

/* Bitmasks outputs (TPDO1 / RPDO1) */
#define CAN_OUT_STARTER             (1U << 0U)
#define CAN_OUT_KEY_ON              (1U << 1U)
#define CAN_OUT_HORN                (1U << 2U)
#define CAN_OUT_WARNING_LIGHT       (1U << 3U)
#define CAN_OUT_ALL_MASK            (0x0FU)

// Bit 7 status_or_phase (TPDO1, base) : machine lost (no report for MACHINE_LOST_MS)
#define CAN_TPDO1_LOST_BIT          (1U << 7U)

// Bit 7 pkt_kind_dir (TPDO2) : 0 = RX LoRa, 1 = TX/Forward LoRa
#define CAN_LORA_DIR_TX_BIT         (1U << 7U)

// Helpers packing 4-bit nibbles
#define CAN_PACK_SF_TTL(sf, ttl)    ((uint8_t)((((sf) & 0x0FU) << 4U) | ((ttl) & 0x0FU)))
#define CAN_PACK_SF_BW(sf, bw)      ((uint8_t)((((bw) & 0x0FU) << 4U) | ((sf) & 0x0FU)))
#define CAN_PACK_RADIO_FLAGS(state, boost, is_base, err) \
    ((uint8_t)(((state) & 0x03U) | (((boost) ? 1U : 0U) << 2U) | (((is_base) ? 1U : 0U) << 3U) | (((err) & 0x0FU) << 4U)))
    

typedef enum {
    CAN_CMD_START   = 0U,   // PAYLOAD_START
    CAN_CMD_STOP    = 1U,   // PAYLOAD_STOP
    CAN_CMD_IO_SET  = 2U    // Force output states STARTER / KEY_ON / HORN / WARNING_LIGHT
} echolink_can_cmd_t;

typedef enum {
    CAN_TBL_SET     = 0U,   // slot local_id = machine_id, cleared from any other slot (0 = delete)
    CAN_TBL_DELETE  = 1U,   // slot local_id emptied
    CAN_TBL_CLEAR   = 2U,   // all slots emptied
    CAN_TBL_READ    = 3U    // reply: one TPDO4 per slot, local ids 1..16
} echolink_can_tbl_cmd_t;

typedef enum {
    CAN_TBL_OK          = 0U,
    CAN_TBL_INVALID_ID  = 1U,   // local_id not in 1..16
    CAN_TBL_FLASH_ERR   = 2U,   // table not saved, unchanged in RAM
    CAN_TBL_INVALID_CMD = 3U
} echolink_can_tbl_status_t;

// RPDO3 (6 bytes) : PC -> STM32 base
typedef struct __attribute__((packed)) {
    uint8_t  cmd;             // echolink_can_tbl_cmd_t
    uint8_t  local_id;        // 1..16, ignored by CLEAR / READ
    uint32_t machine_id;      // LoRa id, SET only
} can_rpdo3_table_cmd_t;

// TPDO4 (8 bytes) : STM32 base -> PC
// sent only as a reply: 1 per SET / DELETE / CLEAR (+1 for the slot a SET took the id from),
// 16 per READ. status OK: slot local_id now holds machine_id (CLEAR: local_id 0, all empty)
typedef struct __attribute__((packed)) {
    uint8_t  cmd;             // echolink_can_tbl_cmd_t being answered
    uint8_t  status;          // echolink_can_tbl_status_t
    uint8_t  local_id;        // 1..16
    uint32_t machine_id;      // 0 = empty slot
    uint8_t  reserved;
} can_tpdo4_table_entry_t;

// RPDO1 (4 bytes) : PC A -> STM32 A
typedef struct __attribute__((packed)) {
    uint8_t cmd;            // echolink_can_cmd_t
    uint8_t target_id;      // Mesh node ID (0..255)
    uint8_t out_mask;       // Bits 0..3 : targeted outputs
    uint8_t out_vals;       // Bits 0..3 : 0=OFF, 1=ON
} can_rpdo1_cmd_t;

// TPDO1 (8 bytes) : STM32 -> PC
typedef struct __attribute__((packed)) {
    uint8_t  machine_id;      // Mesh node ID (0..255)
    uint8_t  state;           // MachineState (protocol.h)
    uint8_t  status_or_phase; // Base: CmdStatus + bit 7 lost | Machine: StartPhase
    uint8_t  outputs;         // Bits 0..3 : STARTER, KEY_ON, HORN, WARNING_LIGHT
    uint16_t rpm;             // RPM_UNKNOWN = 0xFFFF
    int8_t   rssi_dbm;        // Latest RSSI LoRa
    int8_t   snr_db;          // Latest SNR LoRa
} can_tpdo1_state_t;

// TPDO2 (8 bytes) : STM32 -> PC (LoRa Debug Mesh)
typedef struct __attribute__((packed)) {
    uint8_t src_id;           // PacketHeader.source (0..255)
    uint8_t dst_id;           // PacketHeader.dest   (0..255)
    uint8_t pkt_kind_dir;     // Bits 0..6: PayloadKind | Bit 7: 1=TX, 0=RX
    uint8_t sf_ttl;           // Bits 0..3: TTL (0..15) | Bits 4..7: SF (5..12)
    int8_t  rssi_dbm;
    int8_t  snr_db;
    int8_t  tx_pwr_dbm;
    uint8_t tx_dropped;       // Node.tx_dropped
} can_tpdo2_lora_debug_t;

// TPDO3 (8 bytes) : STM32 -> PC (Base Station Info)
typedef struct __attribute__((packed)) {
    uint8_t  local_mesh_id;   // Node.my_id (0 = BASE_ID)
    uint8_t  bw_sf;           // Bits 0..3: SF (5..12) | Bits 4..7: sx1268_lora_bw_t
    int8_t   tx_pwr_dbm;      // radio.tx_power_dbm
    uint8_t  radio_flags;     // Bits 0..1: radio_state_t | Bit 2: rx_boosted | Bit 3: is_base | Bits 4..7: radio_error_t
    uint8_t  active_machines; // paired machines heard within MACHINE_LOST_MS
    uint8_t  tx_dropped;      // Node.tx_dropped
    uint16_t freq_100khz;     // Frequency in 100 kHz units
} can_tpdo3_base_info_t;

typedef struct __attribute__((packed)) {
    uint16_t error_code;      // err_code_t
    uint8_t  source_node_id;  // 0 = Base, 1..255 = Machine
    uint8_t  detail_lo;       // LSB context
    uint32_t rtc_epoch;       // Base RTC
} can_emcy_log_t;

// TIME (8 bytes) : STM32 base -> PC, with the base telemetry (1 s)
typedef struct __attribute__((packed)) {
    uint32_t rtc_epoch;       // Base RTC, unix seconds (0 = RTC not running)
    uint32_t uptime_ms;       // osKernelGetTickCount()
} can_time_t;

// RPDO4 (4 bytes) : PC -> STM32 base, sent by EchoNexus on connection
// base sets its RTC and answers with a TIME frame right away
typedef struct __attribute__((packed)) {
    uint32_t rtc_epoch;       // PC time, unix seconds UTC (2000..2099)
} can_rpdo4_rtc_set_t;

// J1939 (29-bit ids) : engine ECU -> STM32 machine (PC B simulates the ECU)
// id = priority (3 bits) << 26 | PGN (18 bits) << 8 | source address
#define J1939_ID_PGN(id)            (((id) >> 8U) & 0x3FFFFU)  // PDU2 only (PF >= 240)
#define J1939_ID_SA(id)             ((id) & 0xFFU)
#define J1939_ID_PGN_MASK           (0x3FFFFU << 8U)           // any priority / source

// EEC1, PGN 61444 (0xF004), 8 bytes, priority 3, engine #1 SA 0x00
// only SPN 190 engine speed is used: bytes 3..4 (from 0), little endian,
// 0.125 rpm/bit, 0..0xFAFF valid, 0xFExx error, 0xFFxx not available
#define J1939_PGN_EEC1              0xF004U
#define J1939_EEC1_DLC              8U
#define J1939_EEC1_SPEED_BYTE       3U
#define J1939_EEC1_SPEED_DIV        8U      // raw / 8 = rpm
#define J1939_RAW16_VALID_MAX       0xFAFFU

_Static_assert(sizeof(can_rpdo1_cmd_t) == 4U, "RPDO1 size mismatch");
_Static_assert(sizeof(can_tpdo1_state_t) == 8U, "TPDO1 size mismatch");
_Static_assert(sizeof(can_tpdo2_lora_debug_t) == 8U, "TPDO2 size mismatch");
_Static_assert(sizeof(can_tpdo3_base_info_t) == 8U, "TPDO3 size mismatch");
_Static_assert(sizeof(can_emcy_log_t) == 8U, "EMCY size mismatch");
_Static_assert(sizeof(can_rpdo3_table_cmd_t) == 6U, "RPDO3 size mismatch");
_Static_assert(sizeof(can_tpdo4_table_entry_t) == 8U, "TPDO4 size mismatch");
_Static_assert(sizeof(can_time_t) == 8U, "TIME size mismatch");
_Static_assert(sizeof(can_rpdo4_rtc_set_t) == 4U, "RPDO4 size mismatch");

#endif /* INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_ */