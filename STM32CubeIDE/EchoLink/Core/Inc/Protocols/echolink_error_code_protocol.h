#ifndef INC_PROTOCOLS_ECHOLINK_ERROR_CODE_PROTOCOL_H_
#define INC_PROTOCOLS_ECHOLINK_ERROR_CODE_PROTOCOL_H_


#include <stdint.h>

typedef uint16_t err_code_t;

#define ERR_NONE 0x0000U

// Modules (bits 15..12)
typedef enum {
	ERR_MOD_OK = 0x0U,
    ERR_MOD_SYS,
    ERR_MOD_RADIO,
    ERR_MOD_CAN,
    ERR_MOD_BMS,
    ERR_MOD_MESH,
    ERR_MOD_ENGINE,
	ERR_MOD_MAX
} err_module_t;

// Severity (bits 11..10)
typedef enum {
    ERR_SEV_INFO = 0x0U,
    ERR_SEV_WARN,
    ERR_SEV_ERROR,
    ERR_SEV_FATAL,
	ERR_SEV_MAX
} err_severity_t;

// Domain (bit 9)
#define ERR_DOM_SW 0U // Software
#define ERR_DOM_HW 1U // Hardware

/*
 * bit 8: reserved
 * bit 7..0: Code
 */

#define ERR_MAKE(mod, sev, dom, reason)                                \
    ((err_code_t)((((uint16_t)(mod) & 0x0FU) << 12U) |                 \
                  (((uint16_t)(sev) & 0x03U) << 10U) |                 \
                  (((uint16_t)(dom) & 0x01U) << 9U)  |                 \
                  ((uint16_t)(reason) & 0xFFU)))

#define ERR_GET_MOD(c)    (((c) >> 12U) & 0x0FU)
#define ERR_GET_SEV(c)    (((c) >> 10U) & 0x03U)
#define ERR_IS_HW(c)      ((((c) >> 9U) & 0x01U) != 0U)
#define ERR_GET_REASON(c) ((c) & 0xFFU)

// Motor errors / command (lora_app.c, from machine reports)
#define ERR_ENG_RPM_UNKNOWN_SETTLE  ERR_MAKE(ERR_MOD_ENGINE, ERR_SEV_ERROR, ERR_DOM_HW, 0x01U)
#define ERR_ENG_START_MAX_ROUNDS    ERR_MAKE(ERR_MOD_ENGINE, ERR_SEV_ERROR, ERR_DOM_HW, 0x02U) // base, detail = start_fail_t
#define ERR_ENG_STOP_TIMEOUT        ERR_MAKE(ERR_MOD_ENGINE, ERR_SEV_ERROR, ERR_DOM_HW, 0x03U) // base
#define ERR_ENG_START_REFUSED_TURN  ERR_MAKE(ERR_MOD_ENGINE, ERR_SEV_WARN,  ERR_DOM_SW, 0x04U) // base, START acked as refused
#define ERR_ENG_STALLED             ERR_MAKE(ERR_MOD_ENGINE, ERR_SEV_WARN,  ERR_DOM_HW, 0x05U) // base, detail 1 = J1939 lost, 0 = stalled

// IWDG errors
#define ERR_SYS_IWDG_HEARTBEAT_RESET ERR_MAKE(ERR_MOD_SYS, ERR_SEV_ERROR, ERR_DOM_SW, 0x01U)

// Mesh errors / protocol (node.c)
#define ERR_MESH_ACK_TIMEOUT        ERR_MAKE(ERR_MOD_MESH,   ERR_SEV_ERROR, ERR_DOM_SW, 0x01U)
#define ERR_MESH_TX_QUEUE_FULL      ERR_MAKE(ERR_MOD_MESH,   ERR_SEV_WARN,  ERR_DOM_SW, 0x02U)
#define ERR_MESH_CRC_OR_DECODE      ERR_MAKE(ERR_MOD_MESH,   ERR_SEV_WARN,  ERR_DOM_SW, 0x03U)
#define ERR_MESH_TABLE_FULL         ERR_MAKE(ERR_MOD_MESH,   ERR_SEV_ERROR, ERR_DOM_SW, 0x04U)
#define ERR_MESH_CMD_REFUSED        ERR_MAKE(ERR_MOD_MESH,   ERR_SEV_WARN,  ERR_DOM_SW, 0x05U) // detail = cmd_result_t

// Module errors
#define ERR_FROM_RADIO_HW(r_err)    ERR_MAKE(ERR_MOD_RADIO,  ERR_SEV_ERROR, ERR_DOM_HW, (r_err))
#define ERR_FROM_BMS_HW(b_err)      ERR_MAKE(ERR_MOD_BMS,    ERR_SEV_ERROR, ERR_DOM_HW, (b_err))
#define ERR_FROM_CAN_HW(c_err)      ERR_MAKE(ERR_MOD_CAN,    ERR_SEV_ERROR, ERR_DOM_HW, (c_err))

// Internal BMS fault error
#define ERR_BMS_INTERNAL_FAULT      ERR_MAKE(ERR_MOD_BMS,   ERR_SEV_ERROR, ERR_DOM_HW, 0xF0U)


#endif /* INC_PROTOCOLS_ECHOLINK_ERROR_CODE_PROTOCOL_H_ */
