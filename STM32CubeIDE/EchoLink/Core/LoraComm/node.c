#include "node.h"

#include <string.h>

#include "utils.h"

static uint32_t now(node_t *n) { return n->pf.now_ms(n->pf.ctx); }
static uint16_t rpm(node_t *n) { return n->pf.engine_rpm(n->pf.ctx); }
static uint32_t elapsed(node_t *n, uint32_t since) { return now(n) - since; }

static int is_engine_turning(node_t *n) {
  uint16_t r = rpm(n);
  return r != RPM_UNKNOWN && r > 0;
}

static uint32_t new_packet_id(node_t *n) {
  // NOTE: 0 is reserved for "unsolicited" (ack_id) in reports
  if (++n->next_packet_id == 0) {
    n->next_packet_id = 1;
  }
  return n->next_packet_id;
}

// returns 1 if already seen, otherwise remembers it and returns 0
static int seen_check_add(node_t *n, uint32_t source, uint32_t id) {
  for (size_t i = 0; i < n->seen_count; i++) {
    if (n->seen[i].source == source && n->seen[i].id == id) {
      return 1;
    }
  }
  n->seen[n->seen_next] = (seen_entry_t){source, id};
  n->seen_next = (n->seen_next + 1) % LORA_SEEN_SIZE;
  if (n->seen_count < LORA_SEEN_SIZE) {
    n->seen_count++;
  }
  return 0;
}

static int tx_enqueue(node_t *n, const packet_t *p, uint32_t send_at,
                      int own) {
  for (size_t i = 0; i < LORA_TX_SIZE; i++) {
    tx_slot_t *s = &n->tx[i];
    if (s->used) {
      continue;
    }
    s->len = packet_encode(p, s->buf, sizeof(s->buf));
    if (s->len == 0) {
      return 0;
    }
    // NOTE: encode leaves PACKET_CRC_SIZE free at the end of a PACKET_MAX_SIZE
    // buf
    write_u32_le(s->buf, &s->len, n->pf.crc32(n->pf.ctx, s->buf, s->len));
    s->used = 1;
    s->own = own;
    s->seq = n->tx_seq++;
    s->send_at = send_at;
    return 1;
  }
  n->tx_dropped++;
  return 0;
}

// 1 if a is due before b, enqueue order on a tie
static int tx_before(const tx_slot_t *a, const tx_slot_t *b) {
  int32_t d = (int32_t)(a->send_at - b->send_at);
  return d < 0 || (d == 0 && (int32_t)(a->seq - b->seq) < 0);
}

// send the ready tx slots, earliest send_at first, until the radio is busy
static void tx_flush(node_t *n) {
  uint32_t t = now(n);
  for (;;) {
    tx_slot_t *next = NULL;
    for (size_t i = 0; i < LORA_TX_SIZE; i++) {
      tx_slot_t *s = &n->tx[i];
      if (!s->used || (int32_t)(t - s->send_at) < 0) {
        continue;
      }
      if (next == NULL || tx_before(s, next)) {
        next = s;
      }
    }
    if (next == NULL || !n->pf.radio_send(n->pf.ctx, next->buf, next->len)) {
      // nothing ready, or busy
      return;
    }
    next->used = 0;
  }
}

// returns the packet id, 0 if the tx queue is full
// our packets leave in the order they were made: one made behind a delayed
// packet waits for it (a report must not overtake the ack before it)
static uint32_t send_packet(node_t *n, uint32_t dest, payload_kind_t kind,
                            payload_value_t value, uint32_t delay_ms) {
  packet_t p = {
      .header = {.source = n->my_id,
                 .dest = dest,
                 .id = new_packet_id(n),
                 .ttl = n->cfg.default_ttl},
      .payload = {.kind = kind, .value = value},
  };
  uint32_t send_at = now(n) + delay_ms;
  for (size_t i = 0; i < LORA_TX_SIZE; i++) {
    const tx_slot_t *s = &n->tx[i];
    if (s->used && s->own && (int32_t)(s->send_at - send_at) > 0) {
      send_at = s->send_at; // same time, after it by seq
    }
  }
  if (!tx_enqueue(n, &p, send_at, 1)) {
    return 0;
  }
  seen_check_add(n, p.header.source, p.header.id);
  return p.header.id;
}

//
// MACHINE
//

