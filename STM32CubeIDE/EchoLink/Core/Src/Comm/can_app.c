#include "Comm/can_app.h"
#include "Drivers/isow1044.h"
#include "Systems/error_log.h"
#include "Systems/iwdg.h"
#include "Systems/machine_table.h"
#include "cmsis_os2.h"
#include <stdio.h>
#include <string.h>

#define TELEMETRY_PERIOD_MS     100U
#define CAN_RX_QUEUE_DEPTH      16U
#define CAN_TX_QUEUE_DEPTH      24U
#define CAN_TX_MAILBOX_RETRY_MS 5U

#define CAN_FLAG_RX             (1U << 0U)
#define CAN_FLAG_TX             (1U << 1U)

extern isow1044_t isow1044_dev;
extern iwdg_t iwdg_dev;


typedef struct {
    CAN_RxHeaderTypeDef header;
    uint8_t             data[8];
} can_rx_frame_t;

typedef struct {
    uint32_t id;
    bool     extended;
    uint8_t  length;
    uint8_t  data[8];
} can_tx_frame_t;

typedef struct {
    bool                 extended;
    uint32_t             match;
    uint32_t             mask;
    can_app_rx_handler_t handler;
} can_rx_route_t;

static osThreadId_t       can_task_handle = NULL;
static osMessageQueueId_t can_rx_queue    = NULL;
static osMessageQueueId_t can_tx_queue    = NULL;

static can_app_rpdo1_cb_t     rpdo1_cb     = NULL;
static can_app_telemetry_cb_t telemetry_cb = NULL;

// false: no transceiver / bus, CAN stays off and sends fail
static bool can_ready = false;
static bool can_is_base = false; // role given in HELLO_ACK

static can_rx_route_t rx_routes[CAN_APP_MAX_RX_HANDLERS];
static uint8_t        rx_route_count = 0U;

static const osThreadAttr_t can_task_attr = {
    .name       = "canTask",
    .stack_size = 256U * 4U,
    .priority   = (osPriority_t)osPriorityAboveNormal,
};


uint32_t CanApp_NodeCobId(uint32_t base_cob_id) {
    return base_cob_id + (uint32_t)isow1044_dev.local_node_id;
}

bool CanApp_Send(uint32_t id, bool extended, const void *payload, uint8_t length) {
    if((can_tx_queue == NULL) || (payload == NULL) || (length > 8U)) {
        return false;
    }

    can_tx_frame_t frame = {0};
    frame.id       = id;
    frame.extended = extended;
    frame.length   = length;
    memcpy(frame.data, payload, length);

    if(osMessageQueuePut(can_tx_queue, &frame, 0U, 0U) != osOK) {
        return false;
    }

    if(can_task_handle != NULL) {
        osThreadFlagsSet(can_task_handle, CAN_FLAG_TX);
    }

    return true;
}

bool CanApp_SendPdo(uint32_t base_cob_id, const void *payload, uint8_t length) {
    return CanApp_Send(CanApp_NodeCobId(base_cob_id), false, payload, length);
}

static void CanApp_ErrorLogSink(const err_log_entry_t *entry) {
    if(entry == NULL) {
        return;
    }

    // 32-bit LoRa id -> local id 1..16 (0 = base, 0xFF = not in the table)
    uint8_t source = 0U;
    if(entry->source_node_id != 0U) {
        source = MachineTable_GetLocalId(entry->source_node_id);
        if(source == 0U) {
            source = 0xFFU;
        }
    }

    can_emcy_log_t emcy = {
        .error_code     = entry->code,
        .source_node_id = source,
        .detail_lo      = (uint8_t)(entry->detail & 0xFFU),
        .rtc_epoch      = entry->rtc_epoch,
    };

    (void)CanApp_SendEmcy(&emcy);
}

static void CanApp_ProcessRxFrame(const can_rx_frame_t *rx) {
    if(rx->header.RTR != CAN_RTR_DATA) {
        return;
    }

    can_app_frame_t frame = {
        .extended = (rx->header.IDE == CAN_ID_EXT),
        .dlc      = (uint8_t)((rx->header.DLC > 8U) ? 8U : rx->header.DLC),
    };
    frame.id = frame.extended ? rx->header.ExtId : rx->header.StdId;
    memcpy(frame.data, rx->data, sizeof(frame.data));

    for(uint8_t i = 0U; i < rx_route_count; i++) {
        const can_rx_route_t *r = &rx_routes[i];
        if((r->extended == frame.extended) && ((frame.id & r->mask) == (r->match & r->mask))) {
            r->handler(&frame);
        }
    }
}

bool CanApp_RegisterRxHandler(bool extended, uint32_t match, uint32_t mask, can_app_rx_handler_t handler) {
    if((handler == NULL) || (rx_route_count >= CAN_APP_MAX_RX_HANDLERS)) {
        return false;
    }
    rx_routes[rx_route_count++] = (can_rx_route_t){
        .extended = extended,
        .match    = match,
        .mask     = mask,
        .handler  = handler,
    };
    return true;
}

