#ifndef INC_SYSTEMS_HW_CRC_H_
#define INC_SYSTEMS_HW_CRC_H_

#include <stddef.h>
#include <stdint.h>

// CRC peripheral (hcrc, CubeMX config: CRC-32 poly 0x04C11DB7, init 0xFFFFFFFF,
// no reflection, no final xor), safe to call from any task
// NOTE: not from ISRs
uint32_t HwCrc_Calculate(const void *buf, size_t len);

#endif /* INC_SYSTEMS_HW_CRC_H_ */
