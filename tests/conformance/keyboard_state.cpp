// Runs the firmware's own keyboard contract (keyboard_contract.h from the Pocket HID firmware, found
// through -I) on lines "opcode_hex payload_hex" (payload "-" = empty), keeping one State across lines.
// Opcode 02 is RELEASE_ALL. Prints "STATUS modifiers_hex key_hex..." after every line, where STATUS
// is what main.cpp answers (OK, ERR_KEYBOARD, ERR_BUSY, ERR_KEY_CAPACITY) and the rest is the USB
// keyboard report. A KEY_TAP is begun and finished at once, so its report is the settled state.
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#include "keyboard_contract.h"

using namespace pockethid_keyboard;

static std::vector<uint8_t> unhex(const char *s) {
    std::vector<uint8_t> out;
    if (std::strcmp(s, "-") == 0) return out;
    for (size_t i = 0; s[i] && s[i + 1]; i += 2) {
        unsigned v = 0;
        std::sscanf(s + i, "%2x", &v);
        out.push_back(static_cast<uint8_t>(v));
    }
    return out;
}

static const char *status_of(Result result) {
    switch (result) {
        case Result::OK: return "OK";
        case Result::BUSY: return "ERR_BUSY";
        case Result::CAPACITY: return "ERR_KEY_CAPACITY";
        default: return "ERR_KEYBOARD";
    }
}

int main() {
    State state;
    char op[16], hex[1100];
    while (std::scanf("%15s %1099s", op, hex) == 2) {
        const unsigned opcode = static_cast<unsigned>(std::strtoul(op, nullptr, 16));
        const std::vector<uint8_t> data = unhex(hex);
        const char *status = "OK";
        if (opcode == CMD_RELEASE_ALL) {
            state.release_all();
        } else {
            Command command = {0, 0, 0};
            if (!parse(static_cast<uint8_t>(opcode), data.data(), data.size(), command)) {
                status = "ERR_KEYBOARD";
            } else if (opcode == CMD_KEY_PRESS) {
                status = status_of(state.press(command));
            } else if (opcode == CMD_KEY_RELEASE) {
                status = status_of(state.release(command));
            } else {
                TapToken token;
                const Result result = state.begin_tap(command, token);
                status = status_of(result);
                if (result == Result::OK) state.finish_tap(token);
            }
        }
        const Report report = state.report();
        std::printf("%s %02x", status, report.modifiers);
        for (uint8_t key : report.keys) {
            if (key) std::printf(" %02x", key);
        }
        std::printf("\n");
    }
    return 0;
}
