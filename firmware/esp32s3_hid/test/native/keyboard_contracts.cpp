// Tests the same portable keyboard parser/state included by the ESP32 firmware.
#include "keyboard_contract.h"
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <string>
#include <vector>

using namespace pockethid_keyboard;
#define CHECK(x) do { if (!(x)) { std::cerr << __LINE__ << ": " #x << '\n'; std::exit(1); } } while (false)

static std::vector<uint8_t> payload(const std::string &key, const std::string &mods = "", uint16_t hold = 35) {
    std::vector<uint8_t> bytes = {static_cast<uint8_t>(key.size()), static_cast<uint8_t>(mods.size()),
        static_cast<uint8_t>(hold >> 8), static_cast<uint8_t>(hold)};
    bytes.insert(bytes.end(), key.begin(), key.end());
    bytes.insert(bytes.end(), mods.begin(), mods.end());
    return bytes;
}
static Command decode(const std::string &key, const std::string &mods = "", uint16_t hold = 35) {
    const auto bytes = payload(key, mods, hold);
    Command result;
    CHECK(parse(CMD_KEY_TAP, bytes.data(), bytes.size(), result));
    return result;
}
static void parser_names() {
    const char *names[] = {"enter", "tab", "backspace", "esc", "space", "left", "right", "up", "down",
        "home", "end", "pageup", "pagedown", "insert", "delete", "capslock", "printscreen", "scrolllock",
        "pause", "numlock", "f1", "f12", "ctrl", "shift", "alt", "win"};
    const uint8_t usages[] = {0x28,0x2B,0x2A,0x29,0x2C,0x50,0x4F,0x52,0x51,0x4A,0x4D,0x4B,0x4E,
        0x49,0x4C,0x39,0x46,0x47,0x48,0x53,0x3A,0x45,0xE0,0xE1,0xE2,0xE3};
    for (size_t i = 0; i < sizeof(usages); ++i) CHECK(decode(names[i]).key == usages[i]);
    CHECK(decode("c", "ctrl,shift,alt,win").modifiers == 0x0F);
    CHECK(decode("c", "ctrl,ctrl").modifiers == 1);
    CHECK(decode("A").key == 4 && decode("A").modifiers == 2);
    CHECK(decode("@").key == 0x1F && decode("@").modifiers == 2);
    for (unsigned c = 32; c <= 126; ++c) CHECK(decode(std::string(1, static_cast<char>(c))).key != 0);
}
static void parser_legacy() {
    Command command;
    const uint8_t raw[] = {0x28};
    for (uint8_t opcode : {CMD_KEY_PRESS, CMD_KEY_RELEASE, CMD_KEY_TAP}) {
        CHECK(parse(opcode, raw, sizeof(raw), command));
        CHECK(command.key == 0x28 && command.modifiers == 0 && command.hold_ms == 35);
    }
    const uint8_t timed[] = {0x2B, 0xFF, 0xFF};
    CHECK(parse(CMD_KEY_TAP, timed, sizeof(timed), command) && command.hold_ms == 500);
    CHECK(!parse(CMD_KEY_PRESS, timed, sizeof(timed), command));
    CHECK(decode(std::string(1, static_cast<char>(0xB0))).key == 0x28);
    CHECK(decode(std::string(1, static_cast<char>(0xB2))).key == 0x2A);
    CHECK(decode(std::string(1, static_cast<char>(0xB3))).key == 0x2B);
    CHECK(decode(std::string(1, static_cast<char>(0x80))).key == 0xE0);
    CHECK(decode("enter", "", 0).hold_ms == 35);
    CHECK(decode("enter", "", 65535).hold_ms == 500);
    CHECK(decode("enter", "", 1).hold_ms == 1);
}
static void parser_rejects() {
    Command output = {0x28, 1, 35};
    CHECK(!parse(CMD_KEY_TAP, nullptr, 0, output));
    for (const auto &key : {"", "unknown", "enterX", "CTRL", "f0", "f13", "\xC3\xA9"}) {
        const auto bytes = payload(key);
        CHECK(!parse(CMD_KEY_TAP, bytes.data(), bytes.size(), output));
    }
    for (const auto &mods : {",ctrl", "ctrl,", "ctrl,,shift", "control", "CTRL", "ctrl\0shift"}) {
        const auto bytes = payload("a", mods);
        // The embedded NUL literal above is bounded by std::string construction; test NUL separately below.
        if (std::strcmp(mods, "ctrl") != 0) CHECK(!parse(CMD_KEY_TAP, bytes.data(), bytes.size(), output));
    }
    auto bytes = payload("enter", "ctrl");
    for (size_t length = 0; length < bytes.size(); ++length) {
        if (length != 1 && length != 3) CHECK(!parse(CMD_KEY_TAP, bytes.data(), length, output));
    }
    bytes.push_back(0);
    CHECK(!parse(CMD_KEY_TAP, bytes.data(), bytes.size(), output));
    bytes = payload("a", std::string("ctrl\0shift", 10));
    CHECK(!parse(CMD_KEY_TAP, bytes.data(), bytes.size(), output));
    const uint8_t invalid[] = {0};
    CHECK(!parse(CMD_KEY_TAP, invalid, sizeof(invalid), output));
    CHECK(output.key == 0x28 && output.modifiers == 1 && output.hold_ms == 35);
}
static bool has(const Report &report, uint8_t key) {
    for (uint8_t value : report.keys) if (value == key) return true;
    return false;
}
static void state_persistent() {
    State state;
    const Command ctrl = {0xE0, 0, 35};
    CHECK(state.press(ctrl) == Result::OK);
    CHECK(state.persistent_count() == 1 && state.report().modifiers == 1);
    CHECK(state.press(decode("ctrl")) == Result::OK && state.persistent_count() == 1);
    CHECK(state.press(decode("a", "ctrl")) == Result::OK);
    CHECK(state.press(decode("a", "alt")) == Result::INVALID);
    CHECK(state.press(decode("b", "ctrl")) == Result::OK);
    CHECK(state.persistent_count() == 3);
    CHECK(state.release(decode("a", "ctrl")) == Result::OK);
    CHECK(state.report().modifiers == 1 && has(state.report(), 5));
    CHECK(state.release(decode("ctrl")) == Result::OK && state.report().modifiers == 1);
    CHECK(state.release(decode("b")) == Result::OK && !state.has_inputs());
}
static void state_taps() {
    State state;
    CHECK(state.press(decode("ctrl")) == Result::OK);
    TapToken first, second;
    CHECK(state.begin_tap(decode("c", "ctrl"), first) == Result::OK);
    CHECK(state.begin_tap(decode("v", "ctrl"), second) == Result::OK);
    CHECK(state.input_count() == 3 && state.persistent_count() == 1);
    state.finish_tap(first);
    CHECK(state.report().modifiers == 1 && !has(state.report(), 6) && has(state.report(), 0x19));
    state.finish_tap(first); // Idempotent cleanup cannot decrement a different tap.
    state.finish_tap(second);
    CHECK(state.report().modifiers == 1 && !has(state.report(), 0x19));
    CHECK(state.input_count() == 1);
    CHECK(state.press(decode("A")) == Result::OK);
    CHECK(state.begin_tap(decode("A"), first) == Result::OK);
    state.finish_tap(first);
    CHECK(has(state.report(), 4) && state.report().modifiers == 3);
}
static void state_counter_capacity() {
    State state;
    const Command command = decode("a", "ctrl");
    std::vector<TapToken> tokens(UINT16_MAX);
    for (TapToken &token : tokens) CHECK(state.begin_tap(command, token) == Result::OK);
    const Report before = state.report();
    TapToken rejected;
    CHECK(state.begin_tap(decode("a", "ctrl,alt"), rejected) == Result::CAPACITY);
    const Report after = state.report();
    CHECK(!rejected.active && std::memcmp(&before, &after, sizeof(Report)) == 0);
    for (TapToken &token : tokens) state.finish_tap(token);
    CHECK(!state.has_inputs() && state.input_count() == 0);
}
static void state_capacity() {
    State state;
    for (char key = 'a'; key <= 'f'; ++key) CHECK(state.press(decode(std::string(1, key))) == Result::OK);
    const Report before = state.report();
    CHECK(state.press(decode("g", "alt")) == Result::CAPACITY);
    TapToken tap;
    CHECK(state.begin_tap(decode("g", "ctrl"), tap) == Result::CAPACITY);
    const Report after = state.report();
    CHECK(std::memcmp(&before, &after, sizeof(Report)) == 0);
    CHECK(state.begin_tap(decode("a", "ctrl"), tap) == Result::OK);
    state.finish_tap(tap);
    CHECK(state.report().modifiers == 0 && state.persistent_count() == 6);
}
static void state_cancellation() {
    State state;
    TapToken old, current;
    CHECK(state.begin_tap(decode("a", "ctrl"), old) == Result::OK);
    state.release_all();
    CHECK(state.begin_tap(decode("a", "ctrl"), current) == Result::OK);
    state.finish_tap(old);
    CHECK(has(state.report(), 4) && state.report().modifiers == 1);
    state.finish_tap(current);
    CHECK(!state.has_inputs());
    uint32_t generation = 0;
    CHECK(state.begin_text(generation));
    CHECK(state.text_current(generation));
    uint32_t other = 0;
    CHECK(!state.begin_text(other));
    CHECK(state.press(decode("a")) == Result::BUSY);
    state.release_all();
    CHECK(!state.text_current(generation));
    CHECK(state.begin_text(other));
    state.end_text(generation);
    CHECK(state.text_current(other));
    state.end_text(other);
    CHECK(state.press(decode("a")) == Result::OK);
    CHECK(!state.begin_text(other));
}
static void state_watchdog() {
    State state;
    StuckKeyWatchdog watchdog(500);
    TapToken tap;
    CHECK(state.begin_tap(decode("c", "ctrl"), tap) == Result::OK);
    sync_watchdog(watchdog, 0, state.input_count(), 1000);
    CHECK(watchdog.get_held_count() == 2);
    CHECK(!watchdog.check_timeout(1499));
    CHECK(watchdog.check_timeout(1500)); // Abandoned TAP participates in the real watchdog.
    state.release_all();
    CHECK(!state.finish_tap(tap) && !state.has_inputs());
    CHECK(state.press(decode("ctrl")) == Result::OK);
    sync_watchdog(watchdog, 0, state.input_count(), 2000);
    const unsigned before = state.input_count();
    CHECK(state.press(decode("ctrl")) == Result::OK);
    sync_watchdog(watchdog, before, state.input_count(), 2100);
    CHECK(watchdog.get_held_count() == 1);
    CHECK(state.release(decode("ctrl")) == Result::OK);
    sync_watchdog(watchdog, before, state.input_count(), 2200);
    CHECK(watchdog.get_held_count() == 0);
}
int main(int argc, char **argv) {
    CHECK(argc >= 2);
    const std::string name(argv[1]);
    if (name == "decode") {
        CHECK(argc == 4);
        const std::string hex(argv[3]);
        CHECK(hex.size() % 2 == 0);
        std::vector<uint8_t> bytes;
        for (size_t offset = 0; offset < hex.size(); offset += 2) bytes.push_back(static_cast<uint8_t>(std::strtoul(hex.substr(offset, 2).c_str(), nullptr, 16)));
        Command command;
        CHECK(parse(static_cast<uint8_t>(std::strtoul(argv[2], nullptr, 0)), bytes.data(), bytes.size(), command));
        std::cout << unsigned(command.key) << ' ' << unsigned(command.modifiers) << ' ' << command.hold_ms << '\n';
        return 0;
    }
    if (name == "parser_names") parser_names();
    else if (name == "parser_legacy") parser_legacy();
    else if (name == "parser_rejects") parser_rejects();
    else if (name == "state_persistent") state_persistent();
    else if (name == "state_taps") state_taps();
    else if (name == "state_capacity") state_capacity();
    else if (name == "state_counter_capacity") state_counter_capacity();
    else if (name == "state_cancellation") state_cancellation();
    else if (name == "state_watchdog") state_watchdog();
    else CHECK(false);
    std::cout << "PASS " << name << '\n';
}
