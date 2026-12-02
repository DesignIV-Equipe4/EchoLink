/*
 * LoraComm -- EchoLink + LoraComm glue
 */

#include "Comm/lora_app.h"

#include "../LoraComm/platform_fw.h"
#include "Drivers/radio.h"
#include "FreeRTOS.h"
#include "Systems/error_log.h"
#include "cmsis_os2.h"
#include "main.h"
#include "queue.h"
#include "task.h"

extern RNG_HandleTypeDef hrng;
extern CRC_HandleTypeDef hcrc;
// radio instance and its config live in main.c (USER CODE PV)
extern radio_t radio_dev;
extern const radio_lora_config_t radio_cfg_dev;

#define LOOP_PERIOD_MS 10U // node_tick rate and DIO1 polling period

#define STARTER_PORT PWR_IO1_GPIO_Port
#define STARTER_PIN PWR_IO1_Pin
#define IGNITION_PORT PWR_IO2_GPIO_Port
#define IGNITION_PIN PWR_IO2_Pin
#define HORN_PORT PWR_IO3_GPIO_Port
#define HORN_PIN PWR_IO3_Pin
#define BEACON_PORT PWR_IO4_GPIO_Port
#define BEACON_PIN PWR_IO4_Pin

// starting values, most need measuring on hardware
static const NodeConfig node_cfg = {
    .default_ttl = 8,
    .forward_jitter_ms = 500,
    .telemetry_period_ms = 30000,
    .ack_timeout_ms = 5000,
    .running_rpm = 500,
    .horn_pulse_ms = 200,
    .start_attempt_ms = 30000,
    .start_settle_ms = 2000,
    .start_attempts = 3,
    .start_attempt_pause_ms = 10000,
    .start_round_pause_ms = 120000,
    .start_rounds = 3,
    .stop_timeout_ms = 15000,
};

static Node node; // large = off the stack

//
// task + queue
//

// not PayloadKind: for errors in LoraCmd
#define CMD_SET_ERROR 0xFFU
#define CMD_CLEAR_ERROR 0xFEU

typedef struct {
  uint32_t machine_id;
  uint8_t kind; // PAYLOAD_START, PAYLOAD_STOP, CMD_SET_ERROR, CMD_CLEAR_ERROR
  uint16_t err_code;   // SET: err_code_t, CLEAR: err_module_t
  uint16_t err_detail; // SET only
} LoraCmd;

#define CMD_QUEUE_LEN 4U
static StaticQueue_t cmd_queue_cb;
static uint8_t cmd_queue_mem[CMD_QUEUE_LEN * sizeof(LoraCmd)];
static osMessageQueueId_t cmd_queue;

static StaticTask_t lora_task_cb;
static uint64_t lora_task_stack[256]; // 2 KB, uint64_t for 8-byte alignment

// radio callback
static void on_rx_done(const uint8_t *payload, uint8_t size, int8_t rssi,
                       int8_t snr) {
  (void)rssi;
  (void)snr;
  platform_fw_rx_isr(payload, size);
}

static const radio_events_t radio_events = {.rx_done = on_rx_done};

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

int fw_radio_send(const uint8_t *buf, size_t len) {
  if (Radio_GetStatus(&radio_dev) == RADIO_STATE_TX_RUNNING ||
      len > RADIO_MAX_PAYLOAD_LENGTH) {
    return 0;
  }
  // interrupts RX; the task loop restarts it once TX is done
  return Radio_Send(&radio_dev, buf, (uint8_t)len) == RADIO_OK;
}

uint32_t fw_crc32(const uint8_t *buf, size_t len) {
  return HAL_CRC_Calculate(&hcrc, (uint32_t *)buf, (uint32_t)len);
}

