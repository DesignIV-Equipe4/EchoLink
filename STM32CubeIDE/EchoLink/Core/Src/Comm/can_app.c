/*
 * can_app.c
 *
 *  Created on: 3 déc. 2026
 *      Author: gagno
 */


#include "Comm/can_app.h"
#include "Drivers/isow1044.h"
#include "Systems/error_log.h"
#include "cmsis_os2.h"
#include <string.h>

#define TELEMETRY_PERIOD_MS     100U
#define CAN_RX_QUEUE_DEPTH      16U
#define CAN_TX_QUEUE_DEPTH      24U
#define CAN_TX_MAILBOX_RETRY_MS 5U

#define CAN_FLAG_RX             (1U << 0U)
#define CAN_FLAG_TX             (1U << 1U)

extern isow1044_t isow1044_dev;

typedef struct {
    CAN_RxHeaderTypeDef header;
    uint8_t             data[8];
} can_rx_frame_t;

typedef struct {
    uint32_t std_id;
    uint8_t  length;
    uint8_t  data[8];
} can_tx_frame_t;

static osThreadId_t       can_task_handle = NULL;
static osMessageQueueId_t can_rx_queue    = NULL;
static osMessageQueueId_t can_tx_queue    = NULL;

static can_app_rpdo1_cb_t     rpdo1_cb     = NULL;
static can_app_rpdo2_cb_t     rpdo2_cb     = NULL;
static can_app_telemetry_cb_t telemetry_cb = NULL;

static const osThreadAttr_t can_task_attr = {
    .name       = "canTask",
    .stack_size = 256U * 4U,
    .priority   = (osPriority_t)osPriorityAboveNormal,
};


static bool CanApp_EnqueueTx(uint32_t base_cob_id, const void *payload, uint8_t length) {
    if((can_tx_queue == NULL) || (payload == NULL) || (length > 8U)) {
        return false;
    }

    can_tx_frame_t frame = {0};
    frame.std_id = base_cob_id + (uint32_t)isow1044_dev.local_node_id;
    frame.length = length;
    memcpy(frame.data, payload, length);

    if(osMessageQueuePut(can_tx_queue, &frame, 0U, 0U) != osOK) {
        return false;
    }

    if(can_task_handle != NULL) {
        osThreadFlagsSet(can_task_handle, CAN_FLAG_TX);
    }

    return true;
}

static void CanApp_ErrorLogSink(const err_log_entry_t *entry) {
    if(entry == NULL) {
        return;
    }

    can_emcy_log_t emcy = {
        .error_code     = entry->code,
        .source_node_id = (uint8_t)(entry->source_node_id & 0xFFU),
        .detail_lo      = (uint8_t)(entry->detail & 0xFFU),
        .rtc_epoch      = entry->rtc_epoch,
    };

    (void)CanApp_SendEmcy(&emcy);
}

static void CanApp_ProcessRxFrame(const can_rx_frame_t *frame) {
    if((frame->header.IDE != CAN_ID_STD) || (frame->header.RTR != CAN_RTR_DATA)) {
        return;
    }

    const uint32_t expected_rpdo1 = CANOPEN_RPDO1_BASE + (uint32_t)isow1044_dev.local_node_id;
    const uint32_t expected_rpdo2 = CANOPEN_RPDO2_BASE + (uint32_t)isow1044_dev.local_node_id;
    if((frame->header.StdId == expected_rpdo1) && (frame->header.DLC == sizeof(can_rpdo1_cmd_t))) {
        if(rpdo1_cb != NULL) {
            can_rpdo1_cmd_t cmd;
            memcpy(&cmd, frame->data, sizeof(cmd));
            rpdo1_cb(&cmd);
        }
    } else if((frame->header.StdId == expected_rpdo2) && (frame->header.DLC == sizeof(can_rpdo2_sim_t))) {
        if(rpdo2_cb != NULL) {
            can_rpdo2_sim_t sim;
            memcpy(&sim, frame->data, sizeof(sim));
            rpdo2_cb(&sim);
        }
    }
}

