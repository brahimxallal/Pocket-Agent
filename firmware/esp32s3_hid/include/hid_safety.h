#pragma once

#include "keyboard_contract.h"

namespace localkvm_hid {

enum class Result { OK, NOT_READY, FAILED, RECOVERING };

// A failed transfer may already have reached the host. Never replay it. Only
// neutral reports are retried, and all collections must be neutral before input.
class ReleaseBarrier {
    uint8_t pending_ = 3;
    uint8_t next_slot_ = 0;
    uint32_t generation_ = 1;
public:
    bool pending() const { return pending_ != 0; }
    uint32_t generation() const { return generation_; }
    void request() { pending_ = 3; next_slot_ = 0; ++generation_; }

    template<class Ready, class Send>
    Result transmit(Ready ready, Send send) {
        if (pending()) return Result::RECOVERING;
        if (!ready()) { request(); return Result::NOT_READY; }
        if (!send()) { request(); return Result::FAILED; }
        return Result::OK;
    }

    // At most one bounded transfer per service call; failed neutrals stay pending.
    // Slot 0: keyboard; 1: relative mouse. The absolute collection is position
    // only: resending its last XY would replay movement, not release anything.
    template<class Ready, class Neutral>
    bool recover_one(Ready ready, Neutral neutral) {
        if (!pending()) return true;
        if (!ready()) return false;
        for (uint8_t offset = 0; offset < 2; ++offset) {
            const uint8_t slot = static_cast<uint8_t>((next_slot_ + offset) % 2);
            const uint8_t mask = static_cast<uint8_t>(1U << slot);
            if (!(pending_ & mask)) continue;
            next_slot_ = static_cast<uint8_t>((slot + 1) % 2);
            if (neutral(slot)) pending_ &= static_cast<uint8_t>(~mask);
            break;
        }
        return !pending();
    }
};

class MouseButtons {
    uint8_t buttons_ = 0;
    bool click_ = false;
public:
    uint8_t buttons() const { return buttons_; }
    bool click_active() const { return click_; }
    uint8_t set(uint8_t mask, bool press) {
        buttons_ = press ? buttons_ | mask : buttons_ & ~mask;
        return buttons_;
    }
    bool begin_click(uint8_t mask) {
        if (buttons_ || click_) return false;
        buttons_ = mask;
        click_ = true;
        return true;
    }
    void finish_click() { buttons_ = 0; click_ = false; }
    void reset() { finish_click(); }
};

inline unsigned button_count(uint8_t buttons) {
    unsigned count = 0;
    for (; buttons; buttons >>= 1) count += buttons & 1;
    return count;
}

inline void sync_mouse_watchdog(StuckKeyWatchdog &watchdog, uint8_t before,
                                uint8_t after, uint32_t now) {
    pockethid_keyboard::sync_watchdog(watchdog, button_count(before), button_count(after), now);
}

// Only call during the bounded hold of an admitted tap, under the input lock.
// A canceled tap cannot refresh a later generation's independent held inputs.
inline void keep_tap_alive(const pockethid_keyboard::State &state,
                           const pockethid_keyboard::TapToken &tap,
                           StuckKeyWatchdog &watchdog, uint32_t now) {
    if (state.tap_current(tap)) watchdog.feed(now);
}

inline bool text_key(uint8_t value, uint8_t &key, uint8_t &modifiers) {
    modifiers = 0;
    if (value == '\b') { key = 0x2A; return true; }
    if (value == '\t') { key = 0x2B; return true; }
    if (value == '\n') { key = 0x28; return true; }
    return pockethid_keyboard::ascii_key(value, key, modifiers);
}

inline bool valid_text(const uint8_t *bytes, size_t length) {
    if (bytes == nullptr || length == 0) return false;
    for (size_t i = 0; i < length; ++i) {
        uint8_t key, modifiers;
        if (!text_key(bytes[i], key, modifiers)) return false;
    }
    return true;
}

inline const char *command_error(uint8_t opcode, const uint8_t *bytes, size_t length) {
    if (length && bytes == nullptr) return "ERR_LEN";
    if (pockethid_keyboard::is_command(opcode)) {
        pockethid_keyboard::Command command;
        return pockethid_keyboard::parse(opcode, bytes, length, command) ? nullptr : "ERR_KEYBOARD";
    }
    switch (opcode) {
        case CMD_PING:
        case CMD_RELEASE_ALL:
        case CMD_EMERGENCY_STOP:
        case CMD_EMERGENCY_STOP_LEGACY:
            return length == 0 ? nullptr : "ERR_LEN";
        case CMD_TYPE_TEXT: return valid_text(bytes, length) ? nullptr : "ERR_TEXT";
        case CMD_MOUSE_MOVE_ABS:
            if (length != 4) return "ERR_LEN";
            return bytes[0] < 128 && bytes[2] < 128 ? nullptr : "ERR_MOUSE";
        case CMD_MOUSE_BUTTON:
            if (length != 2) return "ERR_LEN";
            return bytes[0] > 0 && bytes[0] <= 31 && bytes[1] <= 2 ? nullptr : "ERR_MOUSE";
        case CMD_MOUSE_CLICK:
            if (length != 1 && length != 5) return "ERR_LEN";
            if (length == 5 && (bytes[0] >= 128 || bytes[2] >= 128)) return "ERR_MOUSE";
            return bytes[length - 1] > 0 && bytes[length - 1] <= 31 ? nullptr : "ERR_MOUSE";
        case CMD_MOUSE_SCROLL:
            if (length != 1) return "ERR_LEN";
            return bytes[0] == 128 ? "ERR_MOUSE" : nullptr;
        case CMD_MOUSE_MOVE_REL:
            if (length != 2) return "ERR_LEN";
            return bytes[0] == 128 || bytes[1] == 128 ? "ERR_MOUSE" : nullptr;
        default: return "ERR_COMMAND";
    }
}

} // namespace localkvm_hid
