// One button, four gestures. Polled from the UI tick (every 10 ms), so it never blocks.
//   single: a click (< 700 ms) with no second click starting within 350 ms of its release
//   double: a second click starting within 350 ms of the first release (reported on the second press)
//   hold:   pressed >= 700 ms and released before 2500 ms (reported on release)
//   long:   pressed >= 2500 ms (reported the moment it reaches 2500 ms)
// In "ask mode" a hold is reported the moment it reaches 700 ms, so approving needs no release
// timing. Each press yields at most one gesture, except that a press still down at 2500 ms
// always reports long (once), even after its hold answered an ask or a new ask reset it:
// long means stop, and a stop must get through whatever the screen shows.
#pragma once
#include <stdbool.h>
#include <stdint.h>

#define GATE_CLICK_GAP_MS 350
#define GATE_HOLD_MS 700
#define GATE_LONG_MS 2500

typedef enum { GESTURE_NONE, GESTURE_SINGLE, GESTURE_DOUBLE, GESTURE_HOLD, GESTURE_LONG } gate_gesture_t;

void gate_button_init(uint8_t pin);
// Call every tick with the time in ms. Returns at most one gesture.
gate_gesture_t gate_button_poll(int64_t now_ms, bool ask_mode);
// Drop any press in progress and any waiting click: the next gesture must start from a fresh press.
void gate_button_reset(void);
// How long the current, still-unused press has lasted (0 when released or used up).
int gate_button_press_ms(int64_t now_ms);
const char *gate_gesture_name(gate_gesture_t g);
