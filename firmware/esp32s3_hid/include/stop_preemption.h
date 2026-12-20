#pragma once

/**
 * Emergency-stop pre-emption for long HID work (TYPE_TEXT pacing, KEY_TAP holds).
 *
 * The Wi-Fi UDP task both receives and executes commands. While it types a long string it is
 * not reading its socket, so an EMERGENCY_STOP sent over Wi-Fi used to wait behind the typing
 * (up to 255 characters x 10 ms, about 2.5 s). Long waits are therefore cut into slices of at
 * most kStopPollMs. Before each slice the firmware polls its stop sources; on the UDP task that
 * means draining, without blocking, the datagrams already waiting on its own socket:
 *
 *  - a complete, CRC-valid STOP frame (0xFF, or legacy 0x03) is acted on at once;
 *  - every other datagram the receive loop would answer is held, in arrival order, and that
 *    loop handles it after the current command returns, with exactly the reply it would have
 *    given (after a STOP, a held command meets the latched kill switch and is answered KILLED);
 *  - datagrams the receive loop would ignore (shorter than a frame, wrong sync bytes) are
 *    dropped, exactly as that loop drops them;
 *  - when the holding queue is full, further datagrams are dropped like a lost packet: no
 *    reply, so the host times out and reconciles. A definite reply such as ERR_BUSY could
 *    contradict a held copy of the same sequence number that runs later. Draining continues
 *    regardless, so a burst of traffic can never hide a STOP queued behind it.
 *
 * Portable: no Arduino, FreeRTOS or socket headers, so tests/native runs it on the host.
 */

#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "protocol_defs.h"

namespace pockethid_stop {

// Receive buffer of both UDP receive paths. A full frame is 6 + 255 + 4 = 265 bytes.
static const size_t kDatagramBytes = 280;
// Shortest frame: 6-byte header, empty payload, 4-byte CRC.
static const size_t kMinFrameBytes = 10;
// Longest uninterrupted wait inside a long HID command.
static const uint32_t kStopPollMs = 5;
// Datagrams read per poll, so a flood cannot stall the command that is running.
static const unsigned kMaxDrainPerPoll = 16;

// True for a complete, CRC-valid EMERGENCY_STOP frame. Anything else, including a damaged
// STOP, is left to the receive loop, which answers it exactly as before (ERR_LEN, ERR_CRC...).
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

// True when the receive loop would answer this datagram; false when it would silently drop it.
inline bool has_frame_header(const uint8_t *datagram, size_t n) {
    return datagram != nullptr && n >= kMinFrameBytes && datagram[0] == SYNC_0 &&
           datagram[1] == SYNC_1;
}

inline uint16_t frame_seq(const uint8_t *frame) {
    return static_cast<uint16_t>((static_cast<uint16_t>(frame[2]) << 8) | frame[3]);
}

// Fixed-capacity FIFO of whole datagrams and their sender address. Not thread-safe: only the
// task that owns the socket may use it.
template <class Addr, size_t Capacity>
class DatagramQueue {
    static_assert(Capacity > 0, "DatagramQueue needs at least one slot");

public:
    DatagramQueue() : head_(0), count_(0) {}

    bool empty() const { return count_ == 0; }
    bool full() const { return count_ == Capacity; }
    size_t size() const { return count_; }

    // Copies the datagram in. False when full or not 1..kDatagramBytes long.
    bool push(const uint8_t *data, size_t n, const Addr &addr, uint32_t addr_len) {
        if (full() || data == nullptr || n == 0 || n > kDatagramBytes) return false;
        Slot &slot = slots_[(head_ + count_) % Capacity];
        memcpy(slot.data, data, n);
        slot.length = n;
        slot.addr = addr;
        slot.addr_len = addr_len;
        ++count_;
        return true;
    }

    // Moves the oldest datagram out. False when empty.
    bool pop(uint8_t (&out)[kDatagramBytes], size_t &n, Addr &addr, uint32_t &addr_len) {
        if (empty()) return false;
        const Slot &slot = slots_[head_];
        memcpy(out, slot.data, slot.length);
        n = slot.length;
        addr = slot.addr;
        addr_len = slot.addr_len;
        head_ = (head_ + 1) % Capacity;
        --count_;
        return true;
    }

private:
    struct Slot {
        uint8_t data[kDatagramBytes];
        size_t length;
        Addr addr;
        uint32_t addr_len;
    };
    Slot slots_[Capacity];
    size_t head_;
    size_t count_;
};

struct DrainResult {
    bool stopped;      // a STOP was handled; anything still waiting stays on the socket
    unsigned dropped;  // framed datagrams dropped because the holding queue was full
};

// Drains, without blocking, the datagrams already waiting on the owning task's socket.
//   receive(buf, cap, addr, addr_len) -> int   one datagram's length, or < 0 when none waits
//   on_stop(frame, n, addr, addr_len)           latch the kill switch and acknowledge STOPPED
// Overflow is never answered (see the file comment).
template <class Addr, size_t Capacity, class Receive, class OnStop>
DrainResult drain_pending(DatagramQueue<Addr, Capacity> &held,
                          uint8_t (&scratch)[kDatagramBytes], Receive receive, OnStop on_stop) {
    DrainResult result = {false, 0};
    for (unsigned i = 0; i < kMaxDrainPerPoll; ++i) {
        Addr addr = Addr();
        uint32_t addr_len = static_cast<uint32_t>(sizeof(Addr));
        const int received = receive(scratch, sizeof(scratch), addr, addr_len);
        if (received < 0) return result;
        const size_t n = static_cast<size_t>(received);
        if (is_stop_frame(scratch, n)) {
            on_stop(scratch, n, addr, addr_len);
            result.stopped = true;
            return result;
        }
        if (!has_frame_header(scratch, n)) continue;
        if (!held.push(scratch, n, addr, addr_len)) ++result.dropped;
    }
    return result;
}

// Waits `ms` in slices of at most kStopPollMs: poll() runs before every slice, and the wait
// ends as soon as stopped() is true. now() is a wrapping millisecond clock.
template <class Now, class Poll, class Sleep, class Stopped>
void preemptible_wait(uint32_t ms, Now now, Poll poll, Sleep sleep, Stopped stopped) {
    const uint32_t start = now();
    for (;;) {
        poll();
        if (stopped()) return;
        const uint32_t elapsed = now() - start;
        if (elapsed >= ms) return;
        const uint32_t remaining = ms - elapsed;
        sleep(remaining < kStopPollMs ? remaining : kStopPollMs);
    }
}

}  // namespace pockethid_stop
