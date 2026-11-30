#pragma once

#include <stddef.h>
#include <stdint.h>

void debug_buffer(const uint8_t *buf, size_t len);
int buffers_match(const uint8_t *a, const uint8_t *b, size_t len);

void write_u8(uint8_t *buffer, size_t *offset, uint8_t value);
void write_u16_le(uint8_t *buffer, size_t *offset, uint16_t value);
void write_u32_le(uint8_t *buffer, size_t *offset, uint32_t value);

int read_u8(const uint8_t *buffer, size_t buf_len, size_t *offset,
            uint8_t *value);
int read_u16_le(const uint8_t *buffer, size_t buf_len, size_t *offset,
                uint16_t *value);
int read_u32_le(const uint8_t *buffer, size_t buf_len, size_t *offset,
                uint32_t *value);
