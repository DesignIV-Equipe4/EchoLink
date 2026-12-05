#pragma once

#include <stddef.h>
#include <stdint.h>

#include "platform.h"
#include "protocol.h"

// build-time sizes, override with -D
#ifndef LORA_MAX_MACHINES
#define LORA_MAX_MACHINES 16
#endif
#ifndef LORA_SEEN_SIZE
#define LORA_SEEN_SIZE 32
#endif
#ifndef LORA_TX_SIZE
#define LORA_TX_SIZE 4
#endif

#define BASE_ID 0

typedef enum { ROLE_MACHINE, ROLE_BASE } NodeRole;

typedef struct {
  uint8_t default_ttl;
  uint32_t forward_jitter_ms; // max random delay before rebroadcast
  uint32_t telemetry_period_ms;
  uint32_t ack_timeout_ms;   // base: command not answered -> CMD_NO_ACK
  uint16_t running_rpm;      // rpm >= this with key on means running
  uint32_t horn_ms;          // one blast before cranking; 0 = no horn
  uint32_t start_check_ms;   // key on: max wait for J1939 (first reading)
  uint32_t start_attempt_ms; // max time on the starter
  uint16_t crank_rpm;        // rpm >= this on the starter: engine caught
  uint32_t crank_hold_ms;    // starter kept this long once crank_rpm reached
  uint32_t start_settle_ms;  // key back to on, then wait before checking rpm
  uint8_t start_attempts;    // first try included
  uint32_t start_attempt_pause_ms; // key off between attempts, > J1939 stale
  uint32_t stop_timeout_ms;
} NodeConfig;

typedef enum {
  CMD_NONE,
  CMD_AWAITING_ACK,
  CMD_ACKED,   // accepted
  CMD_REFUSED, // acked, not carried out: cmd_result says why
  CMD_NO_ACK,
} CmdStatus;

typedef struct {
  uint32_t id;
  uint8_t state; // MachineState, last reported
  uint16_t rpm;
  uint32_t last_seen_ms;
  uint8_t phase;   // StartPhase, last reported
  uint8_t attempt; // last reported
  uint8_t fail;    // StartFail, last reported
  CmdStatus cmd;   // status of the last command sent
  uint8_t cmd_result; // CmdResult from its ack, OK until acked
  uint32_t cmd_id;
  uint32_t cmd_sent_ms;
  uint16_t last_error;
  uint16_t last_error_detail;
  BatteryInfo battery; // last reported
} MachineEntry;

typedef struct {
  uint32_t source;
  uint32_t id;
} SeenEntry;

typedef struct {
  int used;
  uint32_t send_at;
  size_t len;
  uint8_t buf[PACKET_MAX_SIZE];
} TxSlot;

typedef struct {
  NodeRole role;
  NodeConfig cfg;
  Platform pf;
  uint32_t my_id;
  uint32_t next_packet_id;

  SeenEntry seen[LORA_SEEN_SIZE];
  size_t seen_count;
  size_t seen_next;

  TxSlot tx[LORA_TX_SIZE];
  uint32_t tx_dropped;

  // machine role
  MachineState state;
  uint32_t since_ms;       // start of the current state / start phase
  uint8_t attempt;         // 1-based, meaningful as phase
  StartPhase phase;        // also kept in START_FAILED, else PHASE_NONE
  StartFail fail;          // last failed attempt of this start, as phase
  int rpm_heard;           // J1939 read this attempt: losing it fails it
  uint32_t last_report_ms;
  uint16_t last_error;
  uint16_t last_error_detail;

  // base role: read by external code
  MachineEntry machines[LORA_MAX_MACHINES];
  size_t machine_count;
  uint32_t machines_dropped;
} Node;

// returns 0 if a machine's id collides with BASE_ID
int node_init(Node *node, NodeRole role, const NodeConfig *cfg, Platform pf);
// call from the main loop, never from the radio ISR
void node_on_receive(Node *node, const uint8_t *buf, size_t len);
void node_tick(Node *node);
// base only; kind is PAYLOAD_START or PAYLOAD_STOP. returns 0 if not sent
int node_send_command(Node *node, uint32_t machine_id, PayloadKind kind);
// code 0 clears error;
// sends a report once when the error changes;
void node_set_error(Node *node, uint16_t code, uint16_t detail);
const MachineEntry *node_find_machine(const Node *node, uint32_t machine_id);
