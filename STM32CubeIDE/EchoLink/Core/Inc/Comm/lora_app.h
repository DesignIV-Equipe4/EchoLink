#ifndef INC_LORA_APP_H
#define INC_LORA_APP_H

#include <stdint.h>

#include "Protocols/echolink_error_code_protocol.h"

// radio init + LoRa config
// 0 on failure; call before LoraApp_Start
int LoraApp_Init(void);

// creates loraTask and command queue
// NOTE: call before osKernelStart
void LoraApp_Start(void);

// base only: queue start/stop command for machines, 0 if queue is full
int LoraApp_Command(uint32_t machine_id, uint8_t kind);

// machine only: set error sent in every report until cleared
// NOTE: called by ErrLog_Push* as sink
int LoraApp_SetError(err_code_t code, uint16_t detail);

// machine only: clear reported error from module
int LoraApp_ClearError(err_module_t module);

#endif /* INC_LORA_APP_H */
