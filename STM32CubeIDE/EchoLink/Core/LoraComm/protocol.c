#include "protocol.h"
#include "utils.h"
#include <stddef.h>
#include <stdint.h>

size_t packet_encode(const Packet *packet, uint8_t *buffer, size_t capacity) {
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
    write_u8(buffer, &offset, packet->payload.value.report.state);
    write_u16_le(buffer, &offset, packet->payload.value.report.rpm);
    write_u16_le(buffer, &offset, packet->payload.value.report.error_code);
    write_u16_le(buffer, &offset, packet->payload.value.report.error_detail);
    break;
  default:
    return 0;
  }

  return offset;
}

int packet_decode(const uint8_t *buffer, size_t buf_len, Packet *packet) {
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
  packet->payload.kind = (PayloadKind)kind;

  switch (kind) {
  case PAYLOAD_START:
  case PAYLOAD_STOP:
    break;
  case PAYLOAD_REPORT: {
    ReportPayload *r = &packet->payload.value.report;
    if (!read_u32_le(buffer, buf_len, &offset, &r->ack_id) ||
        !read_u8(buffer, buf_len, &offset, &r->state) ||
        !read_u16_le(buffer, buf_len, &offset, &r->rpm) ||
        !read_u16_le(buffer, buf_len, &offset, &r->error_code) ||
        !read_u16_le(buffer, buf_len, &offset, &r->error_detail)) {
      return 0;
    }
    if (r->state >= MACHINE_STATE_COUNT) {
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
