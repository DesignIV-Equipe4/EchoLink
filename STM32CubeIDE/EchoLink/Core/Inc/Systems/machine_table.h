#ifndef INC_SYSTEMS_MACHINE_TABLE_H_
#define INC_SYSTEMS_MACHINE_TABLE_H_

#include "Protocols/echolink_can_protocol.h"
#include <stdint.h>

/*
 * Base only: local id (1..CAN_TABLE_SIZE) <-> 32-bit LoRa machine id.
 * Kept in RAM, saved whole to the last flash page on every change.
 * Machine id 0 = empty slot.
 */

// loads the table from flash, empty if the page is blank or corrupt
// NOTE: call before the LoRa and CAN tasks start
void MachineTable_Init(void);

// 0 if local_id is empty or not in 1..CAN_TABLE_SIZE
uint32_t MachineTable_GetMachineId(uint8_t local_id);

// 0 if machine_id is not paired
uint8_t MachineTable_GetLocalId(uint32_t machine_id);

// LoRa node id -> CAN-side id: 0 = base (node id 0), 1..16 = paired, 0xFF = not in the table
uint8_t MachineTable_GetCanId(uint32_t node_id);

// pairs local_id with machine_id (0 = delete), removing machine_id from any other slot
// *moved_from: that other slot's local id, 0 if none (may be NULL)
echolink_can_tbl_status_t MachineTable_Set(uint8_t local_id, uint32_t machine_id, uint8_t *moved_from);

echolink_can_tbl_status_t MachineTable_Clear(void);

#endif /* INC_SYSTEMS_MACHINE_TABLE_H_ */
