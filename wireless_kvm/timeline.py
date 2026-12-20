"""Pure HID timeline compilation. Delays are after acknowledgement, in milliseconds."""
from dataclasses import dataclass
import math
import random
import struct
from types import MappingProxyType

from kvm.keys import parse_combo_for_layout, text_to_steps
from wireless_kvm.sequence_wire import valid_report


@dataclass(frozen=True)
class Step:
    op: str
    report: bytes
    delay_ms: int = 0


@dataclass(frozen=True)
class Profile:
    rollover: bool = False
    key_hold: int = 12
    key_gap: int = 8
    click_hold: int = 30
    click_gap: int = 60
    dwell: int = 30
    human: bool = False


PROFILES = MappingProxyType({
    "robotic": Profile(True, 0, 0, 12, 30, 0),
    "normal": Profile(),
    "human": Profile(key_hold=90, key_gap=125, click_hold=90, click_gap=115, dwell=100, human=True),
})


def _point(x, y):
    if any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in (x, y)):
        raise ValueError("Coordinates must be finite numbers from 0 to 1")
    return x, y


def _keyboard(mods, keys):
    keys = list(dict.fromkeys(keys))
    if len(keys) > 6:
        raise ValueError("At most six non-modifier keys may be held")
    return bytes([mods, 0, *keys, *([0] * (6 - len(keys)))])


