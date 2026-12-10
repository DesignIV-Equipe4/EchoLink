#ifndef INC_SYSTEMS_IWDG_H_
#define INC_SYSTEMS_IWDG_H_


#include <stdbool.h>
#include <stdint.h>
#include "stm32l4xx_hal.h"

#define IWDG_HEARTBEAT_DEFAULT_TASK (1UL << 0U)
#define IWDG_HEARTBEAT_LORA_TASK    (1UL << 1U)
#define IWDG_HEARTBEAT_CAN_TASK     (1UL << 2U)
#define IWDG_HEARTBEAT_BMS_TASK     (1UL << 3U)

#define IWDG_HEARTBEAT_ALL_TASKS    (IWDG_HEARTBEAT_DEFAULT_TASK | \
                                     IWDG_HEARTBEAT_LORA_TASK    | \
                                     IWDG_HEARTBEAT_CAN_TASK     | \
                                     IWDG_HEARTBEAT_BMS_TASK)
                                     
// Check that the heartbeat bits are unique and do not overlap
_Static_assert((IWDG_HEARTBEAT_DEFAULT_TASK & IWDG_HEARTBEAT_LORA_TASK) == 0U, "IWDG heartbeat bits overlap");
_Static_assert((IWDG_HEARTBEAT_DEFAULT_TASK & IWDG_HEARTBEAT_CAN_TASK)  == 0U, "IWDG heartbeat bits overlap");
_Static_assert((IWDG_HEARTBEAT_DEFAULT_TASK & IWDG_HEARTBEAT_BMS_TASK)  == 0U, "IWDG heartbeat bits overlap");
_Static_assert((IWDG_HEARTBEAT_LORA_TASK    & IWDG_HEARTBEAT_CAN_TASK)  == 0U, "IWDG heartbeat bits overlap");
_Static_assert((IWDG_HEARTBEAT_LORA_TASK    & IWDG_HEARTBEAT_BMS_TASK)  == 0U, "IWDG heartbeat bits overlap");
_Static_assert((IWDG_HEARTBEAT_CAN_TASK     & IWDG_HEARTBEAT_BMS_TASK)  == 0U, "IWDG heartbeat bits overlap");


typedef enum {
    IWDG_STATUS_OK = 0,                     
    IWDG_STATUS_ERR_NULL_PTR,           // Null pointer passed to function
    IWDG_STATUS_ERR_NOT_INIT,           // Driver not initialized
    IWDG_STATUS_ERR_INVALID_PARAM,      // Invalid parameter passed to function
    IWDG_STATUS_ERR_ALREADY_INIT,       // Driver already initialized
    IWDG_STATUS_ERR_UNEXPECTED_TASK,    // Unexpected task heartbeat
    IWDG_STATUS_ERR_REFRESH_FAILED,     // HAL_IWDG_Refresh failed
    IWDG_STATUS_ERR_MAX           
} iwdg_err_t;

typedef struct {
    IWDG_HandleTypeDef *hiwdg;
    uint32_t    required_heartbeats;
    uint32_t    received_heartbeats;
    uint32_t    refresh_count;
    bool        initialized;
} iwdg_t;

iwdg_err_t Iwdg_Init(iwdg_t *dev, uint32_t required_mask);

iwdg_err_t Iwdg_SetRequiredHeartbeats(iwdg_t *dev, uint32_t required_mask);
iwdg_err_t Iwdg_EnableTask(iwdg_t *dev, uint32_t task_mask);
iwdg_err_t Iwdg_DisableTask(iwdg_t *dev, uint32_t task_mask);
iwdg_err_t Iwdg_Heartbeat(iwdg_t *dev, uint32_t task_heartbeat);
iwdg_err_t Iwdg_GetPendingTasks(const iwdg_t *dev, uint32_t *pending_mask);

bool Iwdg_WasResetByWatchdog(bool clear_flags);

// instance defined in main.c
extern iwdg_t iwdg_dev;

#endif /* INC_SYSTEMS_IWDG_H_ */
