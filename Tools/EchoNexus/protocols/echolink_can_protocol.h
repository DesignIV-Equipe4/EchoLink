#ifndef INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_
#define INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_

#include <stdint.h>

#define CAN_PROTOCOL_VERSION_MAJOR  1U
#define CAN_PROTOCOL_VERSION_MINOR  1U
#define CAN_PROTOCOL_VERSION_PATCH  0U

// CANopen CiA 301 Base COB-IDs (StdId = Base + local_node_id [1..127])
#define CANOPEN_TPDO1_BASE          0x180U  // STM32 -> PC : Machine / Outputs / Verdict
#define CANOPEN_RPDO1_BASE          0x200U  // PC A -> STM32 A : Mesh Commands
#define CANOPEN_TPDO2_BASE          0x280U  // STM32 -> PC : LoRa Packet Debug
#define CANOPEN_RPDO2_BASE          0x300U  // PC B -> STM32 B : RPM & Outputs
#define CANOPEN_TPDO3_BASE          0x380U  // STM32 -> PC : Local Base Station Info
#define CANOPEN_EMCY_BASE           0x080U  // STM32 -> PC : Emergency (Error) Messages

/* Bitmasks outputs (TPDO1 / RPDO1 / RPDO2) */
#define CAN_OUT_STARTER           (1U << 0U)
#define CAN_OUT_KEY_ON              (1U << 1U)
#define CAN_OUT_HORN                (1U << 2U)
#define CAN_OUT_WARNING_LIGHT              (1U << 3U)
#define CAN_OUT_ALL_MASK            (0x0FU)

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
    uint8_t  status_or_phase; // Base: CmdStatus | Machine: StartPhase
    uint8_t  outputs;         // Bits 0..3 : STARTER, KEY_ON, HORN, WARNING_LIGHT
    uint16_t rpm;             // RPM_UNKNOWN = 0xFFFF
    int8_t   rssi_dbm;        // Latest RSSI LoRa
    int8_t   snr_db;          // Latest SNR LoRa
} can_tpdo1_state_t;

// RPDO2 (4 bytes) : PC B -> STM32 B
typedef struct __attribute__((packed)) {
    uint16_t rpm;             // RPM (0xFFFF = unknown)
    uint8_t  outputs;         // Bits 0..3 : real state of STARTER, KEY_ON, HORN, 
    uint8_t  flags;           // Bit 0 : rpm >= threshold
} can_rpdo2_sim_t;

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
    uint8_t  active_machines; // Node.machine_count
    uint8_t  tx_dropped;      // Node.tx_dropped
    uint16_t freq_100khz;     // Frequency in 100 kHz units
} can_tpdo3_base_info_t;

typedef struct __attribute__((packed)) {
    uint16_t error_code;      // err_code_t
    uint8_t  source_node_id;  // 0 = Base, 1..255 = Machine
    uint8_t  detail_lo;       // LSB context
    uint32_t rtc_epoch;       // Base RTC
} can_emcy_log_t;

_Static_assert(sizeof(can_rpdo1_cmd_t) == 4U, "RPDO1 size mismatch");
_Static_assert(sizeof(can_tpdo1_state_t) == 8U, "TPDO1 size mismatch");
_Static_assert(sizeof(can_rpdo2_sim_t) == 4U, "RPDO2 size mismatch");
_Static_assert(sizeof(can_tpdo2_lora_debug_t) == 8U, "TPDO2 size mismatch");
_Static_assert(sizeof(can_tpdo3_base_info_t) == 8U, "TPDO3 size mismatch");
_Static_assert(sizeof(can_emcy_log_t) == 8U, "EMCY size mismatch");

#endif /* INC_PROTOCOLS_ECHOLINK_CAN_PROTOCOL_H_ */