class Compiler:
    def __init__(self, profile, *, layout, seed=None, keyboard=bytes(8), buttons=0, pointer=None, report_ms=0):
        if isinstance(profile, str):
            try:
                profile = PROFILES[profile]
            except KeyError:
                raise ValueError("Unknown profile") from None
        if not isinstance(profile, Profile) or layout not in ("us", "fr"):
            raise ValueError("Invalid profile or layout")
        if type(report_ms) not in (int, float) or not math.isfinite(report_ms) or report_ms < 0:
            raise ValueError("report_ms must be a finite nonnegative number")
        if (not isinstance(keyboard, bytes) or len(keyboard) != 8 or type(buttons) is not int
                or not 0 <= buttons <= 7 or not valid_report(keyboard + bytes([buttons, 0, 0, 0]))):
            raise ValueError("Invalid initial HID state")
        self.profile, self.layout = profile, layout
        self.report_ms = report_ms if profile.human else 0
        self.keyboard, self.buttons = keyboard, buttons
        self.pointer = _point(*pointer) if pointer is not None else None
        self._random = random.Random(seed)

    def _step(self, op, report, delay=0):
        return Step(op, report, max(0, round(delay - self.report_ms)))

    def _report(self, *, keyboard=None, buttons=None, wheel=0, delay=0):
        return self._step("relative", (self.keyboard if keyboard is None else keyboard)
                         + struct.pack("Bbbb", self.buttons if buttons is None else buttons, 0, 0, wheel), delay)

    def hold(self, combo):
        mods, keys = parse_combo_for_layout(combo, self.layout)
        self.keyboard = _keyboard(self.keyboard[0] | mods, [*filter(None, self.keyboard[2:]), *keys])
        return [self._report()]

    def release(self, combo=None):
        if combo is None:
            self.keyboard, self.buttons = bytes(8), 0
        else:
            mods, keys = parse_combo_for_layout(combo, self.layout)
            self.keyboard = _keyboard(self.keyboard[0] & ~mods, [k for k in self.keyboard[2:] if k and k not in keys])
        return [self._report()]

    def key(self, combo, *, repeat=1):
        mods, keys = parse_combo_for_layout(combo, self.layout)
        if type(repeat) is not int or not 1 <= repeat <= 50:
            raise ValueError("repeat must be 1..50")
        pressed = _keyboard(self.keyboard[0] | mods, [*filter(None, self.keyboard[2:]), *keys])
        return [s for _ in range(repeat) for s in self._tap(pressed)]

    def _lognormal(self, center, spread, low, high):
        return round(max(low, min(high, self._random.lognormvariate(math.log(center), spread))))

    def _tap(self, keyboard, punctuation=""):
        if not self.profile.human:
            return [self._report(keyboard=keyboard, delay=self.profile.key_hold),
                    self._report(delay=self.profile.key_gap)]
        hold = self._lognormal(90, .18, 70, 120)
        interval = self._lognormal(215, .23, 150, 550)
        interval = round(interval * (1.8 if punctuation in ".!?" and punctuation else
                                     1.35 if punctuation.isspace() else 1))
        modifiers = _keyboard(keyboard[0], filter(None, self.keyboard[2:]))
        added = keyboard[0] & ~self.keyboard[0]
        lead = self._random.randint(30, 60) if added else 0
        lag = self._random.randint(15, 35) if added else 0
        steps = [self._report(keyboard=modifiers, delay=lead)] if added else []
        steps.append(self._report(keyboard=keyboard, delay=hold))
        if added:
            steps.append(self._report(keyboard=modifiers, delay=lag))
        steps.append(self._report(delay=max(8, interval - hold - lead - lag)))
        return steps

    def text(self, text):
        if not isinstance(text, str):
            raise ValueError("Text must be a string")
        raw, skipped, _ = text_to_steps(text, self.layout, "fast")
        if skipped:
            raise ValueError("Unsupported character for layout; nothing compiled")
        if any(self.keyboard) or self.buttons:
            raise ValueError("Release held input before typing")
        steps, previous = [], set()
        presses = []
        for char in text.replace("\r\n", "\n").replace("\r", "\n"):
            parts, _, _ = text_to_steps(char, self.layout, "fast")
            parts = [(m, k) for m, k, _ in parts if k]
            presses.extend((m, k, char if i == len(parts) - 1 else "") for i, (m, k) in enumerate(parts))
        for mods, keys, char in presses:
            if self.profile.rollover:
                if previous.intersection(keys):
                    steps.append(self._report())
                steps.append(self._report(keyboard=_keyboard(mods, keys)))
            else:
                steps.extend(self._tap(_keyboard(mods, keys), char))
            previous = set(keys)
        if steps and self.profile.rollover:
            steps.append(self._report())
        return steps

    def _button(self, button):
        if button not in ("left", "right", "middle"):
            raise ValueError("Unknown button")
        bit = {"left": 1, "right": 2, "middle": 4}[button]
        if self.buttons & bit:
            raise ValueError("Requested button is already held")
        return bit

    def move(self, x, y):
        target = _point(x, y)
        steps = []
        if self.profile.human and self.pointer is not None:
            start = self.pointer
            distance = math.dist(start, target)
            duration = 100 + 120 * math.log2(1 + distance / .035)
            end = target
            if distance > .35 and self._random.random() < .2:
                scale = self._random.uniform(.01, .025)
                end = tuple(max(0, min(1, b + (b-a) * scale)) for a, b in zip(start, target))
            steps.extend(self._path(start, end, duration))
            if end != target:
                steps.extend(self._path(end, target, 75))
        dwell = self._random.randint(60, 150) if self.profile.human else self.profile.dwell
        steps.append(self._step("absolute", struct.pack(">HH8x", round(x * 32767), round(y * 32767)), dwell))
        self.pointer = target
        return steps

    def _path(self, start, end, duration):
        # Cubic Bezier geometry with a minimum-jerk time parameter. Original implementation.
        dx, dy = end[0] - start[0], end[1] - start[1]
        bend1, bend2 = self._random.uniform(-.2, .2), self._random.uniform(-.2, .2)
        p1 = (start[0] + dx / 3 - dy * bend1, start[1] + dy / 3 + dx * bend1)
        p2 = (start[0] + 2 * dx / 3 - dy * bend2, start[1] + 2 * dy / 3 + dx * bend2)
        count = max(1, round(duration / self._random.randint(12, 20)))
        cadence = max(12, min(20, round(duration / count)))
        steps = []
        for index in range(1, count + 1):
            t = index / count
            u = 10 * t**3 - 15 * t**4 + 6 * t**5
            point = tuple((1-u)**3 * a + 3*(1-u)**2*u*b + 3*(1-u)*u*u*c + u**3*d
                          for a, b, c, d in zip(start, p1, p2, end))
            xy = [round(max(0, min(1, v)) * 32767) for v in point]
            steps.append(self._step("absolute", struct.pack(">HH8x", *xy), cadence))
        return steps

    def click(self, x, y, *, button="left", count=1):
        _point(x, y)
        bit = self._button(button)
        if type(count) is not int or not 1 <= count <= 50:
            raise ValueError("count must be 1..50")
        steps = self.move(x, y)
        for index in range(count):
            hold = self._random.randint(70, 110) if self.profile.human else self.profile.click_hold
            gap = self._random.randint(90, 140) if self.profile.human else self.profile.click_gap
            steps.extend([self._report(buttons=self.buttons | bit, delay=hold),
                          self._report(delay=gap if index + 1 < count else 0)])
        return steps

    def drag(self, x1, y1, x2, y2, *, button="left"):
        _point(x1, y1)
        _point(x2, y2)
        bit = self._button(button)
        steps = self.move(x1, y1)
        steps.append(self._report(buttons=self.buttons | bit, delay=self.profile.click_hold))
        self.buttons |= bit
        steps.extend(self.move(x2, y2))
        self.buttons &= ~bit
        steps.append(self._report())
        return steps

    def scroll(self, amount, *, x=None, y=None):
        if type(amount) is not int or not -127 <= amount <= 127:
            raise ValueError("Scroll must be -127..127")
        steps = self.move(x, y) if x is not None or y is not None else []
        return steps + [self._report(wheel=amount)]

    def wait(self, ms):
        if type(ms) is not int or ms < 0:
            raise ValueError("Wait must be a nonnegative integer")
        limit = 1000 if any(self.keyboard) or self.buttons else 10000
        steps = []
        while ms > limit:
            steps.append(self._report(delay=limit))
            ms -= limit
        steps.append(self._report(delay=ms))
        return steps
