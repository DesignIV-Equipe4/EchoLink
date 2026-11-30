#ifndef INC_LORA_APP_H
#define INC_LORA_APP_H

#include <stdint.h>

// creates loraTask and command queue
// NOTE: call before osKernelStart
void LoraApp_Start(void);

// base only: queue start/stop command for machine, 0 if queue is full
int LoraApp_Command(uint32_t machine_id, uint8_t kind);

#endif /* INC_LORA_APP_H */
