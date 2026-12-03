#include "Systems/hw_crc.h"

#include <stdbool.h>

#include "FreeRTOS.h"
#include "cmsis_os2.h"
#include "main.h"
#include "task.h"

extern CRC_HandleTypeDef hcrc;

uint32_t HwCrc_Calculate(const void *buf, size_t len) {
    // one peripheral, used by the LoRa task (packets) and the CAN task (machine table):
    // no task switch mid-calculation; interrupts stay on (a few us per packet)
    // before the scheduler runs there is only one context
    bool rtos = osKernelGetState() == osKernelRunning;
    if(rtos) {
        vTaskSuspendAll();
    }
    uint32_t crc = HAL_CRC_Calculate(&hcrc, (uint32_t *)buf, (uint32_t)len);
    if(rtos) {
        (void)xTaskResumeAll();
    }
    return crc;
}