static void CanApp_HandleRpdo1(const can_app_frame_t *frame) {
    if((rpdo1_cb != NULL) && (frame->dlc == sizeof(can_rpdo1_cmd_t))) {
        can_rpdo1_cmd_t cmd;
        memcpy(&cmd, frame->data, sizeof(cmd));
        rpdo1_cb(&cmd);
    }
}

// EchoNexus opens its port with HELLO and closes it again without HELLO_ACK
static void CanApp_HandleHello(const can_app_frame_t *frame) {
    if(frame->dlc != sizeof(can_hello_t)) {
        return;
    }
    can_hello_t req;
    memcpy(&req, frame->data, sizeof(req));

    can_hello_ack_t ack = {
        .nonce     = req.nonce,
        .ver_major = CAN_PROTOCOL_VERSION_MAJOR,
        .ver_minor = CAN_PROTOCOL_VERSION_MINOR,
        .ver_patch = CAN_PROTOCOL_VERSION_PATCH,
        .role      = can_is_base ? CAN_HELLO_ROLE_BASE : CAN_HELLO_ROLE_MACHINE,
    };
    (void)CanApp_SendPdo(CANOPEN_HELLO_ACK_BASE, &ack, (uint8_t)sizeof(ack));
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
            (void)ISOW1044_SendFrame(&isow1044_dev, tx_frame.id, tx_frame.extended, tx_frame.data, tx_frame.length);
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
        // watchdog heartbeat: CAN task is alive
        (void)Iwdg_Heartbeat(&iwdg_dev, IWDG_HEARTBEAT_CAN_TASK);
    }
}


uint8_t CanApp_Init(bool is_base) {
    isow1044_error_t err = ISOW1044_Init(&isow1044_dev);
    if(err != ISOW1044_OK) {
        // board runs without CAN - ONLY TEST
        can_ready = false;
        printf("[WARN] CAN init failed (err=%u), running without CAN\r\n", (unsigned int)err);
        ErrLog_PushLocal(ERR_FROM_CAN_HW(err), 0U, 0U);

        return (uint8_t)err;
    }

    can_ready   = true;
    can_is_base = is_base;
    if(is_base) {
        ErrLog_RegisterSink(CanApp_ErrorLogSink);
    }

    return ISOW1044_OK;
}

bool CanApp_IsReady(void) {
    return can_ready;
}

bool CanApp_Start(void) {
    if(!can_ready) {
        return true; // nothing to run, queues stay NULL so sends return false
    }

    can_rx_queue = osMessageQueueNew(CAN_RX_QUEUE_DEPTH, sizeof(can_rx_frame_t), NULL);
    can_tx_queue = osMessageQueueNew(CAN_TX_QUEUE_DEPTH, sizeof(can_tx_frame_t), NULL);
    if((can_rx_queue == NULL) || (can_tx_queue == NULL)) {
        return false;
    }
    // base and machine both answer, so EchoNexus can connect to either
    if(!CanApp_RegisterRxHandler(false, CanApp_NodeCobId(CANOPEN_HELLO_BASE), 0x7FFU, CanApp_HandleHello)) {
        return false;
    }
    can_task_handle = osThreadNew(CanApp_Task, NULL, &can_task_attr);

    return (can_task_handle != NULL);
}

// route added on the first registration only
void CanApp_RegisterRpdo1Cb(can_app_rpdo1_cb_t cb) {
    if(rpdo1_cb == NULL) {
        (void)CanApp_RegisterRxHandler(false, CanApp_NodeCobId(CANOPEN_RPDO1_BASE), 0x7FFU, CanApp_HandleRpdo1);
    }
    rpdo1_cb = cb;
}

void CanApp_RegisterTelemetryCb(can_app_telemetry_cb_t cb) {
    telemetry_cb = cb;
}

bool CanApp_SendTpdo1(const can_tpdo1_state_t *data) {
    return CanApp_SendPdo(CANOPEN_TPDO1_BASE, data, (uint8_t)sizeof(*data));
}

bool CanApp_SendTpdo2(const can_tpdo2_lora_debug_t *data) {
    return CanApp_SendPdo(CANOPEN_TPDO2_BASE, data, (uint8_t)sizeof(*data));
}

bool CanApp_SendTpdo3(const can_tpdo3_base_info_t *data) {
    return CanApp_SendPdo(CANOPEN_TPDO3_BASE, data, (uint8_t)sizeof(*data));
}

bool CanApp_SendEmcy(const can_emcy_log_t *data) {
    return CanApp_SendPdo(CANOPEN_EMCY_BASE, data, (uint8_t)sizeof(*data));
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
