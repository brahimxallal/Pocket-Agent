"""Pure synthetic timeline contracts; no devices or clocks."""
import struct

import pytest

from wireless_kvm.sequence_wire import valid_absolute, valid_report
from wireless_kvm.timeline import Compiler, PROFILES, Step
from kvm.keys import LAYOUTS, text_to_steps


def valid(steps):
    for step in steps:
        assert isinstance(step, Step)
        assert (valid_report if step.op == "relative" else valid_absolute)(step.report)
        assert type(step.delay_ms) is int and 0 <= step.delay_ms <= 10000


@pytest.mark.parametrize("profile", ["robotic", "normal", "human"])
def test_state_and_full_reports(profile):
    c = Compiler(profile, layout="fr", seed=7)
    assert profile in PROFILES and c.keyboard == bytes(8) and c.buttons == 0
    held = c.hold("ctrl+a")
    valid(held)
    assert held[-1].report[:8] == c.keyboard and c.keyboard[0] == 1
    steps = c.scroll(-3)
    valid(steps)
    assert steps[-1].report[:8] == c.keyboard and steps[-1].report[-1] == 253
    steps = c.release("a")
    assert c.keyboard == bytes([1]) + bytes(7)
    steps += c.release()
    assert c.keyboard == bytes(8) and steps[-1].report == bytes(12)
    valid(c.key("shift+Tab", repeat=2))
    assert c.keyboard == bytes(8)


@pytest.mark.parametrize("profile", ["robotic", "normal"])
def test_pointer_click_drag_and_state(profile):
    c = Compiler(profile, layout="us")
    c.hold("ctrl")
    steps = c.click(.25, .75)
    valid(steps)
    assert len(steps) == 3
    assert steps[0].report == struct.pack(">HH8x", round(.25 * 32767), round(.75 * 32767))
    assert steps[1].report[:8] == c.keyboard and steps[1].report[8] == 1
    assert steps[-1].report[8] == c.buttons == 0
    assert c.pointer == (.25, .75)
    assert steps[1].delay_ms == (12 if profile == "robotic" else 30)
    steps = c.drag(.1, .2, .8, .9, button="right")
    valid(steps)
    assert c.pointer == (.8, .9) and c.buttons == 0
    assert any(s.op == "relative" and s.report[8] == 2 for s in steps)
    assert all(s.report[0] == 1 for s in steps if s.op == "relative")


@pytest.mark.parametrize("call", [lambda c: c.move(-.1, 0), lambda c: c.move(float("nan"), 0),
    lambda c: c.click(0, 0, button="bad"), lambda c: c.key("bad-key"),
    lambda c: c.key("a", repeat=0), lambda c: c.wait(-1)])
def test_invalid_arguments_preserve_state(call):
    c = Compiler("robotic", layout="us")
    with pytest.raises(ValueError):
        call(c)
    assert c.keyboard == bytes(8) and c.buttons == 0 and c.pointer is None


def test_initial_state_is_validated():
    for kwargs in ({"keyboard": bytes(7)}, {"buttons": 8}, {"pointer": (2, 0)}):
        with pytest.raises(ValueError):
            Compiler("robotic", layout="us", **kwargs)
    with pytest.raises(ValueError):
        Compiler("bad", layout="us")
    with pytest.raises(ValueError):
        Compiler("robotic", layout="bad")


def decoded_text(steps, layout):
    """Decode newly pressed keys through the existing layout, including dead-key pairs."""
    entries = {}
    for ch in LAYOUTS[layout]:
        raw, skipped, _ = text_to_steps(ch, layout, "fast")
        assert not skipped
        events = tuple((m, tuple(k)) for m, k, _ in raw if k)
        entries.setdefault(events, ch)
    events, previous = [], set()
    for step in steps:
        if step.op != "relative":
            continue
        keys = set(filter(None, step.report[2:8]))
        for key in step.report[2:8]:
            if key and key not in previous:
                events.append((step.report[0], (key,)))
        previous = keys
    result, i = [], 0
    while i < len(events):
        pair = tuple(events[i:i+2])
        if len(pair) == 2 and pair in entries:
            result.append(entries[pair])
            i += 2
        else:
            result.append(entries[(events[i],)])
            i += 1
    return "".join(result)


