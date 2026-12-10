#pragma once

#include <stddef.h>
#include <stdint.h>

#include "node.h"

// concrete implementations by firmware

uint32_t fw_machine_id(void);                      // saved / from HAL
int fw_is_base_station(void);                      // role switch on the board
uint32_t fw_millis(void);                          //
uint32_t fw_random(void);                          // hardware RNG
int fw_radio_send(const uint8_t *buf, size_t len); // 1 = accepted, 0 = busy
uint32_t fw_crc32(const uint8_t *buf, size_t len); // hardware CRC
void fw_key_start(void);                           //
void fw_key_on(void);                              //
void fw_key_off(void);                             //
uint16_t fw_engine_rpm(void);    // RPM_UNKNOWN if no recent reading
battery_info_t fw_battery(void); // soc BATTERY_SOC_UNKNOWN if no recent reading
void fw_horn(int on);            // horn relay gpio
void fw_beacon(int on);          // rotating light relay gpio
// machine's reported error changed, code 0 = cleared
void fw_on_error(uint32_t node_id, uint32_t ack_id, uint16_t code,
                 uint16_t detail);

// provided by library

platform_t platform_fw(void);
// read role gpio (base, machine) and init node
int node_init_fw(node_t *node, const node_config_t *cfg);
// call from rx interrupt; copies frame if none pending
void platform_fw_rx_isr(const uint8_t *buf, size_t len);
// call from the main loop: handles current frame, ticks the node
void platform_fw_poll(node_t *node);
