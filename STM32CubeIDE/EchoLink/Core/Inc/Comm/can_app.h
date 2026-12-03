/*
 * can_app.h
 *
 *  Created on: 3 déc. 2026
 *      Author: gagno
 */

#ifndef INC_COMM_CAN_APP_H_
#define INC_COMM_CAN_APP_H_


#include <stdbool.h>
#include <stdint.h>
#include "Protocols/echolink_can_protocol.h"
#include "Protocols/echolink_error_code_protocol.h"

typedef void (*can_app_rpdo1_cb_t)(const can_rpdo1_cmd_t *cmd);
typedef void (*can_app_rpdo2_cb_t)(const can_rpdo2_sim_t *sim);
typedef void (*can_app_telemetry_cb_t)(void);


uint8_t CanApp_Init(void);
bool CanApp_Start(void);

void CanApp_RegisterRpdo1Cb(can_app_rpdo1_cb_t cb);
void CanApp_RegisterRpdo2Cb(can_app_rpdo2_cb_t cb);
void CanApp_RegisterTelemetryCb(can_app_telemetry_cb_t cb);

bool CanApp_SendTpdo1(const can_tpdo1_state_t *data);
bool CanApp_SendTpdo2(const can_tpdo2_lora_debug_t *data);
bool CanApp_SendTpdo3(const can_tpdo3_base_info_t *data);
bool CanApp_SendEmcy(const can_emcy_log_t *data);


#endif /* INC_COMM_CAN_APP_H_ */
