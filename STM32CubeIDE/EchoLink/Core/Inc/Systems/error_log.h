/*
 * error_log.h
 *
 *  Created on: 1 déc. 2026
 *      Author: gagno
 */

#ifndef INC_SYSTEMS_ERROR_LOG_H_
#define INC_SYSTEMS_ERROR_LOG_H_


#include "Protocols/echolink_error_code_protocol.h"
#include <stdbool.h>
#include <stdint.h>

#define ERR_LOG_CAPACITY 32U

typedef struct {
    uint32_t   rtc_epoch;      // Only on base station
    uint32_t   uptime_ms;      // local osKernelGetTickCount()
    uint32_t   source_node_id; // BASE_ID or machine_id in fault
    uint32_t   cmd_ack_id;     // packet id of linked command (0 if asynchronous)
    err_code_t code;           // Error code
    uint16_t   detail;         // Raw context
} err_log_entry_t;

// Callback for CANopen sending and flash saving
typedef void (*err_log_sink_fn_t)(const err_log_entry_t *entry);

// RTC provider
typedef uint32_t (*err_log_rtc_fn_t)(void);

void ErrLog_Init(bool is_base, uint32_t local_node_id, err_log_rtc_fn_t rtc_fn);
void ErrLog_RegisterSink(err_log_sink_fn_t sink);

void ErrLog_PushLocal(err_code_t code, uint32_t cmd_ack_id, uint16_t detail);
void ErrLog_PushRemote(uint32_t remote_node_id, uint32_t cmd_ack_id, err_code_t code, uint16_t detail);

// Helpers dump CAN/SWDIO UART
uint16_t ErrLog_Count(void);
bool ErrLog_Pop(err_log_entry_t *out);


#endif /* INC_SYSTEMS_ERROR_LOG_H_ */
