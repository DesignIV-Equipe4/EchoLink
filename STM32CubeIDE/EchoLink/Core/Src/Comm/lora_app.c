/*
 * LoraComm -- EchoLink + LoraComm glue
 */

#include "Comm/lora_app.h"

#include <stddef.h>
#include <stdio.h>
#include <string.h>

#include "../LoraComm/platform_fw.h"
#include "../LoraComm/utils.h"
#include "Comm/can_app.h"
#include "Drivers/radio.h"
#include "FreeRTOS.h"
#include "Systems/base_rtc.h"
#include "Systems/bms_monitor.h"
#include "Systems/error_log.h"
#include "Systems/hw_crc.h"
#include "Systems/iwdg.h"
#include "Systems/machine_table.h"
#include "cmsis_os2.h"
#include "main.h"
#include "queue.h"
#include "task.h"

extern RNG_HandleTypeDef hrng;

#define LOOP_PERIOD_MS 10U
#define LORA_REPORT_PERIOD_MS 30000U
// listen before talk (fw_radio_send): random backoff when the channel is busy,
// then a scan again; after LBT_MAX_BUSY busy scans in a row, send anyway
#define LBT_BACKOFF_MIN_MS 20U
#define LBT_BACKOFF_MAX_MS 150U // > airtime of a report (~85 ms at SF7)
#define LBT_MAX_BUSY 8U
// base: machine silent this long = lost (3 missed reports + margin)
#define MACHINE_LOST_MS (3U * LORA_REPORT_PERIOD_MS + 5000U)

#define STARTER_PORT PWR_IO4_GPIO_Port
#define STARTER_PIN PWR_IO4_Pin
#define IGNITION_PORT PWR_IO3_GPIO_Port
#define IGNITION_PIN PWR_IO3_Pin
#define HORN_PORT PWR_IO2_GPIO_Port
#define HORN_PIN PWR_IO2_Pin
#define BEACON_PORT PWR_IO1_GPIO_Port
#define BEACON_PIN PWR_IO1_Pin

// machine: no EEC1 for this long = RPM_UNKNOWN (ECU off, sends every 10..50 ms)
#define ENGINE_RPM_STALE_MS 1000U
// key off between attempts: the next CHECK must not read an rpm from before
#define START_ATTEMPT_PAUSE_MS 10000U
_Static_assert(START_ATTEMPT_PAUSE_MS > ENGINE_RPM_STALE_MS,
               "start pause must outlast the J1939 staleness delay");

// starting values, most need measuring on hardware
static const node_config_t node_cfg = {
    .default_ttl = 8,
    .forward_jitter_ms = 500,
    // base back in RX after its TX: up to 10 ms loop + SPI, ~6 ms preamble lock
    .reply_delay_ms = 50,
    .telemetry_period_ms = LORA_REPORT_PERIOD_MS,
    .ack_timeout_ms = 5000,
    .running_rpm = 450,
    .horn_ms = 5000,         // one blast before each crank
    .start_check_ms = 10000, // key on -> first J1939 reading (ECU boot), needs measuring
    .start_attempt_ms = 30000, // max on the starter
    .crank_rpm = 900,          // engine caught: release the starter
    .crank_hold_ms = 1000,     // starter kept after crank_rpm
    .start_settle_ms = 2000,
    .start_attempts = 3, // then START_FAILED, all off
    .start_attempt_pause_ms = START_ATTEMPT_PAUSE_MS, // key off, beacon on
    .stop_timeout_ms = 15000,
};

static node_t node; // large = off the stack
static bool is_base; // role strap, given to LoraApp_Init

//
// task + queue
//

// not payload_kind_t: for errors in lora_cmd_t
#define CMD_SET_ERROR 0xFFU
#define CMD_CLEAR_ERROR 0xFEU

typedef struct {
  uint8_t kind; // PAYLOAD_START, PAYLOAD_STOP, CMD_SET_ERROR, CMD_CLEAR_ERROR
  union {
    uint32_t machine_id; // PAYLOAD_START / PAYLOAD_STOP
    struct {
      uint16_t code; // err_code_t
      uint16_t detail;
    } error;         // CMD_SET_ERROR
    uint16_t module; // CMD_CLEAR_ERROR: err_module_t
  } arg;
} lora_cmd_t;

#define CMD_QUEUE_LEN 4U
static StaticQueue_t cmd_queue_cb;
static uint8_t cmd_queue_mem[CMD_QUEUE_LEN * sizeof(lora_cmd_t)];
static osMessageQueueId_t cmd_queue;

