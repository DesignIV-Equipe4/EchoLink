/*
 * CAN service for the machine table: RPDO3 command -> TPDO4 replies
 */

#include "Comm/can_machine_table.h"

#include <stdio.h>
#include <string.h>

#include "Comm/can_app.h"
#include "Protocols/echolink_can_protocol.h"
#include "Systems/machine_table.h"

// reply with the slot's current content
static void send_slot(uint8_t cmd, uint8_t status, uint8_t local_id) {
  can_tpdo4_table_entry_t reply = {
      .cmd = cmd,
      .status = status,
      .local_id = local_id,
      .machine_id = MachineTable_GetMachineId(local_id),
  };
  // full TX queue: reply lost, EchoNexus times out and reports it
  (void)CanApp_SendPdo(CANOPEN_TPDO4_BASE, &reply, sizeof(reply));
}

static void handle_cmd(const can_app_frame_t *frame) {
  if (frame->dlc != sizeof(can_rpdo3_table_cmd_t)) {
    return;
  }
  can_rpdo3_table_cmd_t c;
  memcpy(&c, frame->data, sizeof(c));

  uint8_t moved_from = 0U;
  echolink_can_tbl_status_t status;

  switch (c.cmd) {
  case CAN_TBL_SET:
    status = MachineTable_Set(c.local_id, c.machine_id, &moved_from);
    printf("[CAN] table SET #%u = %lu status=%u", (unsigned int)c.local_id,
           (unsigned long)c.machine_id, (unsigned int)status);
    if (moved_from != 0U) {
      printf(" (moved from #%u)", (unsigned int)moved_from);
    }
    printf("\r\n");
    break;
  case CAN_TBL_DELETE:
    status = MachineTable_Set(c.local_id, 0U, NULL);
    printf("[CAN] table DELETE #%u status=%u\r\n", (unsigned int)c.local_id,
           (unsigned int)status);
    break;
  case CAN_TBL_CLEAR:
    status = MachineTable_Clear();
    printf("[CAN] table CLEAR status=%u\r\n", (unsigned int)status);
    send_slot(c.cmd, status, 0U);
    return;
  case CAN_TBL_READ:
    printf("[CAN] table READ\r\n");
    for (uint8_t id = 1U; id <= CAN_TABLE_SIZE; id++) {
      send_slot(c.cmd, CAN_TBL_OK, id);
    }
    return;
  default:
    send_slot(c.cmd, CAN_TBL_INVALID_CMD, c.local_id);
    return;
  }

  send_slot(c.cmd, status, c.local_id);
  // SET took the machine from another slot: that slot is now empty
  if (moved_from != 0U) {
    send_slot(c.cmd, CAN_TBL_OK, moved_from);
  }
}

bool CanMachineTable_Init(void) {
  return CanApp_RegisterRxHandler(false, CanApp_NodeCobId(CANOPEN_RPDO3_BASE),
                                  0x7FFU, handle_cmd);
}
