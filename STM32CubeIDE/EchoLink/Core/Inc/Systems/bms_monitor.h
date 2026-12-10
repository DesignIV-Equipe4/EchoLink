#ifndef INC_SYSTEMS_BMS_MONITOR_H_
#define INC_SYSTEMS_BMS_MONITOR_H_

#include "../LoraComm/protocol.h"
#include "Drivers/bms.h"

// machine: creates the task polling the BMS and reporting its errors
// NOTE: call after BMS_Init and LoraApp_Start, before osKernelStart
void BmsMonitor_Start(bms_t *bms);

// last reading, callable from any task
// soc is BATTERY_SOC_UNKNOWN before the first one and when the BMS is lost
battery_info_t BmsMonitor_GetBattery(void);

#endif /* INC_SYSTEMS_BMS_MONITOR_H_ */