static StaticTask_t lora_task_cb;
static uint64_t lora_task_stack[256]; // 2 KB, uint64_t for 8-byte alignment

// 1 if the frame's CRC is good and it decodes
static int decode_frame(const uint8_t *buf, size_t len, packet_t *p) {
  size_t body = len - PACKET_CRC_SIZE;
  size_t off = body;
  uint32_t crc;
  return len >= PACKET_CRC_SIZE && read_u32_le(buf, len, &off, &crc) &&
         crc == fw_crc32(buf, body) && packet_decode(buf, body, p);
}

// DEBUG only: frame as seen on the radio
static void log_frame(const uint8_t *buf, size_t len) {
  packet_t p;
  if (!decode_frame(buf, len, &p)) {
    printf(" len=%u invalid\r\n", (unsigned int)len);
    return;
  }
  printf(" len=%u src=%lu dst=%lu id=%lu ttl=%u kind=%u", (unsigned int)len,
         (unsigned long)p.header.source, (unsigned long)p.header.dest,
         (unsigned long)p.header.id, (unsigned int)p.header.ttl,
         (unsigned int)p.payload.kind);
  if (p.payload.kind == PAYLOAD_REPORT) {
    const report_payload_t *r = &p.payload.value.report;
    printf(" ack=%lu res=%u state=%u phase=%u try=%u fail=%u rpm=%u"
           " err=0x%04X det=0x%04X",
           (unsigned long)r->ack_id, (unsigned int)r->result,
           (unsigned int)r->state,
           (unsigned int)r->phase, (unsigned int)r->attempt,
           (unsigned int)r->fail,
           (unsigned int)r->rpm, (unsigned int)r->error_code,
           (unsigned int)r->error_detail);
    // 0.1 V and 0.1 A, soc 255 = unknown
    printf(" soc=%u dV=%u dA=%d", (unsigned int)r->battery.soc,
           (unsigned int)r->battery.voltage, (int)r->battery.current);
  }
  printf("\r\n");
}

// DEBUG only: raw bytes, LoRa-comm CRC included, to compare a bad frame with
// the one sent
static void log_hex(const char *tag, const uint8_t *buf, size_t len) {
  printf("%s hex=", tag);
  for (size_t i = 0; i < len; i++) {
    printf("%02X", (unsigned int)buf[i]);
  }
  printf("\r\n");
}

//
// base: CAN telemetry for EchoNexus
//

#define CAN_TELEMETRY_PERIOD_MS 1000U

// last link quality per local id (1..16 -> index 0..15), written by loraTask
static int8_t link_rssi[CAN_TABLE_SIZE];
static int8_t link_snr[CAN_TABLE_SIZE];

_Static_assert(BASE_ID == 0, "MachineTable_GetCanId maps node id 0 to the base");

static uint8_t clamp_u8(uint32_t v) { return v > 0xFFU ? 0xFFU : (uint8_t)v; }

// LORA_RAW: packet content for EchoNexus, CRC stripped (checked by
// decode_frame), queued before its TPDO2 (loraTask)
static void send_lora_raw(const uint8_t *frame, size_t len) {
  static uint8_t tag = 0U;
  size_t body = len - PACKET_CRC_SIZE;
  uint8_t count = (uint8_t)((body + CAN_LORA_RAW_SEG_DATA - 1U) /
                            CAN_LORA_RAW_SEG_DATA);

  tag++;
  for (uint8_t i = 0U; i < count; i++) {
    size_t off = (size_t)i * CAN_LORA_RAW_SEG_DATA;
    size_t n = body - off;
    if (n > CAN_LORA_RAW_SEG_DATA) {
      n = CAN_LORA_RAW_SEG_DATA;
    }
    can_lora_raw_seg_t seg = {.tag = tag,
                              .seg = CAN_PACK_LORA_RAW_SEG(i, count)};
    memcpy(seg.data, &frame[off], n);
    // TX queue full: EchoNexus drops the incomplete packet, TPDO2 still goes
    (void)CanApp_SendPdo(CANOPEN_LORA_RAW_BASE, &seg,
                         (uint8_t)(offsetof(can_lora_raw_seg_t, data) + n));
  }
}

