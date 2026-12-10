#ifndef INC_LORA_APP_H
#define INC_LORA_APP_H

#include <stdbool.h>
#include <stdint.h>

#include "Protocols/echolink_error_code_protocol.h"

// radio init + LoRa config, is_base: role strap read by main
// false on failure; call before LoraApp_Start
bool LoraApp_Init(bool is_base);

// creates loraTask and command queue, registers its CAN handlers
// false if the task / queue can't be created
// NOTE: call before CanApp_Start and osKernelStart
bool LoraApp_Start(void);

// base only: queue start/stop command for machines, false if queue is full
bool LoraApp_Command(uint32_t machine_id, uint8_t kind);

// machine only: set error sent in every report until cleared
// NOTE: called by ErrLog_Push* as sink
bool LoraApp_SetError(err_code_t code, uint16_t detail);

// machine only: clear reported error from module
bool LoraApp_ClearError(err_module_t module);

#endif /* INC_LORA_APP_H */
