#pragma once
// Excerpt of firmware/esp32s3_hid/include/stop_preemption.h from the Pocket HID repo (2026-10-31):
// the frame checks the firmware applies to every datagram, kept verbatim for conformance tests.
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "protocol_defs.h"

namespace pockethid_stop {

static const size_t kDatagramBytes = 280;
static const size_t kMinFrameBytes = 10;

inline bool is_stop_frame(const uint8_t *frame, size_t n) {
    if (frame == nullptr || n < kMinFrameBytes) return false;
    if (frame[0] != SYNC_0 || frame[1] != SYNC_1) return false;
    if (frame[4] != CMD_EMERGENCY_STOP && frame[4] != CMD_EMERGENCY_STOP_LEGACY) return false;
    const size_t len = frame[5];
    if (n != 6 + len + 4) return false;
    const uint32_t rx_crc = (static_cast<uint32_t>(frame[6 + len]) << 24) |
                            (static_cast<uint32_t>(frame[6 + len + 1]) << 16) |
                            (static_cast<uint32_t>(frame[6 + len + 2]) << 8) |
                            static_cast<uint32_t>(frame[6 + len + 3]);
    return rx_crc == crc32_ieee(frame, 6 + len);
}

inline bool has_frame_header(const uint8_t *datagram, size_t n) {
    return datagram != nullptr && n >= kMinFrameBytes && datagram[0] == SYNC_0 &&
           datagram[1] == SYNC_1;
}

inline uint16_t frame_seq(const uint8_t *frame) {
    return static_cast<uint16_t>((static_cast<uint16_t>(frame[2]) << 8) | frame[3]);
}

}  // namespace pockethid_stop