// TPDO2: one per LoRa frame from / to a paired machine (loraTask)
// frame / len: the radio frame p was decoded from
static void send_lora_debug(const packet_t *p, const uint8_t *frame, size_t len,
                            int tx, int8_t rssi, int8_t snr) {
  send_lora_raw(frame, len);
  can_tpdo2_lora_debug_t f = {
      .src_id = MachineTable_GetCanId(p->header.source),
      .dst_id = MachineTable_GetCanId(p->header.dest),
      .pkt_kind_dir = (uint8_t)(((uint8_t)p->payload.kind & 0x7FU) |
                                (tx ? CAN_LORA_DIR_TX_BIT : 0U)),
      .sf_ttl = CAN_PACK_SF_TTL(radio_cfg_dev.sf, p->header.ttl),
      .rssi_dbm = rssi,
      .snr_db = snr,
      .tx_pwr_dbm = radio_dev.tx_power_dbm,
      .tx_dropped = clamp_u8(node.tx_dropped),
  };
  (void)CanApp_SendTpdo2(&f);
}

// TIME: base RTC + uptime
static void send_time_frame(void) {
  can_time_t t = {.rtc_epoch = BaseRtc_GetEpoch(),
                  .uptime_ms = osKernelGetTickCount()};
  (void)CanApp_SendPdo(CANOPEN_TIME_BASE, &t, sizeof(t));
}

// last TPDO1 / START sent per local id, canTask only
static can_tpdo1_state_t tpdo1_sent[CAN_TABLE_SIZE];
static uint8_t tpdo1_valid[CAN_TABLE_SIZE];
static can_start_info_t start_sent[CAN_TABLE_SIZE];
static uint8_t start_valid[CAN_TABLE_SIZE];

// next telemetry tick sends every TPDO1 / START, changed or not (EchoNexus
// connected)
static void tpdo1_resend_all(void) {
  memset(tpdo1_valid, 0, sizeof(tpdo1_valid));
  memset(start_valid, 0, sizeof(start_valid));
}

// sends frame when it differs from *last, or *valid is 0
// not sent (TX queue full): retried on the next tick
static void send_on_change(uint32_t cob_base, const void *frame, void *last,
                           uint8_t *valid, uint8_t len) {
  if (*valid && memcmp(frame, last, len) == 0) {
    return;
  }
  if (CanApp_SendPdo(cob_base, frame, len)) {
    memcpy(last, frame, len);
    *valid = 1U;
  }
}

// canTask, every 100 ms: TPDO1 + START per known machine when they changed
// (LoRa report, command status, lost), TPDO3 + TIME every 1 s
static void on_can_telemetry(void) {
  static uint32_t last_ms;
  uint32_t now = osKernelGetTickCount();
  int periodic = now - last_ms >= CAN_TELEMETRY_PERIOD_MS;
  if (periodic) {
    last_ms = now;
  }

  uint8_t heard = 0U;
  for (uint8_t local = 1U; local <= CAN_TABLE_SIZE; local++) {
    uint32_t machine_id = MachineTable_GetMachineId(local);
    if (machine_id == 0U) {
      continue;
    }
    // loraTask updates the entry: copy it whole
    machine_entry_t e;
    int found = 0;
    taskENTER_CRITICAL();
    const machine_entry_t *src = node_find_machine(&node, machine_id);
    if (src != NULL) {
      e = *src;
      found = 1;
    }
    taskEXIT_CRITICAL();
    // no entry until heard or commanded
    if (!found) {
      continue;
    }
    // lost: heard before, then silent; never heard (only commanded) = not lost
    int lost = e.last_seen_ms != 0U &&
               (uint32_t)(fw_millis() - e.last_seen_ms) >= MACHINE_LOST_MS;
    if (e.last_seen_ms != 0U && !lost) {
      heard++;
    }
    can_tpdo1_state_t f = {
        .machine_id = local,
        .state = e.state,
        .status_or_phase = CAN_PACK_TPDO1_STATUS((uint8_t)e.cmd, e.cmd_result, lost),
        .outputs = 0U, // not in LoRa reports
        .rpm = e.rpm,
        .rssi_dbm = link_rssi[local - 1U],
        .snr_db = link_snr[local - 1U],
    };
    uint8_t i = local - 1U;
    send_on_change(CANOPEN_TPDO1_BASE, &f, &tpdo1_sent[i], &tpdo1_valid[i],
                   sizeof(f));

    can_start_info_t s = {
        .machine_id = local,
        .state = e.state,
        .phase = e.phase,
        .attempt = e.attempt,
        .max_attempts = node_cfg.start_attempts,
        .fail = e.fail,
    };
    send_on_change(CANOPEN_START_BASE, &s, &start_sent[i], &start_valid[i],
                   sizeof(s));
  }

  if (!periodic) {
    return;
  }

  can_tpdo3_base_info_t info = {
      .local_mesh_id = BASE_ID,
      .bw_sf = CAN_PACK_SF_BW(radio_cfg_dev.sf, radio_cfg_dev.bw),
      .tx_pwr_dbm = radio_dev.tx_power_dbm,
      .radio_flags = CAN_PACK_RADIO_FLAGS(radio_dev.state, radio_dev.rx_boosted,
                                          1, 0U),
      .active_machines = heard,
      .tx_dropped = clamp_u8(node.tx_dropped),
      .freq_100khz = (uint16_t)(radio_cfg_dev.freq_hz / 100000UL),
  };
  (void)CanApp_SendTpdo3(&info);

  send_time_frame();
}

