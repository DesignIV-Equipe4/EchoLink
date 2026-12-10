#include "protocol.h"
#include "utils.h"
#include <stddef.h>
#include <stdint.h>

size_t packet_encode(const packet_t *packet, uint8_t *buffer, size_t capacity) {
  size_t offset = 0;

  if (capacity < PACKET_MAX_SIZE) {
    return 0;
  }

  // header
  write_u32_le(buffer, &offset, packet->header.source);
  write_u32_le(buffer, &offset, packet->header.dest);
  write_u32_le(buffer, &offset, packet->header.id);
  write_u8(buffer, &offset, packet->header.ttl);

  // payload
  write_u8(buffer, &offset, packet->payload.kind);

  switch (packet->payload.kind) {
  case PAYLOAD_START:
  case PAYLOAD_STOP:
    break;
  case PAYLOAD_REPORT:
    write_u32_le(buffer, &offset, packet->payload.value.report.ack_id);
    write_u8(buffer, &offset, packet->payload.value.report.result);
    write_u8(buffer, &offset, packet->payload.value.report.state);
    write_u8(buffer, &offset, packet->payload.value.report.phase);
    write_u8(buffer, &offset, packet->payload.value.report.attempt);
    write_u8(buffer, &offset, packet->payload.value.report.fail);
    write_u16_le(buffer, &offset, packet->payload.value.report.rpm);
    write_u16_le(buffer, &offset, packet->payload.value.report.error_code);
    write_u16_le(buffer, &offset, packet->payload.value.report.error_detail);
    write_u8(buffer, &offset, packet->payload.value.report.battery.soc);
    write_u16_le(buffer, &offset, packet->payload.value.report.battery.voltage);
    write_u16_le(buffer, &offset,
                 (uint16_t)packet->payload.value.report.battery.current);
    break;
  default:
    return 0;
  }

  return offset;
}

int packet_decode(const uint8_t *buffer, size_t buf_len, packet_t *packet) {
  size_t offset = 0;
  uint8_t kind;

  // header
  if (!read_u32_le(buffer, buf_len, &offset, &packet->header.source) ||
      !read_u32_le(buffer, buf_len, &offset, &packet->header.dest) ||
      !read_u32_le(buffer, buf_len, &offset, &packet->header.id) ||
      !read_u8(buffer, buf_len, &offset, &packet->header.ttl)) {
    return 0;
  }

  // payload
  if (!read_u8(buffer, buf_len, &offset, &kind)) {
    return 0;
  }
  packet->payload.kind = (payload_kind_t)kind;

  switch (kind) {
  case PAYLOAD_START:
  case PAYLOAD_STOP:
    break;
  case PAYLOAD_REPORT: {
    report_payload_t *r = &packet->payload.value.report;
    uint16_t current;
    if (!read_u32_le(buffer, buf_len, &offset, &r->ack_id) ||
        !read_u8(buffer, buf_len, &offset, &r->result) ||
        !read_u8(buffer, buf_len, &offset, &r->state) ||
        !read_u8(buffer, buf_len, &offset, &r->phase) ||
        !read_u8(buffer, buf_len, &offset, &r->attempt) ||
        !read_u8(buffer, buf_len, &offset, &r->fail) ||
        !read_u16_le(buffer, buf_len, &offset, &r->rpm) ||
        !read_u16_le(buffer, buf_len, &offset, &r->error_code) ||
        !read_u16_le(buffer, buf_len, &offset, &r->error_detail) ||
        !read_u8(buffer, buf_len, &offset, &r->battery.soc) ||
        !read_u16_le(buffer, buf_len, &offset, &r->battery.voltage) ||
        !read_u16_le(buffer, buf_len, &offset, &current)) {
      return 0;
    }
    r->battery.current = (int16_t)current;
    if (r->result >= CMD_RESULT_COUNT || r->state >= MACHINE_STATE_COUNT ||
        r->phase >= PHASE_COUNT || r->fail >= FAIL_COUNT) {
      return 0;
    }
    break;
  }
  default:
    return 0;
  }

  // radio frames are exact; trailing bytes mean corruption
  return offset == buf_len;
}
