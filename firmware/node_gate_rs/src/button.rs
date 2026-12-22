//! One button, four gestures. Polled from the UI tick (every 10 ms), so it never blocks.
//!   single: a click (< 700 ms) with no second click starting within 350 ms of its release
//!   double: a second click starting within 350 ms of the first release (reported on the second press)
//!   hold:   pressed >= 700 ms and released before 2500 ms (reported on release)
//!   long:   pressed >= 2500 ms (reported the moment it reaches 2500 ms)
//! In "ask mode" a hold is reported the moment it reaches 700 ms, so approving needs no release
//! timing. Each press yields at most one gesture, except that a press still down at 2500 ms
//! always reports long (once), even after its hold answered an ask or a new ask reset it:
//! long means stop, and a stop must get through whatever the screen shows.

pub const CLICK_GAP_MS: i64 = 350;
pub const HOLD_MS: i64 = 700;
pub const LONG_MS: i64 = 2500;

/// Three equal 10 ms samples in a row: a glitch under ~25 ms is ignored.
const DEBOUNCE_SAMPLES: u32 = 3;

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum Gesture {
    None,
    Single,
    Double,
    Hold,
    Long,
}

impl Gesture {
    pub fn name(self) -> &'static str {
        match self {
            Gesture::Single => "single",
            Gesture::Double => "double",
            Gesture::Hold => "hold",
            Gesture::Long => "long",
            Gesture::None => "none",
        }
    }
}

/// The gesture logic alone, fed with the raw pin level, so it can be checked off the board.
pub struct Gestures {
    raw_last: bool,
    down: bool,
    same: u32,
    press_at: i64,       // when the current press started
    used: bool,          // the current press already produced its gesture (or was reset)
    click_waiting: bool, // a short click was released and may become a double
    click_at: i64,       // when that click was released
    long_sent: bool,     // the current press already reported long (or began before boot)
}

impl Default for Gestures {
    fn default() -> Self {
        Self {
            raw_last: false,
            down: false,
            same: 0,
            press_at: 0,
            used: true, // a button held at boot counts for nothing
            click_waiting: false,
            click_at: 0,
            long_sent: true,
        }
    }
}

impl Gestures {
    /// Drop any press in progress and any waiting click: the next gesture must start from a
    /// fresh press.
    pub fn reset(&mut self) {
        self.used = true;
        self.click_waiting = false;
    }

    /// How long the current, still-unused press has lasted (0 when released or used up).
    pub fn press_ms(&self, now_ms: i64) -> i64 {
        if self.down && !self.used {
            now_ms - self.press_at
        } else {
            0
        }
    }

    /// `pressed` is the raw level (true while the button is down). Returns at most one gesture.
    pub fn poll(&mut self, pressed: bool, now_ms: i64, ask_mode: bool) -> Gesture {
        self.same = if pressed == self.raw_last { self.same + 1 } else { 0 };
        self.raw_last = pressed;
        let was = self.down;
        if self.same >= DEBOUNCE_SAMPLES - 1 {
            self.down = pressed;
        }

        if self.down && !was {
            // press edge
            self.long_sent = false;
            self.press_at = now_ms; // a long second click of a double still times from its own edge
            if self.click_waiting && now_ms - self.click_at <= CLICK_GAP_MS {
                self.click_waiting = false;
                self.used = true;
                return Gesture::Double;
            }
            self.click_waiting = false;
            self.used = false;
            return Gesture::None;
        }
        if self.down {
            // still held
            if !self.long_sent && now_ms - self.press_at >= LONG_MS {
                // long is stop: reported even for a press that already answered or was reset
                self.long_sent = true;
                self.used = true;
                return Gesture::Long;
            }
            if self.used {
                return Gesture::None;
            }
            let d = now_ms - self.press_at;
            if ask_mode && d >= HOLD_MS {
                self.used = true;
                return Gesture::Hold;
            }
            return Gesture::None; // long at LONG_MS is reported above
        }
        if was {
            // release edge
            if self.used {
                self.used = false;
                return Gesture::None;
            }
            let d = now_ms - self.press_at;
            if d >= HOLD_MS {
                return Gesture::Hold; // only reached outside ask mode
            }
            self.click_waiting = true;
            self.click_at = now_ms;
            return Gesture::None;
        }
        if self.click_waiting && now_ms - self.click_at > CLICK_GAP_MS {
            self.click_waiting = false;
            return Gesture::Single;
        }
        Gesture::None
    }
}