// canTask: RPDO4 from EchoNexus (on connection), RTC = PC time
// unix seconds UTC, RTC years 2000..2099
#define RTC_EPOCH_MIN 946684800UL  // 2000-01-01 00:00:00
#define RTC_EPOCH_MAX 4102444799UL // 2099-12-31 23:59:59

static void on_can_rtc_set(const can_app_frame_t *frame) {
  if (frame->dlc != sizeof(can_rpdo4_rtc_set_t)) {
    return;
  }
  can_rpdo4_rtc_set_t req;
  memcpy(&req, frame->data, sizeof(req));

  if (req.rtc_epoch < RTC_EPOCH_MIN || req.rtc_epoch > RTC_EPOCH_MAX) {
    printf("[CAN] RTC set to %lu refused: out of 2000..2099\r\n",
           (unsigned long)req.rtc_epoch);
  } else {
    uint32_t before = BaseRtc_GetEpoch();
    bool ok = BaseRtc_SetEpoch(req.rtc_epoch);
    printf("[CAN] RTC set %lu -> %lu %s\r\n", (unsigned long)before,
           (unsigned long)req.rtc_epoch, ok ? "ok" : "failed");
  }
  send_time_frame(); // reply: what the RTC holds now
  tpdo1_resend_all(); // sent on EchoNexus connection: give it every machine
}

// radio callbacks, called from loraTask by Radio_IrqProcess
static void on_rx_done(const uint8_t *payload, uint8_t size, int8_t rssi,
                       int8_t snr) {
  // base: only machines in the table are handled
  // undecodable frames go through, lora-comm drops them
  packet_t p;
  if (is_base && decode_frame(payload, size, &p)) {
    uint8_t local = MachineTable_GetLocalId(p.header.source);
    if (local == 0U) {
      printf("[RX] up=%lu unknown src=%lu dropped\r\n",
             (unsigned long)fw_millis(), (unsigned long)p.header.source);
      return;
    }
    link_rssi[local - 1U] = rssi;
    link_snr[local - 1U] = snr;
    send_lora_debug(&p, payload, size, 0, rssi, snr);
  }
  platform_fw_rx_isr(payload, size);
  printf("[RX] up=%lu rssi=%d snr=%d", (unsigned long)fw_millis(), (int)rssi,
         (int)snr);
  log_frame(payload, size);
}

static void on_tx_done(void) {
  printf("[TX] up=%lu done\r\n", (unsigned long)fw_millis());
}

// DEBUG: a frame heard but dropped by the radio (bad LoRa CRC or header)
// CRC error: payload as received, fields decoded without any CRC check (may
// be the corrupted bytes)
static void on_rx_error(uint16_t err_flags, const uint8_t *payload,
                        uint8_t size, int8_t rssi, int8_t snr) {
  printf("[RX] up=%lu %s error rssi=%d snr=%d len=%u",
         (unsigned long)fw_millis(),
         (err_flags & SX1268_IRQ_HEADER_ERROR) ? "header" : "crc", (int)rssi,
         (int)snr, (unsigned int)size);
  packet_t p;
  if (size > PACKET_CRC_SIZE &&
      packet_decode(payload, size - PACKET_CRC_SIZE, &p)) {
    printf(" unchecked src=%lu dst=%lu id=%lu ttl=%u kind=%u",
           (unsigned long)p.header.source, (unsigned long)p.header.dest,
           (unsigned long)p.header.id, (unsigned int)p.header.ttl,
           (unsigned int)p.payload.kind);
  }
  if (size > 0U) {
    // lora-comm's CRC32: ok = the payload is intact, only the LoRa CRC failed
    printf(" app_crc=%s", decode_frame(payload, size, &p) ? "ok" : "bad");
  }
  printf("\r\n");
  if (size > 0U) {
    log_hex("[RX]  bad", payload, size);
  }
}

