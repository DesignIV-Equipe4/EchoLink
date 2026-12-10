#include "Systems/machine_table.h"
#include "Systems/hw_crc.h"
#include "FreeRTOS.h"
#include "task.h"
#include "stm32l4xx_hal.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

#define MT_MAGIC 0x4D54424CUL // "MTBL"

// last flash page, reserved in STM32L433CCTX_FLASH.ld
extern const uint8_t _machine_table_start[];

// flash image, programmed as double-words
typedef struct {
    uint32_t magic;
    uint32_t ids[CAN_TABLE_SIZE]; // ids[i] = machine id of local id i + 1
    uint32_t crc;                 // over magic + ids
} mt_image_t;

_Static_assert(sizeof(mt_image_t) % 8U == 0U, "flash image must be whole double-words");
_Static_assert(sizeof(mt_image_t) <= FLASH_PAGE_SIZE, "flash image larger than a page");

// written only by the CAN task, read by the LoRa task too
static uint32_t ids[CAN_TABLE_SIZE];

static uint32_t image_crc(const mt_image_t *img) {
    return HwCrc_Calculate(img, offsetof(mt_image_t, crc));
}

// erases the page and writes the table, about 22 ms with the CPU stalled
static bool flash_save(const uint32_t new_ids[CAN_TABLE_SIZE]) {
    mt_image_t img = {.magic = MT_MAGIC};
    memcpy(img.ids, new_ids, sizeof(img.ids));
    img.crc = image_crc(&img);

    uint32_t addr = (uint32_t)_machine_table_start;
    FLASH_EraseInitTypeDef erase = {
        .TypeErase = FLASH_TYPEERASE_PAGES,
        .Banks     = FLASH_BANK_1,
        .Page      = (addr - FLASH_BASE) / FLASH_PAGE_SIZE,
        .NbPages   = 1U,
    };
    uint32_t page_error = 0U;

    HAL_FLASH_Unlock();
    // stale error flags make the next operation fail
    __HAL_FLASH_CLEAR_FLAG(FLASH_FLAG_ALL_ERRORS);
    bool ok = HAL_FLASHEx_Erase(&erase, &page_error) == HAL_OK;
    for(size_t off = 0; ok && off < sizeof(img); off += 8U) {
        uint64_t dw;
        memcpy(&dw, (const uint8_t *)&img + off, sizeof(dw));
        ok = HAL_FLASH_Program(FLASH_TYPEPROGRAM_DOUBLEWORD, addr + off, dw) == HAL_OK;
    }
    HAL_FLASH_Lock();

    return ok && memcmp(_machine_table_start, &img, sizeof(img)) == 0;
}

static void commit(const uint32_t new_ids[CAN_TABLE_SIZE]) {
    taskENTER_CRITICAL();
    memcpy(ids, new_ids, sizeof(ids));
    taskEXIT_CRITICAL();
}

void MachineTable_Init(void) {
    mt_image_t img;
    memcpy(&img, _machine_table_start, sizeof(img));

    if(img.magic == MT_MAGIC && img.crc == image_crc(&img)) {
        memcpy(ids, img.ids, sizeof(ids));
    } else {
        // blank (first boot) or corrupt: start empty, saved on first change
        memset(ids, 0, sizeof(ids));
        printf("[INFO] machine table empty\r\n");
    }

    for(uint8_t i = 0; i < CAN_TABLE_SIZE; i++) {
        if(ids[i] != 0U) {
            printf("[INFO] machine table #%u = %lu\r\n", (unsigned int)(i + 1U), (unsigned long)ids[i]);
        }
    }
}

uint32_t MachineTable_GetMachineId(uint8_t local_id) {
    if(local_id == 0U || local_id > CAN_TABLE_SIZE) {
        return 0U;
    }
    return ids[local_id - 1U];
}

uint8_t MachineTable_GetLocalId(uint32_t machine_id) {
    if(machine_id == 0U) {
        return 0U;
    }
    for(uint8_t i = 0; i < CAN_TABLE_SIZE; i++) {
        if(ids[i] == machine_id) {
            return (uint8_t)(i + 1U);
        }
    }
    return 0U;
}

uint8_t MachineTable_GetCanId(uint32_t node_id) {
    if(node_id == 0U) {
        return 0U;
    }
    uint8_t local = MachineTable_GetLocalId(node_id);
    return (local != 0U) ? local : 0xFFU;
}

echolink_can_tbl_status_t MachineTable_Set(uint8_t local_id, uint32_t machine_id, uint8_t *moved_from) {
    if(moved_from != NULL) {
        *moved_from = 0U;
    }
    if(local_id == 0U || local_id > CAN_TABLE_SIZE) {
        return CAN_TBL_INVALID_ID;
    }

    uint32_t new_ids[CAN_TABLE_SIZE];
    memcpy(new_ids, ids, sizeof(new_ids));

    // one slot per machine: take it from the slot holding it
    uint8_t other = MachineTable_GetLocalId(machine_id);
    if(other != 0U && other != local_id) {
        new_ids[other - 1U] = 0U;
    } else {
        other = 0U;
    }
    new_ids[local_id - 1U] = machine_id;

    if(memcmp(new_ids, ids, sizeof(ids)) == 0) {
        return CAN_TBL_OK; // no change, spare the flash
    }
    // RAM only changes once flash has it
    if(!flash_save(new_ids)) {
        return CAN_TBL_FLASH_ERR;
    }
    commit(new_ids);

    if(moved_from != NULL) {
        *moved_from = other;
    }
    return CAN_TBL_OK;
}

echolink_can_tbl_status_t MachineTable_Clear(void) {
    uint32_t new_ids[CAN_TABLE_SIZE] = {0};
    if(memcmp(new_ids, ids, sizeof(ids)) == 0) {
        return CAN_TBL_OK;
    }
    if(!flash_save(new_ids)) {
        return CAN_TBL_FLASH_ERR;
    }
    commit(new_ids);
    return CAN_TBL_OK;
}
