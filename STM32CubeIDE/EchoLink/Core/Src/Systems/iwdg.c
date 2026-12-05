#include "Systems/iwdg.h"
#include "FreeRTOS.h"
#include "task.h"


static inline bool IsSingleBitSet(uint32_t mask) {
    return (mask != 0U) && ((mask & (mask - 1U)) == 0U);
}

static inline bool IsValidTaskMask(uint32_t mask) {
    return (mask != 0U) && ((mask & ~IWDG_HEARTBEAT_ALL_TASKS) == 0U);
}

iwdg_err_t Iwdg_Init(iwdg_t *dev, uint32_t required_mask) {
    if((dev == NULL) || (dev->hiwdg->Instance == NULL)) {
        return IWDG_STATUS_ERR_NULL_PTR;
    }

    if(!IsValidTaskMask(required_mask)) {
        return IWDG_STATUS_ERR_INVALID_PARAM;
    }

    __HAL_RCC_PWR_CLK_ENABLE();
	HAL_PWR_EnableBkUpAccess();
	RTC->BKP1R = required_mask;

    dev->required_heartbeats = required_mask;
    dev->received_heartbeats = 0U;
    dev->refresh_count       = 0U;
    dev->initialized         = true;

    return IWDG_STATUS_OK;
}

iwdg_err_t Iwdg_SetRequiredHeartbeats(iwdg_t *dev, uint32_t required_mask) {
    if(dev == NULL) {
        return IWDG_STATUS_ERR_NULL_PTR;
    }
    if(!dev->initialized) {
        return IWDG_STATUS_ERR_NOT_INIT;
    }
    if(!IsValidTaskMask(required_mask)) {
        return IWDG_STATUS_ERR_INVALID_PARAM;
    }

    taskENTER_CRITICAL();
    dev->required_heartbeats = required_mask;
    dev->received_heartbeats &= required_mask;
    taskEXIT_CRITICAL();

    return IWDG_STATUS_OK;
}

iwdg_err_t Iwdg_EnableTask(iwdg_t *dev, uint32_t task_mask) {
    if(dev == NULL) {
        return IWDG_STATUS_ERR_NULL_PTR;
    }
    if(!dev->initialized) {
        return IWDG_STATUS_ERR_NOT_INIT;
    }
    if(!IsValidTaskMask(task_mask)) {
        return IWDG_STATUS_ERR_INVALID_PARAM;
    }

    taskENTER_CRITICAL();
    dev->required_heartbeats |= task_mask;
    taskEXIT_CRITICAL();

    return IWDG_STATUS_OK;
}

iwdg_err_t Iwdg_DisableTask(iwdg_t *dev, uint32_t task_mask) {
    if(dev == NULL) {
        return IWDG_STATUS_ERR_NULL_PTR;
    }
    if(!dev->initialized) {
        return IWDG_STATUS_ERR_NOT_INIT;
    }
    if(!IsValidTaskMask(task_mask)) {
        return IWDG_STATUS_ERR_INVALID_PARAM;
    }

    iwdg_err_t status = IWDG_STATUS_OK;

    taskENTER_CRITICAL();
    uint32_t next_required = dev->required_heartbeats & ~task_mask;
    if(next_required == 0U) {
        status = IWDG_STATUS_ERR_INVALID_PARAM;
    } else {
        dev->required_heartbeats = next_required;
        dev->received_heartbeats &= next_required;
    }
    taskEXIT_CRITICAL();

    return status;
}

iwdg_err_t Iwdg_Heartbeat(iwdg_t *dev, uint32_t task_heartbeat) {
    if(dev == NULL) {
        return IWDG_STATUS_ERR_NULL_PTR;
    }
    if(!dev->initialized) {
        return IWDG_STATUS_ERR_NOT_INIT;
    }
    if(!IsSingleBitSet(task_heartbeat) || ((task_heartbeat & ~IWDG_HEARTBEAT_ALL_TASKS) != 0U)) {
        return IWDG_STATUS_ERR_INVALID_PARAM;
    }

    iwdg_err_t status = IWDG_STATUS_OK;

    taskENTER_CRITICAL();
    if((task_heartbeat & dev->required_heartbeats) == 0U) {
        status = IWDG_STATUS_ERR_UNEXPECTED_TASK;
    } else {
        dev->received_heartbeats |= task_heartbeat;
        if((dev->received_heartbeats & dev->required_heartbeats) == dev->required_heartbeats) {
            if(HAL_IWDG_Refresh(dev->hiwdg) == HAL_OK) {
                dev->received_heartbeats = 0U;
                dev->refresh_count++;
            } else {
                status = IWDG_STATUS_ERR_REFRESH_FAILED;
            }
        }
    }
    RTC->BKP1R = dev->required_heartbeats & ~dev->received_heartbeats; // store pending tasks in backup register
    taskEXIT_CRITICAL();

    return status;
}

iwdg_err_t Iwdg_GetPendingTasks(const iwdg_t *dev, uint32_t *pending_mask) {
    if((dev == NULL) || (pending_mask == NULL)) {
        return IWDG_STATUS_ERR_NULL_PTR;
    }
    if(!dev->initialized) {
        return IWDG_STATUS_ERR_NOT_INIT;
    }

    taskENTER_CRITICAL();
    *pending_mask = dev->required_heartbeats & ~dev->received_heartbeats;
    taskEXIT_CRITICAL();

    return IWDG_STATUS_OK;
}

bool Iwdg_WasResetByWatchdog(bool clear_flags) {
    bool was_iwdg = (__HAL_RCC_GET_FLAG(RCC_FLAG_IWDGRST) != RESET);

    if(clear_flags) {
        __HAL_RCC_CLEAR_RESET_FLAGS();
    }

    return was_iwdg;
}