static void on_tx_timeout(void) {
  printf("[TX] up=%lu timeout\r\n", (unsigned long)fw_millis());
}

static const radio_events_t radio_events = {.tx_done = on_tx_done,
                                            .tx_timeout = on_tx_timeout,
                                            .rx_done = on_rx_done,
                                            .rx_error = on_rx_error};

//
// lora-comm hooks
//

uint32_t fw_machine_id(void) {
  // unique per chip
  uint32_t id = HAL_GetUIDw0() ^ HAL_GetUIDw1() ^ HAL_GetUIDw2();
  // 0 is BASE_ID so never return it
  return id != BASE_ID ? id : 1;
}

// MOD_OPT strap: high = base station, low = machine (unsoldered by default)
int fw_is_base_station(void) {
  return HAL_GPIO_ReadPin(MOD_OPT_GPIO_Port, MOD_OPT_Pin) == GPIO_PIN_SET;
}

// tick rate is 1000 Hz (freertos' configTICK_RATE_HZ)
uint32_t fw_millis(void) { return osKernelGetTickCount(); }

uint32_t fw_random(void) {
  uint32_t r;
  if (HAL_RNG_GenerateRandomNumber(&hrng, &r) != HAL_OK) {
    r = fw_millis() ^ fw_machine_id(); // still varies per node and over time
  }
  return r;
}

// listen before talk: a CAD scan before each TX; activity = busy, lora-comm
// retries on a later tick, after a random backoff that desyncs the nodes
// waiting on the same packet
static bool lbt_backoff;       // no TX before lbt_retry_at
static uint32_t lbt_retry_at;  // fw_millis()
static uint8_t lbt_busy_count; // scans busy in a row for the next frame

// 1 if the channel is clear to send now, 0 to retry later
static int lbt_clear_to_send(void) {
  if (lbt_backoff) {
    if ((int32_t)(fw_millis() - lbt_retry_at) < 0) {
      return 0;
    }
    lbt_backoff = false;
  }
  // a packet found by the last scan still being received
  if (Radio_GetStatus(&radio_dev) == RADIO_STATE_RX_RUNNING &&
      radio_dev.cad_pending_after_rx) {
    return 0;
  }
  // radio event not handled yet (a frame just received): the scan would clear
  // it, Radio_IrqProcess gets it on the next tick
  if (radio_dev.irq_fired || Radio_IsDio1High(&radio_dev)) {
    return 0;
  }

  bool busy = false;
  if (Radio_ScanChannel(&radio_dev, &busy) != RADIO_OK) {
    // don't block TX on a failed scan
    printf("[TX] up=%lu CAD failed, sending\r\n", (unsigned long)fw_millis());
    busy = false;
  }
  if (!busy) {
    lbt_busy_count = 0;
    return 1;
  }
  if (++lbt_busy_count > LBT_MAX_BUSY) {
    // a stuck CAD (noise, jammer) must not block TX forever
    printf("[TX] up=%lu channel busy %u times, sending\r\n",
           (unsigned long)fw_millis(), (unsigned int)LBT_MAX_BUSY);
    lbt_busy_count = 0;
    return 1;
  }
  uint32_t backoff = LBT_BACKOFF_MIN_MS +
                     fw_random() % (LBT_BACKOFF_MAX_MS - LBT_BACKOFF_MIN_MS + 1U);
  lbt_retry_at = fw_millis() + backoff;
  lbt_backoff = true;
  printf("[TX] up=%lu channel busy (%u/%u), retry in %lu ms\r\n",
         (unsigned long)fw_millis(), (unsigned int)lbt_busy_count,
         (unsigned int)LBT_MAX_BUSY, (unsigned long)backoff);
  // radio left in RX on the packet found, or restarted by the task loop
  return 0;
}

int fw_radio_send(const uint8_t *buf, size_t len) {
  if (Radio_GetStatus(&radio_dev) == RADIO_STATE_TX_RUNNING ||
      len > RADIO_MAX_PAYLOAD_LENGTH || !lbt_clear_to_send()) {
    return 0;
  }
  // interrupts RX; the task loop restarts it once TX is done
  if (Radio_Send(&radio_dev, buf, (uint8_t)len) != RADIO_OK) {
    return 0;
  }
  printf("[TX] up=%lu start", (unsigned long)fw_millis());
  log_frame(buf, len);
  log_hex("[TX] sent", buf, len);
  packet_t p;
  if (is_base && decode_frame(buf, len, &p)) {
    send_lora_debug(&p, buf, len, 1, 0, 0);
  }
  return 1;
}