@pytest.mark.parametrize("profile", ["robotic", "normal", "human"])
@pytest.mark.parametrize("layout,text", [("us", 'Hello ll aA !@#{}'),
    ("fr", 'Allô ll aA é€@#{} âÊïÑ ¨~`!?')])
def test_text_roundtrip(profile, layout, text):
    c = Compiler(profile, layout=layout, seed=11)
    steps = c.text(text)
    valid(steps)
    assert decoded_text(steps, layout) == text
    assert steps[-1].report == bytes(12) and c.keyboard == bytes(8)


@pytest.mark.parametrize("text,expected", [("abcdef", 7), ("ll", 4), ("aA", 4), ("AbC!", 5)])
def test_robotic_rollover_report_count(text, expected):
    steps = Compiler("robotic", layout="us").text(text)
    assert len(steps) == expected
    assert all(s.delay_ms == 0 for s in steps)
    assert decoded_text(steps, "us") == text


def test_text_prevalidation_and_held_state():
    c = Compiler("robotic", layout="fr")
    with pytest.raises(ValueError):
        c.text("valid prefix🙂")
    assert c.keyboard == bytes(8)
    c.hold("ctrl")
    with pytest.raises(ValueError):
        c.text("a")
    assert c.keyboard[0] == 1


@pytest.mark.parametrize("held", [False, True])
def test_wait_keepalives(held):
    from wireless_kvm.sequence_wire import WireStep, encode_sequence, OP_REPORT
    c = Compiler("robotic", layout="us")
    if held:
        c.hold("shift+a")
    steps = c.wait(23001)
    valid(steps)
    assert sum(s.delay_ms for s in steps) == 23001
    assert all(s.delay_ms <= (1000 if held else 10000) for s in steps)
    assert all(s.report[:8] == c.keyboard for s in steps)
    encode_sequence("a" * 32, 1, [WireStep(OP_REPORT, s.report, s.delay_ms) for s in steps], initially_held=held)


def test_human_seed_and_global_random_independence():
    import random
    state = random.getstate()
    def generate(seed):
        c = Compiler("human", layout="fr", seed=seed, pointer=(.1, .1))
        return c.text("A € llaA. ") + c.move(.9, .8) + c.click(.5, .5, count=2)
    assert generate(5) == generate(5)
    assert generate(5) != generate(6)
    assert random.getstate() == state


def test_human_typing_modifiers_and_timing():
    c = Compiler("human", layout="fr", seed=13)
    steps = c.text("A€ abcdefghijklmnopqrstuvwxyz. ")
    valid(steps)
    assert steps[0].report[0] == 2 and not any(steps[0].report[2:8])
    assert 30 <= steps[0].delay_ms <= 60
    assert steps[1].report[2] and 70 <= steps[1].delay_ms <= 120
    assert steps[2].report[0] == 2 and not any(steps[2].report[2:8])
    key_holds = [s.delay_ms for s in steps if any(s.report[2:8])]
    assert all(70 <= ms <= 120 for ms in key_holds)
    assert len(set(key_holds)) > 3
    assert 150 < sum(s.delay_ms for s in steps) / 30 < 400
    assert max(s.delay_ms for s in steps) <= 1000
    assert decoded_text(steps, "fr") == "A€ abcdefghijklmnopqrstuvwxyz. "


def test_human_pointer_curvature_cadence_fitts_and_dwell():
    c = Compiler("human", layout="us", seed=12, pointer=(.1, .1))
    steps = c.move(.8, .8)
    valid(steps)
    assert len(steps) > 10
    points = [struct.unpack(">HH8x", s.report) for s in steps]
    assert points[-1] == (round(.8 * 32767),) * 2
    assert any(x != y for x, y in points[:-1])
    assert all(12 <= s.delay_ms <= 20 for s in steps[:-1])
    assert 60 <= steps[-1].delay_ms <= 150
    assert 300 < sum(s.delay_ms for s in steps) < 1500
    near = Compiler("human", layout="us", seed=12, pointer=(.1, .1)).move(.12, .12)
    assert sum(s.delay_ms for s in near) < sum(s.delay_ms for s in steps)
    assert c.pointer == (.8, .8)


