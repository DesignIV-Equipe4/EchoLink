#include "node.h"

#include <string.h>

#include "utils.h"

static uint32_t now(Node *n) { return n->pf.now_ms(n->pf.ctx); }
static uint16_t rpm(Node *n) { return n->pf.engine_rpm(n->pf.ctx); }
static uint32_t elapsed(Node *n, uint32_t since) { return now(n) - since; }

static int is_engine_running(Node *n) {
  uint16_t r = rpm(n);
  return r != RPM_UNKNOWN && r >= n->cfg.running_rpm;
}
static int is_engine_turning(Node *n) {
  uint16_t r = rpm(n);
  return r != RPM_UNKNOWN && r > 0;
}

static uint32_t new_packet_id(Node *n) {
  // NOTE: 0 is reserved for "unsolicited" (ack_id) in reports
  if (++n->next_packet_id == 0) {
    n->next_packet_id = 1;
  }
  return n->next_packet_id;
}

// returns 1 if already seen, otherwise remembers it and returns 0
static int seen_check_add(Node *n, uint32_t source, uint32_t id) {
  for (size_t i = 0; i < n->seen_count; i++) {
    if (n->seen[i].source == source && n->seen[i].id == id) {
      return 1;
    }
  }
  n->seen[n->seen_next] = (SeenEntry){source, id};
  n->seen_next = (n->seen_next + 1) % LORA_SEEN_SIZE;
  if (n->seen_count < LORA_SEEN_SIZE) {
    n->seen_count++;
  }
  return 0;
}

static int tx_enqueue(Node *n, const Packet *p, uint32_t delay_ms) {
  for (size_t i = 0; i < LORA_TX_SIZE; i++) {
    TxSlot *s = &n->tx[i];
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
    s->send_at = now(n) + delay_ms;
    return 1;
  }
  n->tx_dropped++;
  return 0;
}

// send all used and ready tx slots
static void tx_flush(Node *n) {
  uint32_t t = now(n);
  for (size_t i = 0; i < LORA_TX_SIZE; i++) {
    TxSlot *s = &n->tx[i];
    if (!s->used || (int32_t)(t - s->send_at) < 0) {
      continue;
    }
    if (!n->pf.radio_send(n->pf.ctx, s->buf, s->len)) {
      // busy
      return;
    }
    s->used = 0;
  }
}

// returns the packet id, 0 if the tx queue is full
static uint32_t send_packet(Node *n, uint32_t dest, PayloadKind kind,
                            PayloadValue value) {
  Packet p = {
      .header = {.source = n->my_id,
                 .dest = dest,
                 .id = new_packet_id(n),
                 .ttl = n->cfg.default_ttl},
      .payload = {.kind = kind, .value = value},
  };
  if (!tx_enqueue(n, &p, 0)) {
    return 0;
  }
  seen_check_add(n, p.header.source, p.header.id);
  return p.header.id;
}

//
// MACHINE
//

static void send_report(Node *n, uint32_t ack_id) {
  // START_FAILED keeps where the start ended
  int starting =
      n->state == MACHINE_STARTING || n->state == MACHINE_START_FAILED;
  PayloadValue v = {
      .report = {.ack_id = ack_id,
                 .state = (uint8_t)n->state,
                 .phase = (uint8_t)(starting ? n->phase : PHASE_NONE),
                 .attempt = starting ? n->attempt : 0,
                 .rpm = rpm(n),
                 .error_code = n->last_error,
                 .error_detail = n->last_error_detail,
                 .battery = n->pf.battery(n->pf.ctx)},
  };
  send_packet(n, BASE_ID, PAYLOAD_REPORT, v);
  n->last_report_ms = now(n);
}

static void set_beacon(Node *n) {
  // cases for beacon:
  // - starting
  // - running
  // - stopping
  // - failed stop : still running
  int beacon_state =
      n->state == MACHINE_STARTING || n->state == MACHINE_RUNNING ||
      n->state == MACHINE_STOPPING || n->state == MACHINE_STOP_FAILED;
  n->pf.beacon(n->pf.ctx, beacon_state);
}