static void send_report_result(node_t *n, uint32_t ack_id,
                               cmd_result_t result) {
  // START_FAILED keeps where the start ended
  int starting =
      n->state == MACHINE_STARTING || n->state == MACHINE_START_FAILED;
  payload_value_t v = {
      .report = {.ack_id = ack_id,
                 .result = (uint8_t)result,
                 .state = (uint8_t)n->state,
                 .phase = (uint8_t)(starting ? n->phase : PHASE_NONE),
                 .attempt = starting ? n->attempt : 0,
                 .fail = (uint8_t)(starting ? n->fail : FAIL_NONE),
                 .rpm = rpm(n),
                 .error_code = n->last_error,
                 .error_detail = n->last_error_detail,
                 .battery = n->pf.battery(n->pf.ctx)},
  };
  // an ack answers the base right after its TX: give it time to go back to RX
  send_packet(n, BASE_ID, PAYLOAD_REPORT, v,
              ack_id != 0 ? n->cfg.reply_delay_ms : 0);
  n->last_report_ms = now(n);
}

static void send_report(node_t *n, uint32_t ack_id) {
  send_report_result(n, ack_id, CMD_RESULT_OK);
}

static void set_beacon(node_t *n) {
  // cases for beacon (our relays may hold the engine; not STOPPED with the
  // engine turning by hand):
  // - starting, all phases
  // - running
  // - stopping
  // - failed stop : still running
  int beacon_state =
      n->state == MACHINE_STARTING || n->state == MACHINE_RUNNING ||
      n->state == MACHINE_STOPPING || n->state == MACHINE_STOP_FAILED;
  n->pf.beacon(n->pf.ctx, beacon_state);
}

static void set_state(node_t *n, machine_state_t s, uint32_t ack_id) {
  n->state = s;
  if (s != MACHINE_STARTING && s != MACHINE_START_FAILED) {
    n->phase = PHASE_NONE;
    n->fail = FAIL_NONE;
  }
  set_beacon(n);
  n->since_ms = now(n);
  send_report(n, ack_id);
}

// every phase change is reported
static void enter_phase(node_t *n, start_phase_t phase) {
  n->phase = phase;
  n->since_ms = now(n);
  send_report(n, 0);
}

// key on (powers the ECU, J1939 starts); CHECK then waits for its first
// reading. Caller reports the new attempt
static void begin_attempt(node_t *n) {
  n->rpm_heard = 0;
  n->phase = PHASE_CHECK;
  n->pf.key_on(n->pf.ctx);
}

static void begin_crank(node_t *n) {
  n->pf.key_start(n->pf.ctx);
  enter_phase(n, PHASE_CRANK);
}

// horn and key off (starter released, engine stopped), then pause before the
// next attempt, beacon kept on. After the last one: START_FAILED, beacon off,
// phase kept where it failed. why is reported until the start ends
static void attempt_failed(node_t *n, start_fail_t why) {
  n->fail = why;
  n->pf.horn(n->pf.ctx, 0);
  n->pf.key_off(n->pf.ctx);
  if (n->attempt >= n->cfg.start_attempts) {
    set_state(n, MACHINE_START_FAILED, 0);
    return;
  }
  enter_phase(n, PHASE_PAUSE);
}

static void machine_handle(node_t *n, const packet_t *p) {
  uint32_t ack = p->header.id;

  switch (p->payload.kind) {
  case PAYLOAD_START:
    if (n->state == MACHINE_STARTING || n->state == MACHINE_RUNNING) {
      // already starting / running
      send_report(n, ack);
    } else if (is_engine_turning(n)) {
      // our key is off and it turns: by hand, spinning down, ECU after-run...
      // never crank a turning engine, state unchanged
      send_report_result(n, ack, CMD_RESULT_ENGINE_TURNING);
    } else {
      // ack at once, key on, then wait for J1939 to read rpm 0
      n->attempt = 1;
      n->fail = FAIL_NONE;
      begin_attempt(n);
      set_state(n, MACHINE_STARTING, ack);
    }
    break;
  case PAYLOAD_STOP:
    n->pf.key_off(n->pf.ctx);
    n->pf.horn(n->pf.ctx, 0); // ensure we kill the horn!
    if (n->state == MACHINE_STOPPED || n->state == MACHINE_STOPPING) {
      send_report(n, ack);
    } else {
      set_state(n, MACHINE_STOPPING, ack);
    }
    break;
  default:
    break;
  }
}

