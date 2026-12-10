#include "Systems/bms_monitor.h"
#include "Comm/lora_app.h"
#include "FreeRTOS.h"
#include "Systems/error_log.h"
#include "Systems/iwdg.h"
#include "cmsis_os2.h"
#include "main.h"
#include "task.h"

#define BMS_POLL_MS 5000U
// consecutive failed polls before reporting
#define BMS_MAX_FAILS 3U

static StaticTask_t bms_task_cb;
static uint64_t bms_task_stack[256]; // 2 KB, uint64_t for 8-byte alignment

// written by bmsTask, read by loraTask
static battery_info_t battery = {.soc = BATTERY_SOC_UNKNOWN};

extern iwdg_t iwdg_dev;


static void set_battery(battery_info_t b) {
  taskENTER_CRITICAL();
  battery = b;
  taskEXIT_CRITICAL();
}

battery_info_t BmsMonitor_GetBattery(void) {
  taskENTER_CRITICAL();
  battery_info_t b = battery;
  taskEXIT_CRITICAL();
  return b;
}

// rounds to nearest (signed), clamped to [min, max]
static int32_t to_int_clamped(float value, int32_t min, int32_t max) {
  int32_t v = (int32_t)(value + (value < 0.0f ? -0.5f : 0.5f));
  return v < min ? min : (v > max ? max : v);
}

static battery_info_t read_battery(const bms_data_t *d) {
  return (battery_info_t){
      .soc = (uint8_t)to_int_clamped(d->soc_percent, 0, 100),
      .voltage =
          (uint16_t)to_int_clamped(d->cumulative_voltage_v * 10.0f, 0, UINT16_MAX),
      .current = (int16_t)to_int_clamped(d->current_a * 10.0f, INT16_MIN, INT16_MAX),
  };
}

static void bms_task(void *argument) {
  bms_t *bms = argument;
  err_code_t reported = ERR_NONE;
  uint16_t reported_detail = 0U;
  uint8_t fails = 0U;

  for (;;) {
    // no logs, so only changes in log
    bms_error_t err = BMS_GetFailureStatus(bms);
    if (err == BMS_OK) {
      err = BMS_GetSocVoltageCurrent(bms);
    }

    // unchanged until BMS_MAX_FAILS is reached
    err_code_t code = reported;
    uint16_t detail = reported_detail;
    if (err == BMS_OK) {
      const uint8_t fault = bms->data.faults.fault_code;
      set_battery(read_battery(&bms->data));
      fails = 0U;
      code = ERR_NONE;
      detail = 0U;
      if (fault != 0U) {
        code = ERR_BMS_INTERNAL_FAULT;
        detail =
            (uint16_t)(((uint16_t)bms->data.faults.protection_fault << 8U) |
                       fault);
      }
    } else if (fails < BMS_MAX_FAILS) {
      fails++;
      if (fails == BMS_MAX_FAILS) {
        set_battery((battery_info_t){.soc = BATTERY_SOC_UNKNOWN});
        code = ERR_FROM_BMS_HW(err);
        detail = 0U;
      }
    }

    if ((code != reported) || (detail != reported_detail)) {
      if (code != ERR_NONE) {
        // sinked to lora
        ErrLog_PushLocal(code, 0U, detail);
        reported = code;
        reported_detail = detail;
      } else if (LoraApp_ClearError(ERR_MOD_BMS)) {
        // queue full: retried on next poll
        reported = ERR_NONE;
        reported_detail = 0U;
      }
    }

    // watchdog heartbeat: bms task is alive
    (void)Iwdg_Heartbeat(&iwdg_dev, IWDG_HEARTBEAT_BMS_TASK);
    osDelay(BMS_POLL_MS);
  }
}

void BmsMonitor_Start(bms_t *bms) {
  const osThreadAttr_t attr = {
      .name = "bmsTask",
      .cb_mem = &bms_task_cb,
      .cb_size = sizeof(bms_task_cb),
      .stack_mem = bms_task_stack,
      .stack_size = sizeof(bms_task_stack),
      .priority = osPriorityNormal,
  };
  if (osThreadNew(bms_task, bms, &attr) == NULL) {
    Error_Handler();
  }
}
