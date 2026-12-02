/*
 * base_rtc.h
 *
 *  Created on: 2 déc. 2026
 *      Author: gagno
 */

#ifndef INC_SYSTEMS_BASE_RTC_H_
#define INC_SYSTEMS_BASE_RTC_H_


#include <stdbool.h>
#include <stdint.h>

bool BaseRtc_Init(void);

uint32_t BaseRtc_GetEpoch(void);
bool BaseRtc_SetEpoch(uint32_t unix_epoch);


#endif /* INC_SYSTEMS_BASE_RTC_H_ */