uint32_t fw_crc32(const uint8_t *buf, size_t len) {
  return HwCrc_Calculate(buf, len); // shared with the machine table
}

// TODO: confirm relay states for each key mode
void fw_key_start(void) {
  HAL_GPIO_WritePin(IGNITION_PORT, IGNITION_PIN, GPIO_PIN_RESET);
  HAL_GPIO_WritePin(STARTER_PORT, STARTER_PIN, GPIO_PIN_SET);
}

void fw_key_on(void) {
  HAL_GPIO_WritePin(STARTER_PORT, STARTER_PIN, GPIO_PIN_RESET);
  HAL_GPIO_WritePin(IGNITION_PORT, IGNITION_PIN, GPIO_PIN_SET);
}

void fw_key_off(void) {
  HAL_GPIO_WritePin(STARTER_PORT, STARTER_PIN, GPIO_PIN_RESET);
  HAL_GPIO_WritePin(IGNITION_PORT, IGNITION_PIN, GPIO_PIN_RESET);
}

//
// machine: engine speed from the ECU, J1939 EEC1 (ENGINE_RPM_STALE_MS above)
//

// written by canTask, read by loraTask
static uint16_t ecu_rpm = RPM_UNKNOWN;
static uint32_t ecu_rpm_ms; // fw_millis() of the last EEC1

// canTask: EEC1 from any source address (one engine per machine)
static void on_can_eec1(const can_app_frame_t *frame) {
  if (frame->dlc < J1939_EEC1_DLC) {
    return;
  }
  const uint8_t *d = &frame->data[J1939_EEC1_SPEED_BYTE];
  uint16_t raw = (uint16_t)(d[0] | ((uint16_t)d[1] << 8U));
  // error / not available: the ECU is up but can't tell
  uint16_t rpm = raw <= J1939_RAW16_VALID_MAX
                     ? (uint16_t)(raw / J1939_EEC1_SPEED_DIV)
                     : RPM_UNKNOWN;
  taskENTER_CRITICAL();
  ecu_rpm = rpm;
  ecu_rpm_ms = fw_millis();
  taskEXIT_CRITICAL();
}

uint16_t fw_engine_rpm(void) {
  taskENTER_CRITICAL();
  uint16_t rpm = ecu_rpm;
  uint32_t at = ecu_rpm_ms;
  taskEXIT_CRITICAL();
  return (uint32_t)(fw_millis() - at) < ENGINE_RPM_STALE_MS ? rpm
                                                            : RPM_UNKNOWN;
}

battery_info_t fw_battery(void) { return BmsMonitor_GetBattery(); }

void fw_horn(int on) {
  HAL_GPIO_WritePin(HORN_PORT, HORN_PIN, on ? GPIO_PIN_SET : GPIO_PIN_RESET);
}

void fw_beacon(int on) {
  HAL_GPIO_WritePin(BEACON_PORT, BEACON_PIN,
                    on ? GPIO_PIN_SET : GPIO_PIN_RESET);
}

// base: called when a machine's error state changes
void fw_on_error(uint32_t node_id, uint32_t ack_id, uint16_t code,
                 uint16_t detail) {
  ErrLog_PushRemote(node_id, ack_id, code, detail);
}

// lora-comm only counts failures, logs each new one
// to be run on every tick
static void check_mesh_errors(void) {
  static uint32_t tx_dropped, machines_dropped;
  static cmd_status_t cmd[LORA_MAX_MACHINES];

  if (node.tx_dropped != tx_dropped) {
    tx_dropped = node.tx_dropped;
    ErrLog_PushLocal(ERR_MESH_TX_QUEUE_FULL, 0, (uint16_t)tx_dropped);
  }
  if (node.machines_dropped != machines_dropped) {
    machines_dropped = node.machines_dropped;
    ErrLog_PushLocal(ERR_MESH_TABLE_FULL, 0, (uint16_t)machines_dropped);
  }
  for (size_t i = 0; i < node.machine_count; i++) {
    const machine_entry_t *e = &node.machines[i];
    if (e->cmd == CMD_NO_ACK && cmd[i] != CMD_NO_ACK) {
      ErrLog_PushRemote(e->id, e->cmd_id, ERR_MESH_ACK_TIMEOUT, 0);
    }
    // acked but not carried out: machine state unchanged, log why
    if (e->cmd == CMD_REFUSED && cmd[i] != CMD_REFUSED) {
      err_code_t code = e->cmd_result == CMD_RESULT_ENGINE_TURNING
                            ? ERR_ENG_START_REFUSED_TURN
                            : ERR_MESH_CMD_REFUSED;
      ErrLog_PushRemote(e->id, e->cmd_id, code, e->cmd_result);
    }
    cmd[i] = e->cmd;
  }
}

