#pragma once
// Stand-in for the Pocket HID firmware's protocol_defs.h: only what stop_preemption.h needs, plus the
// command numbers so test_conformance.py can check them against the real header when it is there.
// Every value matches firmware/esp32s3_hid/include/protocol_defs.h (enum CommandCode).
#include <stddef.h>
#include <stdint.h>

static const uint8_t SYNC_0 = 0xAA;
static const uint8_t SYNC_1 = 0x55;
static const uint8_t CMD_PING = 0x01;
static const uint8_t CMD_RELEASE_ALL = 0x02;
static const uint8_t CMD_EMERGENCY_STOP_LEGACY = 0x03;
static const uint8_t CMD_KEY_PRESS = 0x10;
static const uint8_t CMD_KEY_RELEASE = 0x11;
static const uint8_t CMD_KEY_TAP = 0x12;
static const uint8_t CMD_TYPE_TEXT = 0x13;
static const uint8_t CMD_MOUSE_MOVE_ABS = 0x20;
static const uint8_t CMD_MOUSE_BUTTON = 0x21;
static const uint8_t CMD_MOUSE_CLICK = 0x22;
static const uint8_t CMD_MOUSE_SCROLL = 0x23;
static const uint8_t CMD_MOUSE_MOVE_REL = 0x24;
static const uint8_t CMD_EMERGENCY_STOP = 0xFF;

// IEEE 802.3 CRC-32 (reflected 0xEDB88320, init and final XOR 0xFFFFFFFF).
inline uint32_t crc32_ieee(const uint8_t *data, size_t len) {
    uint32_t crc = 0xFFFFFFFFu;
    while (len--) {
        crc ^= *data++;
        for (int k = 0; k < 8; k++) crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}