def test_human_click_ranges_and_wire_validity():
    from wireless_kvm.sequence_wire import WireStep, encode_sequence, OP_REPORT, OP_ABSOLUTE
    for seed in range(20):
        c = Compiler("human", layout="us", seed=seed, pointer=(.1, .1))
        steps = c.click(.9, .9, count=2)
        pressed = [s for s in steps if s.op == "relative" and s.report[8]]
        released = [s for s in steps if s.op == "relative" and not s.report[8]]
        assert all(70 <= s.delay_ms <= 110 for s in pressed)
        assert 90 <= released[0].delay_ms <= 140
        encode_sequence("a" * 32, 1, [WireStep(OP_REPORT if s.op == "relative" else OP_ABSOLUTE,
                        s.report, s.delay_ms) for s in steps])


@pytest.mark.parametrize("profile", ["robotic", "normal", "human"])
@pytest.mark.parametrize("report_ms", [4, 18, 150])
def test_report_link_time_compensation(profile, report_ms):
    def generate(cost):
        c = Compiler(profile, layout="fr", seed=19, report_ms=cost)
        steps = (c.text("A€â ll aA") + c.key("ctrl+shift+a") + c.move(.2, .1)
                 + c.click(.8, .9, count=2) + c.drag(.1, .2, .5, .6)
                 + c.hold("ctrl+a") + c.scroll(-3) + c.wait(2300) + c.release())
        valid(steps)
        return steps, (c.keyboard, c.buttons, c.pointer)
    baseline, state = generate(0)
    adjusted, adjusted_state = generate(report_ms)
    assert state == adjusted_state
    assert [(s.op, s.report) for s in baseline] == [(s.op, s.report) for s in adjusted]
    deduction = report_ms if profile == "human" else 0
    assert [s.delay_ms for s in adjusted] == [max(0, s.delay_ms - deduction) for s in baseline]


@pytest.mark.parametrize("report_ms", [-1, float("nan"), float("inf"), True, "18"])
def test_invalid_link_cost_is_rejected(report_ms):
    with pytest.raises(ValueError):
        Compiler("human", layout="us", report_ms=report_ms)


@pytest.mark.parametrize("char,usage", [("a", 0x14), ("q", 0x04), ("z", 0x1a), ("w", 0x1d),
                                       ("m", 0x33), (",", 0x10), (";", 0x36), (":", 0x37)])
def test_french_shortcuts_use_unmodified_target_character(char, usage):
    from kvm.keys import parse_combo
    combo = "ctrl+" + char
    c = Compiler("robotic", layout="fr")
    assert c.key(combo)[0].report[:8] == bytes([1, 0, usage]) + bytes(5)
    assert c.hold(combo)[0].report[:8] == c.keyboard == bytes([1, 0, usage]) + bytes(5)
    assert c.release(combo)[0].report == bytes(12) and c.keyboard == bytes(8)
    # Explicit Shift is preserved rather than inferred from the character.
    assert c.key("ctrl+shift+" + char)[0].report[0] == 3
    u = Compiler("robotic", layout="us")
    mods, keys = parse_combo(combo)
    assert u.key(combo)[0].report[:8] == bytes([mods, 0, *keys]) + bytes(6-len(keys))


@pytest.mark.parametrize("combo", ["ctrl+c", "gui+r", "ctrl+shift+esc", "alt+f4", "enter", "f5", "up",
                                  "delete", "ctrl+1", "ctrl+?", "ctrl+@", "ctrl+KeyA", "ctrl+semicolon"])
def test_layout_shortcuts_preserve_named_and_modified_characters(combo):
    fr, us = (Compiler("robotic", layout=layout) for layout in ("fr", "us"))
    assert fr.key(combo) == us.key(combo)
    assert fr.hold(combo) == us.hold(combo)
    assert fr.release(combo) == us.release(combo)
