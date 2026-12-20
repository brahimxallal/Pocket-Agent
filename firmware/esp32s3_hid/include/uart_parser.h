#pragma once

#include "protocol_defs.h"
#include <string.h>

namespace localkvm_protocol {

// Single owner only. Call next() after each push() and on idle service ticks.
// Never waits for bytes. Invalid/noisy frames are dropped without an ACK; host
// timeouts remain uncertain, not permission to replay. A partial frame may delay
// a following STOP up to kFrameTimeoutMs plus the caller's service/report latency.
class UartParser {
public:
    static const size_t kFrameBytes = 265;
    static const uint32_t kFrameTimeoutMs = 50;

private:
    uint8_t bytes_[kFrameBytes] = {};
    size_t used_ = 0;
    uint32_t started_ms_ = 0;

    void discard(size_t count, uint32_t now) {
        used_ -= count;
        if (used_) memmove(bytes_, bytes_ + count, used_);
        else started_ms_ = now;
    }

public:
    void clear() { used_ = 0; }

    bool push(uint8_t byte, uint32_t now) {
        if (used_ == kFrameBytes) return false;
        if (used_ == 0) started_ms_ = now;
        bytes_[used_++] = byte;
        return true;
    }

    // out must provide kFrameBytes bytes. At most kFrameBytes buffered bytes are
    // inspected/removed per call. Complete frames are copied, never returned by
    // reference to parser storage. clear() drops all pre-barrier partial bytes.
    bool next(uint32_t now, uint8_t *out, size_t &length) {
        while (used_) {
            if (bytes_[0] != SYNC_0) { discard(1, now); continue; }
            if (used_ < 2) {
                if (now - started_ms_ >= kFrameTimeoutMs) clear();
                return false;
            }
            if (bytes_[1] != SYNC_1) { discard(1, now); continue; }
            if (used_ < 6) {
                if (now - started_ms_ < kFrameTimeoutMs) return false;
                discard(1, now); continue;
            }
            const size_t expected = 10U + bytes_[5];
            if (used_ < expected) {
                if (now - started_ms_ < kFrameTimeoutMs) return false;
                discard(1, now); continue;
            }
            const size_t crc_offset = expected - 4;
            const uint32_t crc = (static_cast<uint32_t>(bytes_[crc_offset]) << 24) |
                (static_cast<uint32_t>(bytes_[crc_offset + 1]) << 16) |
                (static_cast<uint32_t>(bytes_[crc_offset + 2]) << 8) | bytes_[crc_offset + 3];
            if (crc != crc32_ieee(bytes_, crc_offset)) { discard(1, now); continue; }
            memcpy(out, bytes_, expected);
            length = expected;
            discard(expected, now);
            return true;
        }
        return false;
    }
};

} // namespace localkvm_protocol