// base: logs how a start or a run ended, from the state changes in reports
// NOTE: a lost STOPPING report makes a STOP read as a stall
static void check_machine_outcomes(void) {
  // same index as machines, last state heard, STATE_UNSEEN until heard
  enum { STATE_UNSEEN = 0xFFU };
  static uint8_t prev[LORA_MAX_MACHINES];
  static int init;
  if (!init) {
    memset(prev, STATE_UNSEEN, sizeof(prev));
    init = 1;
  }

  for (size_t i = 0; i < node.machine_count; i++) {
    const machine_entry_t *e = &node.machines[i];
    if (e->last_seen_ms == 0U) {
      continue; // commanded, never heard
    }
    uint8_t was = prev[i];
    prev[i] = e->state;
    // first report: what came before is unknown
    if (was == STATE_UNSEEN || was == e->state) {
      continue;
    }
    switch (e->state) {
    case MACHINE_START_FAILED:
      // every attempt failed, detail = start_fail_t of the last one
      ErrLog_PushRemote(e->id, 0, ERR_ENG_START_MAX_ROUNDS, e->fail);
      break;
    case MACHINE_STOP_FAILED:
      ErrLog_PushRemote(e->id, 0, ERR_ENG_STOP_TIMEOUT, 0);
      break;
    case MACHINE_STOPPED:
      // not through STOPPING: the machine stopped it, detail 1 = J1939 lost,
      // 0 = stalled (rpm 0)
      if (was == MACHINE_RUNNING) {
        ErrLog_PushRemote(e->id, 0, ERR_ENG_STALLED,
                          e->rpm == RPM_UNKNOWN ? 1U : 0U);
      }
      break;
    default:
      break;
    }
  }
}

// base: logs each machine the first time it is heard
static void check_new_machines(void) {
  // same index as machines
  static uint8_t known[LORA_MAX_MACHINES];

  for (size_t i = 0; i < node.machine_count; i++) {
    const machine_entry_t *e = &node.machines[i];
    // last_seen_ms == 0: command sent, but never heard
    if (!known[i] && e->last_seen_ms != 0) {
      known[i] = 1;
      printf("[INFO] up=%lu new machine id=%lu state=%u (%u/%u)\r\n",
             (unsigned long)fw_millis(), (unsigned long)e->id,
             (unsigned int)e->state, (unsigned int)(i + 1),
             (unsigned int)LORA_MAX_MACHINES);
    }
  }
}

// machine: ErrLog_Push* sink helper, only latest reported
static void forward_error(const err_log_entry_t *entry) {
  LoraApp_SetError(entry->code, entry->detail);
}

//
// task
//

static void lora_task(void *argument) {
  (void)argument;
  if (!node_init_fw(&node, &node_cfg)) { // 0 = machine id is BASE_ID
    Error_Handler();
  }

  for (;;) {
    // wakes on command, or ticks LOOP_PERIOD_MS
    lora_cmd_t cmd;
    if (osMessageQueueGet(cmd_queue, &cmd, NULL, LOOP_PERIOD_MS) == osOK) {
      if (cmd.kind == CMD_SET_ERROR) {
        node_set_error(&node, cmd.arg.error.code, cmd.arg.error.detail);
      } else if (cmd.kind == CMD_CLEAR_ERROR) {
        if (node.last_error != ERR_NONE &&
            ERR_GET_MOD(node.last_error) == cmd.arg.module) {
          node_set_error(&node, ERR_NONE, 0);
        }
      } else {
        node_send_command(&node, cmd.arg.machine_id, (payload_kind_t)cmd.kind);
      }
    }
    // right now: EXTI2 flags IRQ, then handled here
    // rx_done (here) -> platform_fw_rx_isr (lora-comm)
    Radio_IrqProcess(&radio_dev);
    if (Radio_GetStatus(&radio_dev) == RADIO_STATE_IDLE) {
      // back to receiving when idle
      Radio_Receive(&radio_dev, 0, true);
    }
    platform_fw_poll(&node);
    check_mesh_errors();
    check_machine_outcomes();
    check_new_machines();

    // watchdog heartbeat: lora task is alive
    (void)Iwdg_Heartbeat(&iwdg_dev, IWDG_HEARTBEAT_LORA_TASK);
  }
}

