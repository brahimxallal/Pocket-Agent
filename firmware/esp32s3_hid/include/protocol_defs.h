#pragma once

#include <stdint.h>
#include <stddef.h>

static const uint8_t SYNC_0 = 0xAA;
static const uint8_t SYNC_1 = 0x55;

static const uint16_t DEFAULT_UDP_PORT = 6000;
static const uint16_t DEFAULT_ACK_PORT = 6001;

enum CommandCode : uint8_t {
    CMD_PING                  = 0x01,
    CMD_RELEASE_ALL           = 0x02,
    CMD_EMERGENCY_STOP_LEGACY = 0x03,
    CMD_KEY_PRESS             = 0x10,
    CMD_KEY_RELEASE           = 0x11,
    CMD_KEY_TAP               = 0x12,
    CMD_TYPE_TEXT             = 0x13,
    CMD_MOUSE_MOVE_ABS        = 0x20,
    CMD_MOUSE_BUTTON          = 0x21,
    CMD_MOUSE_CLICK           = 0x22,
    CMD_MOUSE_SCROLL          = 0x23,
    CMD_MOUSE_MOVE_REL        = 0x24,
    CMD_EMERGENCY_STOP        = 0xFF,
};

enum AckStatus : uint8_t {
    STATUS_OK                   = 0x00,
    STATUS_DUPLICATE_SUPPRESSED = 0x01,
    STATUS_BAD_CRC              = 0x02,
    STATUS_WATCHDOG_ENGAGED     = 0x03,
    STATUS_KILLED               = 0x04,
    STATUS_ERR_LEN              = 0x05,
};

inline uint32_t crc32_ieee(const uint8_t *data, size_t len) {
    uint32_t crc = 0xFFFFFFFF;
    for (size_t i = 0; i < len; ++i) {
        crc ^= data[i];
        for (int b = 0; b < 8; ++b) {
            if (crc & 1) {
                crc = (crc >> 1) ^ 0xEDB88320;
            } else {
                crc >>= 1;
            }
        }
    }
    return ~crc;
}

inline uint8_t get_ack_cmd(uint8_t cmd) {
    if (cmd == CMD_EMERGENCY_STOP) {
        return 0x7F;
    }
    return (uint8_t)(0x80 | cmd);
}
