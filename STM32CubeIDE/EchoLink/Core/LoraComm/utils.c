#include "utils.h"
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

void debug_buffer(const uint8_t *buf, size_t len) {
  for (size_t i = 0; i < len; i++) {
    if (i == 0) {
      printf("%02x", buf[i]);
    } else {
      printf(" %02x", buf[i]);
    }
  }
  printf("\n");
}

int buffers_match(const uint8_t *a, const uint8_t *b, size_t len) {
  for (size_t i = 0; i < len; i++) {
    if (a[i] != b[i]) {
      return 0;
    }
  }
  return 1;
}

void write_u8(uint8_t *buffer, size_t *offset, uint8_t value) {
  buffer[(*offset)++] = value & 0xff;
}

void write_u16_le(uint8_t *buffer, size_t *offset, uint16_t value) {
  buffer[(*offset)++] = (uint8_t)(value & 0xff);
  buffer[(*offset)++] = (uint8_t)((value >> 8) & 0xff);
}

void write_u32_le(uint8_t *buffer, size_t *offset, uint32_t value) {
  buffer[(*offset)++] = (uint8_t)(value & 0xff);
  buffer[(*offset)++] = (uint8_t)((value >> 8) & 0xff);
  buffer[(*offset)++] = (uint8_t)((value >> 16) & 0xff);
  buffer[(*offset)++] = (uint8_t)((value >> 24) & 0xff);
}

int read_u8(const uint8_t *buffer, size_t buf_len, size_t *offset,
            uint8_t *value) {
  if (*offset + 1 > buf_len) {
    return 0;
  }

  *value = buffer[*offset];

  (*offset)++;

  return 1;
}

int read_u16_le(const uint8_t *buffer, size_t buf_len, size_t *offset,
                uint16_t *value) {
  if (*offset + 2 > buf_len) {
    return 0;
  }

  *value = ((uint16_t)buffer[*offset]) | ((uint16_t)buffer[*offset + 1] << 8);

  *offset += 2;

  return 1;
}

int read_u32_le(const uint8_t *buffer, size_t buf_len, size_t *offset,
                uint32_t *value) {
  if (*offset + 4 > buf_len) {
    return 0;
  }

  *value = ((uint32_t)buffer[*offset]) | ((uint32_t)buffer[*offset + 1] << 8) |
           ((uint32_t)buffer[*offset + 2] << 16) |
           ((uint32_t)buffer[*offset + 3] << 24);

  *offset += 4;

  return 1;
}