static void machine_starting_tick(node_t *n, uint16_t r) {
  uint32_t t = elapsed(n, n->since_ms);

  if (n->phase == PHASE_PAUSE) {
    // key off: unknown expected, J1939 heard again in the next CHECK
    if (t < n->cfg.start_attempt_pause_ms) {
      return;
    }
    // still turning: CHECK fails the attempt on its first reading
    n->attempt++;
    begin_attempt(n);
    enter_phase(n, PHASE_CHECK);
    return;
  }

  // unknown is only expected while the ECU boots in CHECK: once heard, J1939
  // lost fails the attempt (horn, starter, key off). From here on, past CHECK,
  // r is always known
  if (r != RPM_UNKNOWN) {
    n->rpm_heard = 1;
  } else if (n->rpm_heard) {
    attempt_failed(n, FAIL_J1939_LOST);
    return;
  }

  switch (n->phase) {
  case PHASE_CHECK:
    if (r == RPM_UNKNOWN) {
      if (t >= n->cfg.start_check_ms) {
        attempt_failed(n, FAIL_NO_J1939); // never crank blind
      }
    } else if (r != 0) {
      // first reading not 0: never crank a turning engine
      attempt_failed(n, FAIL_ENGINE_TURNING);
    } else if (n->cfg.horn_ms == 0) {
      begin_crank(n);
    } else {
      n->pf.horn(n->pf.ctx, 1);
      enter_phase(n, PHASE_HORN);
    }
    break;
  case PHASE_HORN:
    if (r != 0) {
      attempt_failed(n, FAIL_TURNED_IN_HORN);
    } else if (t >= n->cfg.horn_ms) {
      n->pf.horn(n->pf.ctx, 0);
      begin_crank(n);
    }
    break;
  case PHASE_CRANK:
    if (r >= n->cfg.crank_rpm) {
      enter_phase(n, PHASE_CRANK_HOLD);
    } else if (t >= n->cfg.start_attempt_ms) {
      // never caught: skip SETTLE, so an engine that never reached crank_rpm
      // can't be deemed running
      attempt_failed(n, FAIL_NO_CATCH);
    }
    break;
  case PHASE_CRANK_HOLD:
    if (t >= n->cfg.crank_hold_ms) {
      n->pf.key_on(n->pf.ctx);
      enter_phase(n, PHASE_SETTLE);
    }
    break;
  case PHASE_SETTLE:
    if (t < n->cfg.start_settle_ms) {
      break;
    }
    if (r >= n->cfg.running_rpm) {
      set_state(n, MACHINE_RUNNING, 0); // key on and beacon stay on
    } else {
      attempt_failed(n, FAIL_NOT_RUNNING);
    }
    break;
  default:
    break;
  }
}

static void machine_tick(node_t *n) {
  uint16_t r = rpm(n);

  // unknown kept in running and starting, 0 rpm otherwise
  if (r == RPM_UNKNOWN && n->state != MACHINE_RUNNING &&
      n->state != MACHINE_STARTING) {
    r = 0;
  }

  switch (n->state) {
  case MACHINE_STARTING:
    machine_starting_tick(n, r);
    break;
  case MACHINE_RUNNING:
    // stalled, or J1939 lost: can't watch the engine, so stop it
    if (r == 0 || r == RPM_UNKNOWN) {
      n->pf.key_off(n->pf.ctx);
      set_state(n, MACHINE_STOPPED, 0);
    }
    break;
  case MACHINE_STOPPING:
    if (r == 0) {
      set_state(n, MACHINE_STOPPED, 0);
    } else if (elapsed(n, n->since_ms) >= n->cfg.stop_timeout_ms) {
      set_state(n, MACHINE_STOP_FAILED, 0);
    }
    break;
  case MACHINE_STOP_FAILED:
    if (r == 0) {
      set_state(n, MACHINE_STOPPED, 0);
    }
    break;
  // STOPPED, START_FAILED: our relays are off, the state stays whatever the
  // engine does (by hand); reports carry its rpm
  default:
    break;
  }

  if (elapsed(n, n->last_report_ms) >= n->cfg.telemetry_period_ms) {
    send_report(n, 0);
  }
}

//
// BASE
//

static machine_entry_t *find_or_add(node_t *n, uint32_t id) {
  for (size_t i = 0; i < n->machine_count; i++) {
    if (n->machines[i].id == id) {
      return &n->machines[i];
    }
  }
  if (n->machine_count == LORA_MAX_MACHINES) {
    n->machines_dropped++;
    return NULL;
  }
  machine_entry_t *e = &n->machines[n->machine_count++];
  *e = (machine_entry_t){.id = id, .battery.soc = BATTERY_SOC_UNKNOWN};
  return e;
}

