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

// max RX handlers: RPDO1, machine table, RTC set, J1939 EEC1 (machine), spare
#define CAN_APP_MAX_RX_HANDLERS 8U

// received frame, as given to RX handlers
typedef struct {
    uint32_t id;        // 11-bit StdId or 29-bit ExtId
    bool     extended;  // 29-bit id (J1939)
    uint8_t  dlc;
    uint8_t  data[8];
} can_app_frame_t;

// called from canTask, never from the ISR
typedef void (*can_app_rx_handler_t)(const can_app_frame_t *frame);

typedef void (*can_app_rpdo1_cb_t)(const can_rpdo1_cmd_t *cmd);
typedef void (*can_app_telemetry_cb_t)(void);


// ISOW1044_OK, or the init error: the board then runs without CAN
// base: errors go out as EMCY; machine: listen only (J1939 engine bus),
// its errors reach EchoNexus over LoRa through the base
uint8_t CanApp_Init(bool is_base);
// false only if the task / queues can't be created; no-op when CAN init failed
bool CanApp_Start(void);
bool CanApp_IsReady(void);

// frames of that id type with (id & mask) == (match & mask) go to handler,
// each frame to every matching handler
// NOTE: call before CanApp_Start; false when all slots are used
bool CanApp_RegisterRxHandler(bool extended, uint32_t match, uint32_t mask, can_app_rx_handler_t handler);

// CANopen frame for this node: base_cob_id + local node id
void CanApp_RegisterRpdo1Cb(can_app_rpdo1_cb_t cb);
void CanApp_RegisterTelemetryCb(can_app_telemetry_cb_t cb);

// queued, sent by canTask; false if the TX queue is full
bool CanApp_Send(uint32_t id, bool extended, const void *payload, uint8_t length);
bool CanApp_SendPdo(uint32_t base_cob_id, const void *payload, uint8_t length); // base_cob_id + node id

bool CanApp_SendTpdo1(const can_tpdo1_state_t *data);
bool CanApp_SendTpdo2(const can_tpdo2_lora_debug_t *data);
bool CanApp_SendTpdo3(const can_tpdo3_base_info_t *data);
bool CanApp_SendEmcy(const can_emcy_log_t *data);

// local node id + base_cob_id, for RX handler matches
uint32_t CanApp_NodeCobId(uint32_t base_cob_id);


#endif /* INC_COMM_CAN_APP_H_ */
