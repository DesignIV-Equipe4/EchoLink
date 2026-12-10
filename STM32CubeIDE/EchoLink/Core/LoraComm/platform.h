#pragma once

#include <stddef.h>
#include <stdint.h>

#include "protocol.h"

// Everything the node logic needs from the outside world.
// NOTE: assumed it is ok for relays to be repeatedly assigned the same value
typedef struct {
  void *ctx;
  uint32_t (*my_id)(void *ctx);    // machine id
  uint32_t (*now_ms)(void *ctx);   // monotonic + may wrap
  uint32_t (*rand_u32)(void *ctx); // forwarding jitter + initial packet id
  // returns 1 if the frame was accepted, 0 if busy and retried later
  int (*radio_send)(void *ctx, const uint8_t *buf, size_t len);
  uint32_t (*crc32)(void *ctx, const uint8_t *buf, size_t len); // frame check
  // key positions; all non-blocking
  void (*key_start)(void *ctx);         // START relay on, ON relay off
  void (*key_on)(void *ctx);            // ON relay on, START relay off
  void (*key_off)(void *ctx);           // both relays off
  uint16_t (*engine_rpm)(void *ctx);    // 0 = not turning, RPM_UNKNOWN = stale
  battery_info_t (*battery)(void *ctx); // non-blocking, last known reading
  void (*horn)(void *ctx, int on);
  void (*beacon)(void *ctx, int on); // rotating light
  void (*on_error)(void *ctx, uint32_t node_id, uint32_t ack_id, uint16_t code,
                   uint16_t detail); // error context, code 0 => cleared
} platform_t;