static void base_handle(node_t *n, const packet_t *p) {
  if (p->header.dest != BASE_ID || p->payload.kind != PAYLOAD_REPORT ||
      p->header.source == BASE_ID) {
    return;
  }
  machine_entry_t *e = find_or_add(n, p->header.source);
  if (!e) {
    return;
  }
  const report_payload_t *r = &p->payload.value.report;
  e->state = r->state;
  e->phase = r->phase;
  e->attempt = r->attempt;
  e->fail = r->fail;
  e->rpm = r->rpm;
  e->battery = r->battery;
  e->last_seen_ms = now(n);
  // only on change: error stays until cleared
  if (r->error_code != e->last_error ||
      r->error_detail != e->last_error_detail) {
    e->last_error = r->error_code;
    e->last_error_detail = r->error_detail;
    if (n->pf.on_error) {
      n->pf.on_error(n->pf.ctx, e->id, r->ack_id, r->error_code,
                     r->error_detail);
    }
  }
  if (r->ack_id != 0 && e->cmd != CMD_NONE && r->ack_id == e->cmd_id) {
    e->cmd_result = r->result;
    e->cmd = r->result == CMD_RESULT_OK ? CMD_ACKED : CMD_REFUSED;
  }
}

static void base_tick(node_t *n) {
  for (size_t i = 0; i < n->machine_count; i++) {
    machine_entry_t *e = &n->machines[i];
    if (e->cmd == CMD_AWAITING_ACK &&
        elapsed(n, e->cmd_sent_ms) >= n->cfg.ack_timeout_ms) {
      e->cmd = CMD_NO_ACK;
    }
  }
}

//
// PUBLIC
//

int node_init(node_t *n, node_role_t role, const node_config_t *cfg,
              platform_t pf) {
  memset(n, 0, sizeof(*n));
  n->role = role;
  n->cfg = *cfg;
  n->pf = pf;
  // random start: packets not dropped by relays
  n->next_packet_id = pf.rand_u32(pf.ctx);

  if (role == ROLE_BASE) {
    n->my_id = BASE_ID;
    return 1;
  }

  n->my_id = pf.my_id(pf.ctx);
  if (n->my_id == BASE_ID) {
    return 0;
  }
  // not started by us since boot: an engine turning now is not ours
  n->state = MACHINE_STOPPED;
  n->since_ms = now(n);
  n->pf.horn(n->pf.ctx, 0);
  set_beacon(n);
  // announce machine at boot
  send_report(n, 0);
  return 1;
}

void node_on_receive(node_t *n, const uint8_t *buf, size_t len) {
  packet_t p;
  uint32_t crc;
  size_t off = len - PACKET_CRC_SIZE;
  int should_drop = len < PACKET_CRC_SIZE ||
                    !read_u32_le(buf, len, &off, &crc) ||
                    crc != n->pf.crc32(n->pf.ctx, buf, len - PACKET_CRC_SIZE) ||
                    !packet_decode(buf, len - PACKET_CRC_SIZE, &p);
  if (should_drop) {
    return;
  }
  if (seen_check_add(n, p.header.source, p.header.id)) {
    return;
  }
  if (n->role == ROLE_BASE) {
    base_handle(n, &p);
    return;
  }
  if (p.header.dest == n->my_id) {
    machine_handle(n, &p);
    return;
  }
  if (p.header.ttl > 1) {
    p.header.ttl--;
    // extra delay to avoid collisions
    uint32_t jitter =
        n->cfg.forward_jitter_ms
            ? n->pf.rand_u32(n->pf.ctx) % (n->cfg.forward_jitter_ms + 1)
            : 0;
    tx_enqueue(n, &p, now(n) + jitter, 0);
  }
}

void node_tick(node_t *n) {
  if (n->role == ROLE_BASE) {
    base_tick(n);
  } else {
    machine_tick(n);
  }
  tx_flush(n);
}

int node_send_command(node_t *n, uint32_t machine_id, payload_kind_t kind) {
  if (n->role != ROLE_BASE || machine_id == BASE_ID ||
      (kind != PAYLOAD_START && kind != PAYLOAD_STOP)) {
    return 0;
  }
  machine_entry_t *e = find_or_add(n, machine_id);
  if (!e) {
    return 0;
  }
  uint32_t id = send_packet(n, machine_id, kind, (payload_value_t){0}, 0);
  if (id == 0) {
    return 0;
  }
  e->cmd = CMD_AWAITING_ACK;
  e->cmd_result = CMD_RESULT_OK;
  e->cmd_id = id;
  e->cmd_sent_ms = now(n);
  return 1;
}

void node_set_error(node_t *n, uint16_t code, uint16_t detail) {
  // only machine sends via a report over lora
  if (n->role != ROLE_MACHINE) {
    return;
  }
  // do not repeat
  if (code == n->last_error && detail == n->last_error_detail) {
    return;
  }
  n->last_error = code;
  n->last_error_detail = detail;
  send_report(n, 0);
}

const machine_entry_t *node_find_machine(const node_t *n, uint32_t machine_id) {
  for (size_t i = 0; i < n->machine_count; i++) {
    if (n->machines[i].id == machine_id) {
      return &n->machines[i];
    }
  }
  return NULL;
}
