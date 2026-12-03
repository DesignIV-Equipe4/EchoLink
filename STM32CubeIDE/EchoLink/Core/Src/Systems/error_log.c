#include "Systems/error_log.h"
#include "FreeRTOS.h"
#include "cmsis_os2.h"
#include "task.h"
#include <stdio.h>
#include <string.h>

// ringbuffer
static err_log_entry_t ring[ERR_LOG_CAPACITY];
static uint16_t head = 0U;
static uint16_t count = 0U;

static bool is_base = false;
static uint32_t local_id = 0U;

// RTC on base
static err_log_rtc_fn_t rtc_fnc = NULL;

// Dumper
static err_log_sink_fn_t sink_fn = NULL;


void ErrLog_Init(bool is_base_p, uint32_t local_node_id, err_log_rtc_fn_t rtc_fn) {
    memset(ring, 0, sizeof(ring));
    head     = 0U;
    count    = 0U;
    is_base  = is_base_p;
    local_id = local_node_id;
    rtc_fnc   = is_base ? rtc_fn : NULL;
}

void ErrLog_RegisterSink(err_log_sink_fn_t sink) {
    sink_fn = sink;
}

static void ErrLog_PushInternal(uint32_t node_id, uint32_t cmd_ack_id, err_code_t code, uint16_t detail) {
    if(code == ERR_NONE) {
        return;
    }

    err_log_entry_t entry = {
        .rtc_epoch      = (is_base && rtc_fnc != NULL) ? rtc_fnc() : 0U,
        .uptime_ms      = osKernelGetTickCount(),
        .source_node_id = node_id,
        .cmd_ack_id     = cmd_ack_id,
        .code           = code,
        .detail         = detail,
    };

    // before the scheduler: one context, and a critical section there would leave
    // BASEPRI set until osKernelStart (HAL tick masked -> HAL_Delay hangs)
    bool rtos = osKernelGetState() == osKernelRunning;
    if(rtos) {
        taskENTER_CRITICAL();
    }
    ring[head] = entry;
    head = (uint16_t)((head + 1U) % ERR_LOG_CAPACITY);
    if(count < ERR_LOG_CAPACITY) {
        count++;
    }
    if(rtos) {
        taskEXIT_CRITICAL();
    }

    // DEBUG only
    printf("[ERR] rtc=%lu up=%lu node=%lu ack=%lu code=0x%04X det=0x%04X\r\n",
           (unsigned long)entry.rtc_epoch, (unsigned long)entry.uptime_ms,
           (unsigned long)entry.source_node_id, (unsigned long)entry.cmd_ack_id,
           (unsigned int)entry.code, (unsigned int)entry.detail);

    if(sink_fn != NULL) {
        sink_fn(&entry);
    }
}

void ErrLog_PushLocal(err_code_t code, uint32_t cmd_ack_id, uint16_t detail) {
    ErrLog_PushInternal(local_id, cmd_ack_id, code, detail);
}

void ErrLog_PushRemote(uint32_t remote_node_id, uint32_t cmd_ack_id, err_code_t code, uint16_t detail) {
    ErrLog_PushInternal(remote_node_id, cmd_ack_id, code, detail);
}

uint16_t ErrLog_Count(void) {
    return count;
}

bool ErrLog_Pop(err_log_entry_t *out) {
    if(out == NULL) {
        return false;
    }

    bool ok = false;
    taskENTER_CRITICAL();
    if(count > 0U) {
        uint16_t tail = (uint16_t)((head + ERR_LOG_CAPACITY - count) % ERR_LOG_CAPACITY);
        *out = ring[tail];
        count--;
        ok = true;
    }
    taskEXIT_CRITICAL();

    return ok;
}