// TODO: confirm relay states for each key mode
void fw_key_start(void) {
  HAL_GPIO_WritePin(IGNITION_PORT, IGNITION_PIN, GPIO_PIN_SET);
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

// TODO: replace with reading from J1939 on CAN1
// TODO: unknown on long time no J1939, save for non-block reading otherwise
uint16_t fw_engine_rpm(void) { return RPM_UNKNOWN; }

// TODO: confirm active level
void fw_horn(int on) {
  HAL_GPIO_WritePin(HORN_PORT, HORN_PIN, on ? GPIO_PIN_SET : GPIO_PIN_RESET);
}

// TODO: confirm active level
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
  static CmdStatus cmd[LORA_MAX_MACHINES];

  if (node.tx_dropped != tx_dropped) {
    tx_dropped = node.tx_dropped;
    ErrLog_PushLocal(ERR_MESH_TX_QUEUE_FULL, 0, (uint16_t)tx_dropped);
  }
  if (node.machines_dropped != machines_dropped) {
    machines_dropped = node.machines_dropped;
    ErrLog_PushLocal(ERR_MESH_TABLE_FULL, 0, (uint16_t)machines_dropped);
  }
  for (size_t i = 0; i < node.machine_count; i++) {
    const MachineEntry *e = &node.machines[i];
    if (e->cmd == CMD_NO_ACK && cmd[i] != CMD_NO_ACK) {
      ErrLog_PushRemote(e->id, e->cmd_id, ERR_MESH_ACK_TIMEOUT, 0);
    }
    cmd[i] = e->cmd;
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
    LoraCmd cmd;
    if (osMessageQueueGet(cmd_queue, &cmd, NULL, LOOP_PERIOD_MS) == osOK) {
      if (cmd.kind == CMD_SET_ERROR) {
        node_set_error(&node, cmd.err_code, cmd.err_detail);
      } else if (cmd.kind == CMD_CLEAR_ERROR) {
        if (node.last_error != ERR_NONE &&
            ERR_GET_MOD(node.last_error) == cmd.err_code) {
          node_set_error(&node, ERR_NONE, 0);
        }
      } else {
        node_send_command(&node, cmd.machine_id, (PayloadKind)cmd.kind);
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
  }
}

int LoraApp_Init(void) {
  return Radio_Init(&radio_dev, &radio_events) == RADIO_OK &&
         Radio_ConfigureLora(&radio_dev, &radio_cfg_dev) == RADIO_OK;
}

// launch custom freertos lora task
void LoraApp_Start(void) {
  const osMessageQueueAttr_t q_attr = {
      .name = "loraCmd",
      .cb_mem = &cmd_queue_cb,
      .cb_size = sizeof(cmd_queue_cb),
      .mq_mem = cmd_queue_mem,
      .mq_size = sizeof(cmd_queue_mem),
  };
  cmd_queue = osMessageQueueNew(CMD_QUEUE_LEN, sizeof(LoraCmd), &q_attr);

  const osThreadAttr_t t_attr = {
      .name = "loraTask",
      .cb_mem = &lora_task_cb,
      .cb_size = sizeof(lora_task_cb),
      .stack_mem = lora_task_stack,
      .stack_size = sizeof(lora_task_stack),
      .priority = osPriorityNormal,
  };
  if (cmd_queue == NULL || osThreadNew(lora_task, NULL, &t_attr) == NULL) {
    Error_Handler();
  }

  if (!fw_is_base_station()) {
    ErrLog_RegisterSink(forward_error);
  }
}

int LoraApp_Command(uint32_t machine_id, uint8_t kind) {
  LoraCmd cmd = {.machine_id = machine_id, .kind = kind};
  return osMessageQueuePut(cmd_queue, &cmd, 0, 0) == osOK;
}

int LoraApp_SetError(err_code_t code, uint16_t detail) {
  LoraCmd cmd = {.kind = CMD_SET_ERROR, .err_code = code, .err_detail = detail};
  return osMessageQueuePut(cmd_queue, &cmd, 0, 0) == osOK;
}

int LoraApp_ClearError(err_module_t module) {
  LoraCmd cmd = {.kind = CMD_CLEAR_ERROR, .err_code = (uint16_t)module};
  return osMessageQueuePut(cmd_queue, &cmd, 0, 0) == osOK;
}
