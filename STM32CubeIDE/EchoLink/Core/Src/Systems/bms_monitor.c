#include "Systems/bms_monitor.h"
#include "Comm/lora_app.h"
#include "FreeRTOS.h"
#include "Systems/error_log.h"
#include "cmsis_os2.h"
#include "main.h"
#include "task.h"

#define BMS_POLL_MS 5000U
// consecutive failed polls before reporting
#define BMS_MAX_FAILS 3U

static StaticTask_t bms_task_cb;
static uint64_t bms_task_stack[256]; // 2 KB, uint64_t for 8-byte alignment

static void bms_task(void *argument) {
  bms_t *bms = argument;
  err_code_t reported = ERR_NONE;
  uint16_t reported_detail = 0U;
  uint8_t fails = 0U;

  for (;;) {
    // these getters don't log, so only changes reach the error log
    bms_error_t err = BMS_GetFailureStatus(bms);
    if (err == BMS_OK) {
      err = BMS_GetSocVoltageCurrent(bms);
    }

    // unchanged until BMS_MAX_FAILS is reached
    err_code_t code = reported;
    uint16_t detail = reported_detail;
    if (err == BMS_OK) {
      const uint8_t fault = bms->data.faults.fault_code;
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
        code = ERR_FROM_BMS_HW(err);
        detail = 0U;
      }
    }

    if ((code != reported) || (detail != reported_detail)) {
      if (code != ERR_NONE) {
        ErrLog_PushLocal(code, 0U, detail); // sink reports it over LoRa
        reported = code;
        reported_detail = detail;
      } else if (LoraApp_ClearError(ERR_MOD_BMS)) {
        // queue full: retried on next poll
        reported = ERR_NONE;
        reported_detail = 0U;
      }
    }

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
