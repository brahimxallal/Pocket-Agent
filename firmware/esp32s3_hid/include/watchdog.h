#pragma once

#include <stdint.h>
#include <stdbool.h>

/**
 * Stuck-key safety watchdog.
 *
 * Enforces a strict 500 ms timeout on held keys, modifier keys, and mouse buttons.
 * If no packet or release is received within the watchdog timeout, all inputs
 * are automatically released to prevent stuck keys or runaway clicks.
 */
class StuckKeyWatchdog {
private:
    uint32_t timeout_ms;
    uint32_t last_activity_ms;
    uint32_t held_inputs_count;

public:
    explicit StuckKeyWatchdog(uint32_t timeout = 500)
        : timeout_ms(timeout), last_activity_ms(0), held_inputs_count(0) {}

    void on_input_held(uint32_t now_ms) {
        held_inputs_count++;
        last_activity_ms = now_ms;
    }

    void on_input_pressed(uint32_t now_ms) {
        on_input_held(now_ms);
    }

    void on_input_released() {
        if (held_inputs_count > 0) {
            held_inputs_count--;
        }
    }

    void feed(uint32_t now_ms) {
        last_activity_ms = now_ms;
    }

    void release_all() {
        held_inputs_count = 0;
    }

    void disarm() {
        held_inputs_count = 0;
    }

    bool check_timeout(uint32_t now_ms) {
        if (held_inputs_count == 0) {
            return false;
        }
        if (now_ms - last_activity_ms >= timeout_ms) {
            held_inputs_count = 0;
            return true; // Watchdog engaged: triggers release_all
        }
        return false;
    }

    bool is_held() const { return held_inputs_count > 0; }
    uint32_t get_held_count() const { return held_inputs_count; }
    uint32_t get_timeout_ms() const { return timeout_ms; }
    void set_timeout_ms(uint32_t timeout) { timeout_ms = timeout; }
};