static void CanApp_DrainTxQueue(void) {
    can_tx_frame_t tx_frame;

    while(osMessageQueueGetCount(can_tx_queue) > 0U) {
        uint32_t retries = CAN_TX_MAILBOX_RETRY_MS;
        while((HAL_CAN_GetTxMailboxesFreeLevel(isow1044_dev.hcan) == 0U) && (retries > 0U)) {
            osDelay(1U);
            retries--;
        }

        if(HAL_CAN_GetTxMailboxesFreeLevel(isow1044_dev.hcan) == 0U) {
            break;
        }

        if(osMessageQueueGet(can_tx_queue, &tx_frame, NULL, 0U) == osOK) {
            (void)ISOW1044_Send(&isow1044_dev, tx_frame.std_id, tx_frame.data, tx_frame.length);
        }
    }
}

static void CanApp_Task(void *argument) {
    (void)argument;

    uint32_t next_telemetry_tick = osKernelGetTickCount() + TELEMETRY_PERIOD_MS;

    while(1) {
        uint32_t now = osKernelGetTickCount();
        int32_t diff = (int32_t)(next_telemetry_tick - now);
        uint32_t wait_ms = (diff > 0) ? (uint32_t)diff : 0U;

        if(wait_ms > 0U) {
            osThreadFlagsWait(CAN_FLAG_RX | CAN_FLAG_TX, osFlagsWaitAny, wait_ms);
        }

        can_rx_frame_t rx_frame;
        while(osMessageQueueGet(can_rx_queue, &rx_frame, NULL, 0U) == osOK) {
            CanApp_ProcessRxFrame(&rx_frame);
        }

        CanApp_DrainTxQueue();

        now = osKernelGetTickCount();
        if((int32_t)(now - next_telemetry_tick) >= 0) {
            next_telemetry_tick = now + TELEMETRY_PERIOD_MS;
            if(telemetry_cb != NULL) {
                telemetry_cb();
                CanApp_DrainTxQueue();
            }
        }
    }
}


uint8_t CanApp_Init(void) {
	if(ISOW1044_Init(&isow1044_dev) != ISOW1044_OK) {
		return ISOW1044_ERR_CAN;
	}

    ErrLog_RegisterSink(CanApp_ErrorLogSink);

    return ISOW1044_OK;
}

bool CanApp_Start(void) {
    can_rx_queue = osMessageQueueNew(CAN_RX_QUEUE_DEPTH, sizeof(can_rx_frame_t), NULL);
    can_tx_queue = osMessageQueueNew(CAN_TX_QUEUE_DEPTH, sizeof(can_tx_frame_t), NULL);
    if((can_rx_queue == NULL) || (can_tx_queue == NULL)) {
        return false;
    }
    can_task_handle = osThreadNew(CanApp_Task, NULL, &can_task_attr);

    return (can_task_handle != NULL);
}

void CanApp_RegisterRpdo1Cb(can_app_rpdo1_cb_t cb) {
    rpdo1_cb = cb;
}

void CanApp_RegisterRpdo2Cb(can_app_rpdo2_cb_t cb) {
    rpdo2_cb = cb;
}

void CanApp_RegisterTelemetryCb(can_app_telemetry_cb_t cb) {
    telemetry_cb = cb;
}

bool CanApp_SendTpdo1(const can_tpdo1_state_t *data) {
    return CanApp_EnqueueTx(CANOPEN_TPDO1_BASE, data, (uint8_t)sizeof(*data));
}

bool CanApp_SendTpdo2(const can_tpdo2_lora_debug_t *data) {
    return CanApp_EnqueueTx(CANOPEN_TPDO2_BASE, data, (uint8_t)sizeof(*data));
}

bool CanApp_SendTpdo3(const can_tpdo3_base_info_t *data) {
    return CanApp_EnqueueTx(CANOPEN_TPDO3_BASE, data, (uint8_t)sizeof(*data));
}

bool CanApp_SendEmcy(const can_emcy_log_t *data) {
    return CanApp_EnqueueTx(CANOPEN_EMCY_BASE, data, (uint8_t)sizeof(*data));
}

void HAL_CAN_RxFifo0MsgPendingCallback(CAN_HandleTypeDef *hcan) {
    if((hcan != isow1044_dev.hcan) || (can_rx_queue == NULL)) {
        return;
    }

    can_rx_frame_t rx_frame;
    bool received = false;

    while(ISOW1044_ReceiveFrame(hcan, &rx_frame.header, rx_frame.data)) {
        if(osMessageQueuePut(can_rx_queue, &rx_frame, 0U, 0U) == osOK) {
            received = true;
        }
    }

    if(received && (can_task_handle != NULL)) {
        osThreadFlagsSet(can_task_handle, CAN_FLAG_RX);
    }
}
