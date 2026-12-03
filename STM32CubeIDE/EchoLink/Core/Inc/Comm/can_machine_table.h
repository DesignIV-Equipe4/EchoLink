#ifndef INC_COMM_CAN_MACHINE_TABLE_H_
#define INC_COMM_CAN_MACHINE_TABLE_H_

#include <stdbool.h>

// base only: answers RPDO3 machine table commands with TPDO4
// NOTE: call after MachineTable_Init, before CanApp_Start
bool CanMachineTable_Init(void);

#endif /* INC_COMM_CAN_MACHINE_TABLE_H_ */
