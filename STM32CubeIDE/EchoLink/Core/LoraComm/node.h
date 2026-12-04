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
  uint32_t start_check_ms;   // max wait for rpm 0 before cranking, then fail
  uint32_t start_attempt_ms; // key held at start; rpm is ignored meanwhile
  uint32_t start_settle_ms;  // key back to on, then wait before checking rpm
  uint8_t start_attempts;    // per round, first try included
  uint32_t start_attempt_pause_ms;
  uint32_t start_round_pause_ms;
  uint8_t start_rounds;
  uint32_t stop_timeout_ms;
} NodeConfig;

typedef enum {
  PHASE_CHECK, // key on, waiting for rpm 0
  PHASE_HORN,
  PHASE_CRANK,
  PHASE_SETTLE,
  PHASE_PAUSE
} StartPhase;

typedef enum { CMD_NONE, CMD_AWAITING_ACK, CMD_ACKED, CMD_NO_ACK } CmdStatus;

typedef struct {
  uint32_t id;
  uint8_t state; // MachineState, last reported
  uint16_t rpm;
  uint32_t last_seen_ms;
  CmdStatus cmd; // status of the last command sent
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
  uint32_t since_ms; // start of the current state / start phase
  uint8_t attempt;
  uint8_t round;
  StartPhase phase; // only meaningful while MACHINE_STARTING
  int blocked;      // rpm was not 0 when about to crank, reset by cranking
  uint32_t blocked_since_ms;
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