static void set_state(Node *n, MachineState s, uint32_t ack_id) {
  n->state = s;
  if (s != MACHINE_STARTING && s != MACHINE_START_FAILED) {
    n->phase = PHASE_NONE;
  }
  set_beacon(n);
  n->since_ms = now(n);
  send_report(n, ack_id);
}

// every phase change is reported
static void enter_phase(Node *n, StartPhase phase) {
  n->phase = phase;
  n->since_ms = now(n);
  send_report(n, 0);
}

// stop everything: horn, key (engine), beacon goes off with the state
static void start_failed(Node *n) {
  n->pf.horn(n->pf.ctx, 0);
  n->pf.key_off(n->pf.ctx);
  set_state(n, MACHINE_START_FAILED, 0);
}

// key on (powers the ECU, J1939 starts), then wait for a known rpm 0
static void begin_check(Node *n) {
  n->pf.key_on(n->pf.ctx);
  n->check_since_ms = now(n);
  enter_phase(n, PHASE_CHECK);
}

static void begin_crank(Node *n) {
  n->pf.key_start(n->pf.ctx);
  enter_phase(n, PHASE_CRANK);
}

static void attempt_failed(Node *n) {
  if (n->attempt >= n->cfg.start_attempts) {
    start_failed(n);
    return;
  }
  // key and beacon stay on; reported with the attempt that failed
  enter_phase(n, PHASE_PAUSE);
}

