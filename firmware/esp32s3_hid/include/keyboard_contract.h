#pragma once

// Portable wire decoding and report ownership. No Arduino, USB, clocks or locking here.
// Callers serialize each state transition together with its report transmission.
#include "protocol_defs.h"
#include "watchdog.h"
#include <string.h>

namespace pockethid_keyboard {

struct Command { uint8_t key; uint8_t modifiers; uint16_t hold_ms; };
struct Report { uint8_t modifiers; uint8_t keys[6]; };
enum class Result { OK, BUSY, CAPACITY, INVALID };

inline bool is_command(uint8_t opcode) {
    return opcode == CMD_KEY_PRESS || opcode == CMD_KEY_RELEASE || opcode == CMD_KEY_TAP;
}
inline bool valid_usage(uint8_t key) {
    return (key > 0 && key < 0xA5) || (key >= 0xE0 && key <= 0xE7);
}
inline uint16_t bounded_hold(uint16_t hold) {
    return hold == 0 ? 35 : (hold > 500 ? 500 : hold);
}
inline void sync_watchdog(StuckKeyWatchdog &watchdog, unsigned before, unsigned after, uint32_t now) {
    for (unsigned count = before; count < after; ++count) watchdog.on_input_held(now);
    for (unsigned count = after; count < before; ++count) watchdog.on_input_released();
}
inline bool token_equals(const uint8_t *data, size_t length, const char *name) {
    return strlen(name) == length && memcmp(data, name, length) == 0;
}

// Matches the pinned Arduino keyboard's US ASCII mapping. This does not select or
// correct the target OS layout. The offset-byte compatibility form is separate.
inline bool ascii_key(uint8_t value, uint8_t &key, uint8_t &modifiers) {
    modifiers = 0;
    if (value >= 'a' && value <= 'z') { key = value - 'a' + 4; return true; }
    if (value >= 'A' && value <= 'Z') { key = value - 'A' + 4; modifiers = 2; return true; }
    if (value >= '1' && value <= '9') { key = value - '1' + 0x1E; return true; }
    if (value == '0') { key = 0x27; return true; }
    switch (value) {
        case ' ': key = 0x2C; break;
        case '!': key = 0x1E; modifiers = 2; break;
        case '"': key = 0x34; modifiers = 2; break;
        case '#': key = 0x20; modifiers = 2; break;
        case '$': key = 0x21; modifiers = 2; break;
        case '%': key = 0x22; modifiers = 2; break;
        case '&': key = 0x24; modifiers = 2; break;
        case '\'': key = 0x34; break;
        case '(': key = 0x26; modifiers = 2; break;
        case ')': key = 0x27; modifiers = 2; break;
        case '*': key = 0x25; modifiers = 2; break;
        case '+': key = 0x2E; modifiers = 2; break;
        case ',': key = 0x36; break;
        case '-': key = 0x2D; break;
        case '.': key = 0x37; break;
        case '/': key = 0x38; break;
        case ':': key = 0x33; modifiers = 2; break;
        case ';': key = 0x33; break;
        case '<': key = 0x36; modifiers = 2; break;
        case '=': key = 0x2E; break;
        case '>': key = 0x37; modifiers = 2; break;
        case '?': key = 0x38; modifiers = 2; break;
        case '@': key = 0x1F; modifiers = 2; break;
        case '[': key = 0x2F; break;
        case '\\': key = 0x31; break;
        case ']': key = 0x30; break;
        case '^': key = 0x23; modifiers = 2; break;
        case '_': key = 0x2D; modifiers = 2; break;
        case '`': key = 0x35; break;
        case '{': key = 0x2F; modifiers = 2; break;
        case '|': key = 0x31; modifiers = 2; break;
        case '}': key = 0x30; modifiers = 2; break;
        case '~': key = 0x35; modifiers = 2; break;
        default: return false;
    }
    return true;
}

inline bool named_key(const uint8_t *data, size_t length, uint8_t &key, uint8_t &modifiers) {
    modifiers = 0;
    if (length == 1) {
        if (data[0] >= 0x80) {
            // Historical structured cooked-byte packets (not UTF-8): Arduino
            // modifier constants 0x80..87 and nonprinting constants usage+0x88.
            key = data[0] < 0x88 ? data[0] - 0x80 + 0xE0 : data[0] - 0x88;
            return valid_usage(key);
        }
        return ascii_key(data[0], key, modifiers);
    }
    struct Named { const char *name; uint8_t usage; };
    static const Named names[] = {
        {"enter",0x28}, {"tab",0x2B}, {"backspace",0x2A}, {"esc",0x29}, {"space",0x2C},
        {"left",0x50}, {"right",0x4F}, {"up",0x52}, {"down",0x51}, {"home",0x4A},
        {"end",0x4D}, {"pageup",0x4B}, {"pagedown",0x4E}, {"insert",0x49}, {"delete",0x4C},
        {"capslock",0x39}, {"printscreen",0x46}, {"scrolllock",0x47}, {"pause",0x48}, {"numlock",0x53},
        {"ctrl",0xE0}, {"shift",0xE1}, {"alt",0xE2}, {"win",0xE3},
    };
    for (const Named &entry : names) {
        if (token_equals(data, length, entry.name)) { key = entry.usage; return true; }
    }
    if ((length == 2 || length == 3) && data[0] == 'f' && data[1] >= '1' && data[1] <= '9') {
        unsigned number = data[1] - '0';
        if (length == 3) {
            if (data[2] < '0' || data[2] > '9') return false;
            number = number * 10 + data[2] - '0';
        }
        if (number <= 12) { key = static_cast<uint8_t>(0x39 + number); return true; }
    }
    return false;
}

// On failure output remains unchanged. Exact lengths prevent truncated strings,
// hidden suffixes and an ignored modifier field from becoming an input action.
inline bool parse(uint8_t opcode, const uint8_t *data, size_t length, Command &output) {
    if (!is_command(opcode) || data == nullptr) return false;
    Command decoded = {0, 0, 35};
    if (length == 1 || (opcode == CMD_KEY_TAP && length == 3)) {
        if (!valid_usage(data[0])) return false;
        decoded.key = data[0];
        if (length == 3) decoded.hold_ms = bounded_hold(static_cast<uint16_t>(data[1] << 8) | data[2]);
    } else {
        if (length < 5 || data[0] == 0 || 4U + data[0] + data[1] != length) return false;
        if (!named_key(data + 4, data[0], decoded.key, decoded.modifiers)) return false;
        decoded.hold_ms = bounded_hold(static_cast<uint16_t>(data[2] << 8) | data[3]);
        const uint8_t *mods = data + 4 + data[0];
        size_t start = 0;
        for (size_t index = 0; index <= data[1] && data[1] > 0; ++index) {
            if (index == data[1] || mods[index] == ',') {
                const size_t token_length = index - start;
                uint8_t bit = 0;
                if (token_equals(mods + start, token_length, "ctrl")) bit = 1;
                else if (token_equals(mods + start, token_length, "shift")) bit = 2;
                else if (token_equals(mods + start, token_length, "alt")) bit = 4;
                else if (token_equals(mods + start, token_length, "win")) bit = 8;
                else return false;
                decoded.modifiers |= bit;
                start = index + 1;
            }
        }
    }
    output = decoded;
    return true;
}

struct TapToken {
    uint32_t generation = 0;
    uint8_t key = 0;
    uint8_t modifiers = 0;
    bool active = false;
};

class State {
private:
    bool held_[256] = {};
    uint8_t owned_modifiers_[256] = {};
    uint16_t transient_keys_[0xA5] = {};
    uint16_t transient_modifiers_[8] = {};
    uint32_t generation_ = 0;
    bool text_active_ = false;

