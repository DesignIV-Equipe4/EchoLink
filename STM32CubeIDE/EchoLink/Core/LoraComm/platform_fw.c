#include "platform_fw.h"

#include <string.h>

static uint32_t my_id(void *ctx) {
  (void)ctx;
  return fw_machine_id();
}
static uint32_t now_ms(void *ctx) {
  (void)ctx;
  return fw_millis();
}
static uint32_t rand_u32(void *ctx) {
  (void)ctx;
  return fw_random();
}
static int radio_send(void *ctx, const uint8_t *buf, size_t len) {
  (void)ctx;
  return fw_radio_send(buf, len);
}
static uint32_t crc32(void *ctx, const uint8_t *buf, size_t len) {
  (void)ctx;
  return fw_crc32(buf, len);
}
static void key_start(void *ctx) {
  (void)ctx;
  fw_key_start();
}
static void key_on(void *ctx) {
  (void)ctx;
  fw_key_on();
}
static void key_off(void *ctx) {
  (void)ctx;
  fw_key_off();
}
static uint16_t engine_rpm(void *ctx) {
  (void)ctx;
  return fw_engine_rpm();
}
static battery_info_t battery(void *ctx) {
  (void)ctx;
  return fw_battery();
}
static void horn(void *ctx, int on) {
  (void)ctx;
  fw_horn(on);
}
static void beacon(void *ctx, int on) {
  (void)ctx;
  fw_beacon(on);
}
static void on_error(void *ctx, uint32_t node_id, uint32_t ack_id,
                     uint16_t code, uint16_t detail) {
  (void)ctx;
  fw_on_error(node_id, ack_id, code, detail);
}

platform_t platform_fw(void) {
  return (platform_t){
      .ctx = NULL,
      .my_id = my_id,
      .now_ms = now_ms,
      .rand_u32 = rand_u32,
      .radio_send = radio_send,
      .crc32 = crc32,
      .key_start = key_start,
      .key_on = key_on,
      .key_off = key_off,
      .engine_rpm = engine_rpm,
      .battery = battery,
      .horn = horn,
      .beacon = beacon,
      .on_error = on_error,
  };
}

int node_init_fw(node_t *node, const node_config_t *cfg) {
  node_role_t role = fw_is_base_station() ? ROLE_BASE : ROLE_MACHINE;
  return node_init(node, role, cfg, platform_fw());
}

// NOTE: could switch to a queue / ring buffer if loop can't keep up
static uint8_t rx_buf[PACKET_MAX_SIZE];
static volatile size_t rx_len; // 0 = empty, written last by ISR

// barrier (read / write), single core
#define COMPILER_BARRIER() __asm__ volatile("" ::: "memory")

void platform_fw_rx_isr(const uint8_t *buf, size_t len) {
  if (rx_len != 0 || len == 0 || len > sizeof(rx_buf)) {
    return;
  }
  memcpy(rx_buf, buf, len);
  COMPILER_BARRIER();
  rx_len = len;
}

void platform_fw_poll(node_t *node) {
  size_t len = rx_len;
  if (len != 0) {
    uint8_t frame[PACKET_MAX_SIZE];
    COMPILER_BARRIER();
    memcpy(frame, rx_buf, len);
    COMPILER_BARRIER();
    rx_len = 0;
    node_on_receive(node, frame, len);
  }
  node_tick(node);
}