bool LoraApp_Init(bool is_base_p) {
  is_base = is_base_p;
  return Radio_Init(&radio_dev, &radio_events) == RADIO_OK &&
         Radio_ConfigureLora(&radio_dev, &radio_cfg_dev) == RADIO_OK;
}

// base, from canTask: RPDO1 local id -> paired machine, queued for loraTask
static void on_can_command(const can_app_frame_t *frame) {
  if (frame->dlc != sizeof(can_rpdo1_cmd_t)) {
    return;
  }
  can_rpdo1_cmd_t cmd;
  memcpy(&cmd, frame->data, sizeof(cmd));

  uint32_t machine_id = MachineTable_GetMachineId(cmd.target_id);
  if (machine_id == 0U) {
    printf("[CAN] cmd=%u to #%u ignored: not paired\r\n",
           (unsigned int)cmd.cmd, (unsigned int)cmd.target_id);
    return;
  }

  uint8_t kind;
  switch (cmd.cmd) {
  case CAN_CMD_START:
    kind = PAYLOAD_START;
    break;
  case CAN_CMD_STOP:
    kind = PAYLOAD_STOP;
    break;
  default:
    // IO_SET has no LoRa payload yet
    printf("[CAN] cmd=%u to #%u ignored: not sent over LoRa\r\n",
           (unsigned int)cmd.cmd, (unsigned int)cmd.target_id);
    return;
  }

  bool queued = LoraApp_Command(machine_id, kind);
  printf("[CAN] %s -> #%u (id %lu)%s\r\n",
         kind == PAYLOAD_START ? "START" : "STOP",
         (unsigned int)cmd.target_id, (unsigned long)machine_id,
         queued ? "" : " dropped: command queue full");
}

// launch custom freertos lora task
bool LoraApp_Start(void) {
  const osMessageQueueAttr_t q_attr = {
      .name = "loraCmd",
      .cb_mem = &cmd_queue_cb,
      .cb_size = sizeof(cmd_queue_cb),
      .mq_mem = cmd_queue_mem,
      .mq_size = sizeof(cmd_queue_mem),
  };
  cmd_queue = osMessageQueueNew(CMD_QUEUE_LEN, sizeof(lora_cmd_t), &q_attr);

  const osThreadAttr_t t_attr = {
      .name = "loraTask",
      .cb_mem = &lora_task_cb,
      .cb_size = sizeof(lora_task_cb),
      .stack_mem = lora_task_stack,
      .stack_size = sizeof(lora_task_stack),
      .priority = osPriorityNormal,
  };
  if (cmd_queue == NULL || osThreadNew(lora_task, NULL, &t_attr) == NULL) {
    return false;
  }

  if (!is_base) {
    ErrLog_RegisterSink(forward_error);
    // engine speed from the ECU (before CanApp_Start)
    (void)CanApp_RegisterRxHandler(true, (uint32_t)J1939_PGN_EEC1 << 8U,
                                   J1939_ID_PGN_MASK, on_can_eec1);
  } else {
    // EchoNexus START / STOP -> LoRa, state -> EchoNexus (before CanApp_Start)
    (void)CanApp_RegisterPdoRx(CANOPEN_RPDO1_BASE, on_can_command);
    CanApp_RegisterTelemetryCb(on_can_telemetry);
    (void)CanApp_RegisterPdoRx(CANOPEN_RPDO4_BASE, on_can_rtc_set);
  }
  return true;
}

// non-blocking: false if the queue is full
static bool queue_cmd(const lora_cmd_t *cmd) {
  return osMessageQueuePut(cmd_queue, cmd, 0, 0) == osOK;
}

bool LoraApp_Command(uint32_t machine_id, uint8_t kind) {
  lora_cmd_t cmd = {.kind = kind, .arg.machine_id = machine_id};
  return queue_cmd(&cmd);
}

bool LoraApp_SetError(err_code_t code, uint16_t detail) {
  lora_cmd_t cmd = {.kind = CMD_SET_ERROR,
                    .arg.error = {.code = (uint16_t)code, .detail = detail}};
  return queue_cmd(&cmd);
}

bool LoraApp_ClearError(err_module_t module) {
  lora_cmd_t cmd = {.kind = CMD_CLEAR_ERROR, .arg.module = (uint16_t)module};
  return queue_cmd(&cmd);
}
