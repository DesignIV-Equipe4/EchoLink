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

typedef enum { ROLE_MACHINE, ROLE_BASE } node_role_t;

typedef struct {
  uint8_t default_ttl;
  uint32_t forward_jitter_ms; // max random delay before rebroadcast
  // machine: an ack waits this long, so the base is back in RX after its TX
  uint32_t reply_delay_ms;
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
} node_config_t;

typedef enum {
  CMD_NONE,
  CMD_AWAITING_ACK,
  CMD_ACKED,   // accepted
  CMD_REFUSED, // acked, not carried out: cmd_result says why
  CMD_NO_ACK,
} cmd_status_t;

typedef struct {
  uint32_t id;
  uint8_t state; // machine_state_t, last reported
  uint16_t rpm;
  uint32_t last_seen_ms;
  uint8_t phase;      // start_phase_t, last reported
  uint8_t attempt;    // last reported
  uint8_t fail;       // start_fail_t, last reported
  cmd_status_t cmd;   // status of the last command sent
  uint8_t cmd_result; // cmd_result_t from its ack, OK until acked
  uint32_t cmd_id;
  uint32_t cmd_sent_ms;
  uint16_t last_error;
  uint16_t last_error_detail;
  battery_info_t battery; // last reported
} machine_entry_t;

typedef struct {
  uint32_t source;
  uint32_t id;
} seen_entry_t;

typedef struct {
  int used;
  int own;      // made here (not forwarded)
  uint32_t seq; // node_t.tx_seq when enqueued
  uint32_t send_at;
  size_t len;
  uint8_t buf[PACKET_MAX_SIZE];
} tx_slot_t;

typedef struct {
  node_role_t role;
  node_config_t cfg;
  platform_t pf;
  uint32_t my_id;
  uint32_t next_packet_id;

  seen_entry_t seen[LORA_SEEN_SIZE];
  size_t seen_count;
  size_t seen_next;

  tx_slot_t tx[LORA_TX_SIZE];
  uint32_t tx_dropped;
  uint32_t tx_seq; // enqueue order, breaks send_at ties

  // machine role
  machine_state_t state;
  uint32_t since_ms;   // start of the current state / start phase
  uint8_t attempt;     // 1-based, meaningful as phase
  start_phase_t phase; // also kept in START_FAILED, else PHASE_NONE
  start_fail_t fail;   // last failed attempt of this start, as phase
  int rpm_heard;       // J1939 read this attempt: losing it fails it
  uint32_t last_report_ms;
  uint16_t last_error;
  uint16_t last_error_detail;

  // base role: read by external code
  machine_entry_t machines[LORA_MAX_MACHINES];
  size_t machine_count;
  uint32_t machines_dropped;
} node_t;

// returns 0 if a machine's id collides with BASE_ID
int node_init(node_t *node, node_role_t role, const node_config_t *cfg,
              platform_t pf);
// call from the main loop, never from the radio ISR
void node_on_receive(node_t *node, const uint8_t *buf, size_t len);
void node_tick(node_t *node);
// base only; kind is PAYLOAD_START or PAYLOAD_STOP. returns 0 if not sent
int node_send_command(node_t *node, uint32_t machine_id, payload_kind_t kind);
// code 0 clears error;
// sends a report once when the error changes;
void node_set_error(node_t *node, uint16_t code, uint16_t detail);
const machine_entry_t *node_find_machine(const node_t *node,
                                         uint32_t machine_id);
