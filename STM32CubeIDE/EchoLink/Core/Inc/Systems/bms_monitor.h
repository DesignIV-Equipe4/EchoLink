#ifndef INC_SYSTEMS_BMS_MONITOR_H_
#define INC_SYSTEMS_BMS_MONITOR_H_

#include "Drivers/bms.h"

// machine: creates the task polling the BMS and reporting its errors
// NOTE: call after BMS_Init and LoraApp_Start, before osKernelStart
void BmsMonitor_Start(bms_t *bms);

#endif /* INC_SYSTEMS_BMS_MONITOR_H_ */
