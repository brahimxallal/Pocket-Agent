#include "gate_button.h"
#include "driver/gpio.h"

#define DEBOUNCE_SAMPLES 3      // three equal 10 ms samples in a row: a glitch under ~25 ms is ignored

static uint8_t s_pin;
static bool s_raw_last, s_down;
static int s_same;
static int64_t s_press_at;      // when the current press started
static bool s_used;             // the current press already produced its gesture (or was reset)
static bool s_click_waiting;    // a short click was released and may become a double
static int64_t s_click_at;      // when that click was released
static bool s_long_sent;        // the current press already reported long (or began before boot)

void gate_button_init(uint8_t pin) {
    s_pin = pin;
    gpio_config_t io = {
        .pin_bit_mask = 1ULL << pin,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    gpio_config(&io);
    s_raw_last = s_down = false;
    s_same = 0;
    s_used = true;              // a button held at boot counts for nothing
    s_long_sent = true;
    s_click_waiting = false;
}

void gate_button_reset(void) {
    s_used = true;
    s_click_waiting = false;
}

int gate_button_press_ms(int64_t now_ms) {
    return s_down && !s_used ? (int)(now_ms - s_press_at) : 0;
}

gate_gesture_t gate_button_poll(int64_t now_ms, bool ask_mode) {
    bool raw = gpio_get_level(s_pin) == 0;       // active low
    s_same = raw == s_raw_last ? s_same + 1 : 0;
    s_raw_last = raw;
    bool was = s_down;
    if (s_same >= DEBOUNCE_SAMPLES - 1) s_down = raw;

    if (s_down && !was) {                           // press edge
        s_long_sent = false;
        s_press_at = now_ms;    // a long second click of a double still times from its own edge
        if (s_click_waiting && now_ms - s_click_at <= GATE_CLICK_GAP_MS) {
            s_click_waiting = false;
            s_used = true;
            return GESTURE_DOUBLE;
        }
        s_click_waiting = false;
        s_used = false;
        return GESTURE_NONE;
    }
    if (s_down) {                                   // still held
        int64_t d = now_ms - s_press_at;
        // Long is stop: reported even for a press that already answered an ask or was reset.
        if (!s_long_sent && d >= GATE_LONG_MS) { s_long_sent = true; s_used = true; return GESTURE_LONG; }
        if (s_used) return GESTURE_NONE;
        if (ask_mode && d >= GATE_HOLD_MS) { s_used = true; return GESTURE_HOLD; }
        return GESTURE_NONE;                        // long at GATE_LONG_MS is reported above
    }
    if (was) {                                      // release edge
        if (s_used) { s_used = false; return GESTURE_NONE; }
        int64_t d = now_ms - s_press_at;
        if (d >= GATE_HOLD_MS) return GESTURE_HOLD; // only reached outside ask mode
        s_click_waiting = true;
        s_click_at = now_ms;
        return GESTURE_NONE;
    }
    if (s_click_waiting && now_ms - s_click_at > GATE_CLICK_GAP_MS) {
        s_click_waiting = false;
        return GESTURE_SINGLE;
    }
    return GESTURE_NONE;
}

const char *gate_gesture_name(gate_gesture_t g) {
    switch (g) {
    case GESTURE_SINGLE: return "single";
    case GESTURE_DOUBLE: return "double";
    case GESTURE_HOLD: return "hold";
    case GESTURE_LONG: return "long";
    default: return "none";
    }
}