    static uint8_t modifiers_for(const Command &command) {
        return command.modifiers | (command.key >= 0xE0 ? 1U << (command.key - 0xE0) : 0U);
    }
    Report make_report(bool include_transient) const {
        Report value = {};
        size_t slot = 0;
        for (unsigned key = 1; key < 256; ++key) {
            if (held_[key]) value.modifiers |= owned_modifiers_[key];
            if (key < 0xA5 && (held_[key] || (include_transient && transient_keys_[key]))) {
                if (slot < 6) value.keys[slot++] = static_cast<uint8_t>(key);
            }
        }
        if (include_transient) {
            for (unsigned bit = 0; bit < 8; ++bit) {
                if (transient_modifiers_[bit]) value.modifiers |= 1U << bit;
            }
        }
        return value;
    }
    bool has_capacity(uint8_t key) const {
        if (key >= 0xE0 || held_[key] || transient_keys_[key]) return true;
        const Report value = report();
        for (uint8_t usage : value.keys) if (usage == 0) return true;
        return false;
    }
    static unsigned count_report(const Report &value) {
        unsigned count = 0;
        for (uint8_t key : value.keys) if (key) ++count;
        for (unsigned bit = 0; bit < 8; ++bit) if (value.modifiers & (1U << bit)) ++count;
        return count;
    }

public:
    Report report() const { return make_report(true); }
    unsigned persistent_count() const { return count_report(make_report(false)); }
    unsigned input_count() const { return count_report(report()); }
    bool has_inputs() const {
        const Report value = report();
        if (value.modifiers) return true;
        for (uint8_t key : value.keys) if (key) return true;
        return false;
    }
    Result press(const Command &command) {
        if (text_active_) return Result::BUSY;
        if (!valid_usage(command.key)) return Result::INVALID;
        const uint8_t modifiers = modifiers_for(command);
        if (held_[command.key]) return owned_modifiers_[command.key] == modifiers ? Result::OK : Result::INVALID;
        if (!has_capacity(command.key)) return Result::CAPACITY;
        held_[command.key] = true;
        owned_modifiers_[command.key] = modifiers;
        return Result::OK;
    }
    Result release(const Command &command) {
        if (text_active_) return Result::BUSY;
        if (!valid_usage(command.key)) return Result::INVALID;
        held_[command.key] = false;
        owned_modifiers_[command.key] = 0;
        return Result::OK;
    }
    Result begin_tap(const Command &command, TapToken &token) {
        if (text_active_) return Result::BUSY;
        if (!valid_usage(command.key) || token.active) return Result::INVALID;
        if (!has_capacity(command.key)) return Result::CAPACITY;
        const uint8_t modifiers = modifiers_for(command);
        if (command.key < 0xA5 && transient_keys_[command.key] == UINT16_MAX) return Result::CAPACITY;
        for (unsigned bit = 0; bit < 8; ++bit) {
            if ((modifiers & (1U << bit)) && transient_modifiers_[bit] == UINT16_MAX) return Result::CAPACITY;
        }
        if (command.key < 0xA5) ++transient_keys_[command.key];
        for (unsigned bit = 0; bit < 8; ++bit) if (modifiers & (1U << bit)) ++transient_modifiers_[bit];
        token.generation = generation_;
        token.key = command.key;
        token.modifiers = modifiers;
        token.active = true;
        return Result::OK;
    }
    // A canceled token cannot release a new generation's ownership of the same key.
    bool tap_current(const TapToken &token) const {
        return token.active && token.generation == generation_;
    }
    bool finish_tap(TapToken &token) {
        if (!token.active) return false;
        token.active = false;
        if (token.generation != generation_) return false;
        if (token.key < 0xA5) --transient_keys_[token.key];
        for (unsigned bit = 0; bit < 8; ++bit) if (token.modifiers & (1U << bit)) --transient_modifiers_[bit];
        return true;
    }
    void release_all() {
        memset(held_, 0, sizeof(held_));
        memset(owned_modifiers_, 0, sizeof(owned_modifiers_));
        memset(transient_keys_, 0, sizeof(transient_keys_));
        memset(transient_modifiers_, 0, sizeof(transient_modifiers_));
        text_active_ = false;
        ++generation_;
    }
    bool begin_text(uint32_t &generation) {
        if (text_active_ || has_inputs()) return false;
        text_active_ = true;
        generation = generation_;
        return true;
    }
    bool text_current(uint32_t generation) const { return text_active_ && generation == generation_; }
    void end_text(uint32_t generation) { if (text_current(generation)) text_active_ = false; }
};

} // namespace pockethid_keyboard
