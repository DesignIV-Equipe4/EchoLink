#pragma once

#include <stddef.h>
#include <stdint.h>

// sizes: header = source + dest + id + ttl, kind, report, crc32
#define PACKET_HEADER_SIZE 13
#define PACKET_REPORT_SIZE 20
#define PACKET_CRC_SIZE 4
#define PACKET_MAX_SIZE                                                        \
  (PACKET_HEADER_SIZE + 1 + PACKET_REPORT_SIZE + PACKET_CRC_SIZE)

typedef struct {
  uint32_t source;
  uint32_t dest;
  uint32_t id;
  uint8_t ttl;
} PacketHeader;

typedef enum {
  PAYLOAD_START = 0,
  PAYLOAD_STOP = 1,
  PAYLOAD_REPORT = 2,
} __attribute__((packed)) PayloadKind;

typedef enum {
  MACHINE_STOPPED = 0,
  MACHINE_STARTING,
  MACHINE_RUNNING,
  MACHINE_START_FAILED,
  MACHINE_STOPPING,
  MACHINE_STOP_FAILED,
  MACHINE_STATE_COUNT,
} MachineState;

// where a start is, reported while MACHINE_STARTING
typedef enum {
  PHASE_NONE = 0,   // not starting
  PHASE_CHECK,      // key on, waiting for J1939: must first read rpm 0
  PHASE_HORN,       // warning blast
  PHASE_CRANK,      // starter, until crank_rpm or start_attempt_ms
  PHASE_CRANK_HOLD, // crank_rpm reached, starter kept crank_hold_ms
  PHASE_SETTLE,     // key back to on, then running check
  PHASE_PAUSE,      // attempt failed, key off, wait before the next one
  PHASE_COUNT,
} StartPhase;

// outcome of the command an ack answers
typedef enum {
  CMD_RESULT_OK = 0,             // accepted, or already done
  CMD_RESULT_ENGINE_TURNING = 1, // START refused: rpm > 0, relays untouched
  CMD_RESULT_COUNT,
} CmdResult;

// why the last failed attempt of a start failed: set from its first failure
// until the start ends (kept in START_FAILED), FAIL_NONE otherwise
typedef enum {
  FAIL_NONE = 0,       // no attempt failed yet
  FAIL_NO_J1939,       // CHECK: no reading within start_check_ms
  FAIL_ENGINE_TURNING, // CHECK: first reading not 0
  FAIL_TURNED_IN_HORN, // HORN: engine turned during the warning
  FAIL_NO_CATCH,       // CRANK: crank_rpm not reached within start_attempt_ms
  FAIL_NOT_RUNNING,    // SETTLE: below running_rpm once settled
  FAIL_J1939_LOST,     // any phase: J1939 lost after it was read
  FAIL_COUNT,
} StartFail;

#define BATTERY_SOC_UNKNOWN 0xFF

typedef struct {
  uint8_t soc;      // charge in %, BATTERY_SOC_UNKNOWN when no recent reading
  uint16_t voltage; // 0.1 V
  int16_t current;  // 0.1 A, signed
} BatteryInfo;

typedef struct {
  uint32_t ack_id;       // request id when response, unsolicited = 0
  uint8_t result;        // CmdResult of the acked command, OK if unsolicited
  uint8_t state;         // MachineState
  uint8_t phase;   // StartPhase, STARTING: current, START_FAILED: where it ended
  uint8_t attempt; // start attempt, 1-based, as phase; 0 otherwise
  uint8_t fail;    // StartFail of the last failed attempt, as phase
  uint16_t rpm;          // RPM_UNKNOWN when no recent reading
  uint16_t error_code;   // ERR_NONE when no linked error or no fail
  uint16_t error_detail; // Depend on linked error if exists
  BatteryInfo battery;
} ReportPayload;

// no recent reading
#define RPM_UNKNOWN 0xFFFF

typedef union {
  ReportPayload report;
} PayloadValue;

typedef struct {
  PayloadKind kind;
  PayloadValue value;
} PacketPayload;

// NOTE: packet authentication out of scope
typedef struct {
  PacketHeader header;
  PacketPayload payload;
  // uint32_t signature;
} Packet;

// returns encoded length, 0 on error (capacity < PACKET_MAX_SIZE or bad kind)
size_t packet_encode(const Packet *packet, uint8_t *buffer, size_t capacity);

// returns 1 if buffer is exactly one valid packet, 0 otherwise
int packet_decode(const uint8_t *buffer, size_t buf_len, Packet *packet);