static void machine_handle(Node *n, const Packet *p) {
  uint32_t ack = p->header.id;

  switch (p->payload.kind) {
  case PAYLOAD_START:
    if (n->state == MACHINE_STARTING || n->state == MACHINE_RUNNING) {
      // already starting / running
      send_report(n, ack);
    } else if (is_engine_turning(n)) {
      // refuse: never crank a turning engine, even a stopping one
      send_report(n, ack);
    } else {
      // ack at once, key on, then wait for J1939 to read rpm 0
      n->attempt = 1;
      n->rpm_heard = 0;
      n->phase = PHASE_CHECK;
      n->check_since_ms = now(n);
      n->pf.key_on(n->pf.ctx);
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

static void machine_starting_tick(Node *n, uint16_t r) {
  uint32_t t = elapsed(n, n->since_ms);

  // unknown is only expected while the ECU boots: once heard, J1939 lost
  // stops everything (horn, starter, key)
  if (r != RPM_UNKNOWN) {
    n->rpm_heard = 1;
  } else if (n->rpm_heard) {
    start_failed(n);
    return;
  }

  // started by hand before we crank: don't crank a running engine
  if ((n->phase == PHASE_CHECK || n->phase == PHASE_HORN ||
       n->phase == PHASE_PAUSE) &&
      is_engine_running(n)) {
    n->pf.horn(n->pf.ctx, 0);
    set_state(n, MACHINE_RUNNING, 0);
    return;
  }

  switch (n->phase) {
  case PHASE_PAUSE:
    if (t < n->cfg.start_attempt_pause_ms) {
      break;
    }
    n->attempt++;
    begin_check(n);
    // fallthrough
  case PHASE_CHECK:
    if (r == 0 && n->cfg.horn_ms == 0) {
      begin_crank(n);
    } else if (r == 0) {
      n->pf.horn(n->pf.ctx, 1);
      enter_phase(n, PHASE_HORN);
    } else if (elapsed(n, n->check_since_ms) >= n->cfg.start_check_ms) {
      // no J1939 with the key on, or still turning: never crank blind
      start_failed(n);
    }
    break;
  case PHASE_HORN:
    if (t < n->cfg.horn_ms) {
      break;
    }
    n->pf.horn(n->pf.ctx, 0);
    if (r != 0) {
      // turned by hand: check again; the check timer is kept and tested here,
      // so the engine turning after every horn can't loop forever
      if (elapsed(n, n->check_since_ms) >= n->cfg.start_check_ms) {
        start_failed(n);
      } else {
        enter_phase(n, PHASE_CHECK);
      }
      break;
    }
    begin_crank(n);
    break;
  case PHASE_CRANK:
    if (r != RPM_UNKNOWN && r >= n->cfg.crank_rpm) {
      enter_phase(n, PHASE_CRANK_HOLD);
    } else if (t >= n->cfg.start_attempt_ms) {
      n->pf.key_on(n->pf.ctx);
      enter_phase(n, PHASE_SETTLE);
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
    if (r == RPM_UNKNOWN) {
      start_failed(n); // already caught above, kept so unknown never runs
    } else if (r >= n->cfg.running_rpm) {
      set_state(n, MACHINE_RUNNING, 0);
    } else {
      attempt_failed(n);
    }
    break;
  default:
    break;
  }
}

static void machine_tick(Node *n) {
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
  case MACHINE_STOPPED:
  case MACHINE_START_FAILED:
    if (r >= n->cfg.running_rpm) {
      // started externally or misread at boot
      set_state(n, MACHINE_RUNNING, 0);
    }
    break;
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

static MachineEntry *find_or_add(Node *n, uint32_t id) {
  for (size_t i = 0; i < n->machine_count; i++) {
    if (n->machines[i].id == id) {
      return &n->machines[i];
    }
  }
  if (n->machine_count == LORA_MAX_MACHINES) {
    n->machines_dropped++;
    return NULL;
  }
  MachineEntry *e = &n->machines[n->machine_count++];
  *e = (MachineEntry){.id = id, .battery.soc = BATTERY_SOC_UNKNOWN};
  return e;
}

static void base_handle(Node *n, const Packet *p) {
  if (p->header.dest != BASE_ID || p->payload.kind != PAYLOAD_REPORT ||
      p->header.source == BASE_ID) {
    return;
  }
  MachineEntry *e = find_or_add(n, p->header.source);
  if (!e) {
    return;
  }
  const ReportPayload *r = &p->payload.value.report;
  e->state = r->state;
  e->phase = r->phase;
  e->attempt = r->attempt;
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
    e->cmd = CMD_ACKED;
  }
}

static void base_tick(Node *n) {
  for (size_t i = 0; i < n->machine_count; i++) {
    MachineEntry *e = &n->machines[i];
    if (e->cmd == CMD_AWAITING_ACK &&
        elapsed(n, e->cmd_sent_ms) >= n->cfg.ack_timeout_ms) {
      e->cmd = CMD_NO_ACK;
    }
  }
}

//
// PUBLIC
//

int node_init(Node *n, NodeRole role, const NodeConfig *cfg, Platform pf) {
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
  n->state = is_engine_running(n) ? MACHINE_RUNNING : MACHINE_STOPPED;
  n->since_ms = now(n);
  n->pf.horn(n->pf.ctx, 0);
  set_beacon(n);
  // announce machine at boot
  send_report(n, 0);
  return 1;
}

void node_on_receive(Node *n, const uint8_t *buf, size_t len) {
  Packet p;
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
    tx_enqueue(n, &p, jitter);
  }
}

void node_tick(Node *n) {
  if (n->role == ROLE_BASE) {
    base_tick(n);
  } else {
    machine_tick(n);
  }
  tx_flush(n);
}

int node_send_command(Node *n, uint32_t machine_id, PayloadKind kind) {
  if (n->role != ROLE_BASE || machine_id == BASE_ID ||
      (kind != PAYLOAD_START && kind != PAYLOAD_STOP)) {
    return 0;
  }
  MachineEntry *e = find_or_add(n, machine_id);
  if (!e) {
    return 0;
  }
  uint32_t id = send_packet(n, machine_id, kind, (PayloadValue){0});
  if (id == 0) {
    return 0;
  }
  e->cmd = CMD_AWAITING_ACK;
  e->cmd_id = id;
  e->cmd_sent_ms = now(n);
  return 1;
}

void node_set_error(Node *n, uint16_t code, uint16_t detail) {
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

const MachineEntry *node_find_machine(const Node *n, uint32_t machine_id) {
  for (size_t i = 0; i < n->machine_count; i++) {
    if (n->machines[i].id == machine_id) {
      return &n->machines[i];
    }
  }
  return NULL;
}
