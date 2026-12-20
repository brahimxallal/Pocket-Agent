"""The HID link against the fake ESP32 v2 over UDP on 127.0.0.1 (temp config, never the real board)."""

import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from fake_esp32 import FakeEsp32, FakeEsp32Udp, names_from_map  # noqa: E402

from kvm.config import Config  # noqa: E402
from kvm.link import Link  # noqa: E402

MAP = HERE / "test_map.json"
NAMES = names_from_map(MAP)
TIMING = {"ack_timeout_ms": 40, "max_retries": 4, "keepalive_ms": 200, "ping_ms": 1000}
HID_COMMANDS = {"key_press", "key_release", "mouse_move_abs", "mouse_button", "mouse_click", "mouse_scroll",
                "mouse_move_rel", "release_all"}


def px(value):
    return round(min(max(value, 0.0), 1.0) * 32767)


def wait_for(predicate, timeout=3.0, step=0.01):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(step)
    return predicate()


def key_events(states):
    """The press/release changes a target should see for a series of (mods, keys) states."""
    held, events = set(), []
    for mods, keys in states:
        want = {0xE0 + bit for bit in range(8) if mods & (1 << bit)} | set(keys)
        events += [("release", u) for u in sorted(held - want, key=lambda u: (u >= 0xE0, u))]
        events += [("press", u) for u in sorted(want - held, key=lambda u: (u < 0xE0, u))]
        held = want
    return events


class LinkHarness:
    def __init__(self, verified=True, drop_every=0, delay_ms=0.0, timing=None, drop_reply_every=0,
                 watchdog=False):
        self.tmp = tempfile.mkdtemp()
        map_path = Path(self.tmp) / "map.json"
        data = json.loads(MAP.read_text(encoding="utf-8"))
        data["verified"] = verified
        map_path.write_text(json.dumps(data), encoding="utf-8")
        self.device = FakeEsp32(NAMES, drop_every=drop_every, drop_reply_every=drop_reply_every,
                                watchdog=watchdog)
        self.udp = FakeEsp32Udp(self.device, delay_ms=delay_ms)
        self.udp.start()
        self.config = Config(Path(self.tmp) / "config.json")
        self.config.update(
            {"protocol": "pockethid", "transport": "udp", "udp_host": "127.0.0.1", "udp_port": self.udp.port,
             "map_file": str(map_path), "firmware_dir": ""},
            timing or dict(TIMING),
        )
        self.messages = []
        self.link = Link(self.config, self.messages.append, Path(self.tmp) / "state.json")
        self.link.start()

    def ops(self, name=None):
        return self.device.commands(name)

    def hid_ops(self):
        return [(n, p) for n, p in self.device.commands() if n in HID_COMMANDS]

    def kb(self, mods=0, keys=()):
        self.link.submit({"op": "kb", "mods": mods, "keys": list(keys)})

    def move(self, x, y, buttons=0):
        self.link.submit({"op": "ma", "x": x, "y": y, "buttons": buttons})

    def close(self):
        self.link.shutdown()
        self.udp.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.h = None

    def tearDown(self):
        if self.h:
            self.h.close()

    def start(self, **kw):
        self.h = LinkHarness(**kw)
        self.assertTrue(wait_for(lambda: self.h.link.status()["state"] == "up"), self.h.link.status())
        return self.h

    # -- connection -------------------------------------------------------------------------
    def test_comes_up_and_measures_reply_time(self):
        h = self.start()
        st = h.link.status()
        self.assertTrue(st["hid"])
        self.assertIsNotNone(st["rtt"])
        self.assertEqual(st["protocol"], "pockethid")
        self.assertFalse(st["killed"])

    def test_starts_from_a_known_state_with_release_all(self):
        h = self.start()
        self.assertTrue(wait_for(lambda: h.ops("release_all")))
        self.assertEqual(h.hid_ops()[0], ("release_all", b""))  # before any key or pointer command

    def test_no_device_reports_no_reply(self):
        tmp = tempfile.mkdtemp()
        try:
            config = Config(Path(tmp) / "config.json")
            config.update({"udp_host": "127.0.0.1", "udp_port": 9, "map_file": str(MAP), "firmware_dir": ""},
                          {"ping_ms": 200, "ack_timeout_ms": 30})
            link = Link(config, lambda m: None, Path(tmp) / "state.json")
            link.start()
            self.assertTrue(wait_for(lambda: link.status()["state"] in ("no_reply", "error"), timeout=4))
            link.shutdown()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # -- keyboard ---------------------------------------------------------------------------
    def test_shift_a_is_held_then_released(self):
        h = self.start()
        h.kb(0x02, [4])
        self.assertTrue(wait_for(lambda: h.device.keys == {0xE1, 0x04}), h.device.keys)
        self.assertEqual(h.device.report, (0x02, (4,)))
        h.kb()
        self.assertTrue(wait_for(lambda: not h.device.keys))
        self.assertEqual(h.device.key_events, [("press", 0xE1), ("press", 4), ("release", 4), ("release", 0xE1)])
        self.assertEqual(h.device.violations, [])

    def test_key_transitions_arrive_in_order(self):
        h = self.start()
        states = []
        for i in range(60):
            keys = [4 + (i % 20)] if i % 2 == 0 else []
            states.append((0x02 if i % 4 == 0 else 0, keys))
            h.kb(*states[-1])
        expected = key_events(states)
        self.assertTrue(wait_for(lambda: len(h.device.key_events) >= len(expected)))
        self.assertEqual(h.device.key_events, expected)
        self.assertEqual(h.hid_ops()[0], ("release_all", b""))  # resync on connect

    def test_loss_is_retransmitted_and_never_executed_twice(self):
        h = self.start(drop_every=3, drop_reply_every=4)
        states = []
        for i in range(30):
            states += [(0, [4 + i]), (0, [])]
        for state in states:
            h.kb(*state)
        expected = key_events(states)
        self.assertTrue(wait_for(lambda: len(h.device.key_events) >= len(expected), timeout=8))
        time.sleep(0.2)
        self.assertEqual(h.device.key_events, expected)
        self.assertEqual(len(set(h.device.seqs)), len(h.device.seqs))  # no sequence number ran twice
        self.assertGreater(h.link.counters["retransmits"], 0)
        self.assertGreater(h.device.count("DUPLICATE_SUPPRESSED"), 0)  # a lost reply was retransmitted
        self.assertEqual(h.device.keys, set())

    def test_held_key_is_refreshed_for_the_firmware_watchdog(self):
        h = self.start(watchdog=True)
        h.kb(0x01, [4])
        self.assertTrue(wait_for(lambda: h.device.keys == {0xE0, 4}))
        end = time.monotonic() + 1.4  # almost three watchdog periods
        while time.monotonic() < end:
            self.assertEqual(h.device.keys, {0xE0, 4})
            time.sleep(0.05)
        self.assertEqual(h.device.watchdog_trips, 0)
        presses = [p for n, p in h.ops("key_press") if p == b"\x04"]
        self.assertGreaterEqual(len(presses), 4)  # the press plus re-presses at least every 200 ms
        self.assertEqual(h.device.key_events, [("press", 0xE0), ("press", 4)])  # re-presses change nothing
        h.link.submit({"op": "release"})
        self.assertTrue(wait_for(lambda: not h.device.keys))
        self.assertTrue(wait_for(lambda: h.device.release_all_count >= 2))  # connect + this one
        count = len(h.ops("key_press"))
        time.sleep(0.5)
        self.assertEqual(len(h.ops("key_press")), count)  # nothing held: no refresh

    def test_without_refresh_the_watchdog_would_release(self):
        h = self.start(watchdog=True, timing={"ack_timeout_ms": 40, "max_retries": 4, "keepalive_ms": 400,
                                              "ping_ms": 1000})
        h.kb(0, [4])
        self.assertTrue(wait_for(lambda: h.device.keys == {4}))
        with h.device.lock:
            h.device.drop_names = {"key_press"}  # the refreshes are lost (the key itself arrived already)
        self.assertTrue(wait_for(lambda: h.device.watchdog_trips >= 1, timeout=3))
        self.assertEqual(h.device.keys, set())

    def test_a_lost_release_never_leaves_the_key_held(self):
        h = self.start()
        h.kb(0, [7])
        self.assertTrue(wait_for(lambda: h.device.keys == {7}))
        with h.device.lock:
            h.device.drop_every = 1  # the ESP32 hears nothing for a while
        h.kb()
        time.sleep(0.6)  # every retry of the release is lost
        with h.device.lock:
            h.device.drop_every = 0
        self.assertTrue(wait_for(lambda: not h.device.keys, timeout=4))
        count = len(h.ops("key_press"))
        time.sleep(0.5)
        self.assertEqual(len(h.ops("key_press")), count)  # no keep-alive re-pressed the key
        self.assertEqual(h.device.keys, set())
        self.assertEqual(h.link.held_kb, {"mods": 0, "keys": []})

    def test_resync_is_done_only_when_the_keyboard_part_got_through(self):
        h = self.start()
        h.move(0.5, 0.5)
        h.kb(0, [7])
        self.assertTrue(wait_for(lambda: h.device.keys == {7}))
        with h.device.lock:
            h.device.drop_names = {"key_release"}  # keyboard releases are lost, mouse frames arrive
        h.kb()
        time.sleep(1.6)  # longer than one resync period: no other success may clear the flag
        self.assertTrue(h.link._resync_needed)  # the release itself has not been confirmed
        self.assertEqual(h.device.keys, {7})
        with h.device.lock:
            h.device.drop_names = set()
        self.assertTrue(wait_for(lambda: not h.device.keys, timeout=4))
        self.assertTrue(wait_for(lambda: not h.link._resync_needed))

    def test_sequence_collision_from_an_earlier_session_is_skipped(self):
        h = self.start()
        seq = h.link.driver.seq
        h.device.prime_dedup(range(seq + 1, seq + 40))  # the ESP32 remembers these from before
        h.kb(0, [9])
        self.assertTrue(wait_for(lambda: h.device.keys == {9}))
        self.assertEqual(h.device.key_events.count(("press", 9)), 1)  # pressed once, not twice
        self.assertGreaterEqual(h.link.counters["seq_jumps"], 1)
        self.assertGreaterEqual(h.device.count("DUPLICATE_SUPPRESSED"), 1)
        h.kb()
        self.assertTrue(wait_for(lambda: not h.device.keys))  # and the new sequence numbers keep working

    def test_steps_type_in_order(self):
        h = self.start()
        # "Hi": Shift+h, then i
        h.link.submit({"op": "steps", "steps": [(2, [0x0B], 5), (0, [], 5), (0, [0x0C], 5), (0, [], 5)]})
        self.assertTrue(wait_for(lambda: len(h.device.key_events) >= 6))
        self.assertEqual(h.device.key_events, [("press", 0xE1), ("press", 0x0B), ("release", 0x0B),
                                               ("release", 0xE1), ("press", 0x0C), ("release", 0x0C)])
        self.assertEqual(h.device.keys, set())

    def test_cancel_stops_the_steps_and_releases(self):
        h = self.start()
        steps = []
        for i in range(40):
            steps += [(0, [4 + (i % 26)], 5), (0, [], 5)]
        h.link.submit({"op": "steps", "steps": steps})
        self.assertTrue(wait_for(lambda: len(h.device.key_events) > 10))
        h.link.submit({"op": "cancel"})
        self.assertTrue(wait_for(lambda: h.device.release_all_count >= 2))
        done = len(h.device.key_events)
        time.sleep(0.3)
        self.assertEqual(len(h.device.key_events), done)
        self.assertLess(done, 80)
        self.assertEqual(h.device.keys, set())

    # -- pointer ----------------------------------------------------------------------------
    def test_mouse_moves_collapse_but_end_where_the_pointer_is(self):
        h = self.start(delay_ms=3.0)
        for i in range(1000):
            h.move(i / 999, 0.25)
        self.assertTrue(wait_for(lambda: h.device.pos == (32767, 8192)))
        self.assertLess(len(h.device.moves), 500)
        self.assertEqual(h.device.moves[-1], (32767, 8192))
        self.assertEqual(h.device.violations, [])

    def test_a_click_is_one_mouse_click_at_the_right_coordinates(self):
        h = self.start()
        h.move(0.25, 0.75)
        h.move(0.25, 0.75, 1)
        h.move(0.25, 0.75, 0)
        self.assertTrue(wait_for(lambda: h.device.clicks))
        self.assertEqual(h.device.clicks, [(px(0.25), px(0.75), 1)])
        self.assertEqual(h.device.buttons, 0)
        self.assertEqual([e[0] for e in h.device.button_events], ["click"])  # never a bare press

    def test_a_click_without_a_hover_first_still_lands_where_it_was_made(self):
        h = self.start()
        h.move(0.6, 0.1, 1)
        h.move(0.6, 0.1, 0)
        self.assertTrue(wait_for(lambda: h.device.clicks))
        self.assertEqual(h.device.clicks, [(px(0.6), px(0.1), 1)])

    def test_right_and_middle_clicks(self):
        h = self.start()
        for buttons in (2, 4):
            h.move(0.4, 0.4, buttons)
            h.move(0.4, 0.4, 0)
        self.assertTrue(wait_for(lambda: len(h.device.clicks) == 2))
        self.assertEqual(h.device.clicks, [(px(0.4), px(0.4), 2), (px(0.4), px(0.4), 4)])

    def test_back_button_is_pressed_and_released_not_clicked(self):
        h = self.start()
        h.move(0.5, 0.5, 8)
        h.move(0.5, 0.5, 0)
        self.assertTrue(wait_for(lambda: len(h.device.button_events) >= 2))
        self.assertEqual(h.device.button_events, [("press", 8, 16384, 16384), ("release", 8, 16384, 16384)])
        self.assertEqual(h.device.clicks, [])

    def test_drag_keeps_button_transitions(self):
        h = self.start(delay_ms=2.0)
        seq = [(0.1, 0)] * 5 + [(0.2, 1)] + [(0.2 + i / 100, 1) for i in range(50)] + [(0.7, 0)] + [(0.8, 0)] * 5
        for x, b in seq:
            h.move(x, 0.5, b)
        self.assertTrue(wait_for(lambda: h.device.pos == (px(0.8), px(0.5))))
        self.assertEqual(h.device.button_events, [("press", 1, px(0.2), px(0.5)),  # where the button went down
                                                  ("release", 1, px(0.7), px(0.5))])
        self.assertEqual(h.device.clicks, [])
        self.assertEqual(h.device.buttons, 0)

    def test_long_press_becomes_a_real_press_and_survives_the_watchdog(self):
        h = self.start(watchdog=True)
        h.move(0.3, 0.3)
        h.move(0.3, 0.3, 1)
        self.assertTrue(wait_for(lambda: h.device.buttons == 1))  # the keep-alive turned it into a press
        end = time.monotonic() + 1.0
        while time.monotonic() < end:
            self.assertEqual(h.device.buttons, 1)
            time.sleep(0.05)
        self.assertEqual(h.device.watchdog_trips, 0)
        h.move(0.3, 0.3, 0)
        self.assertTrue(wait_for(lambda: h.device.buttons == 0))
        self.assertEqual(h.device.clicks, [])
        self.assertEqual([e[:2] for e in h.device.button_events], [("press", 1), ("release", 1)])

    def test_relative_moves_and_clicks(self):
        h = self.start()
        h.link.submit({"op": "mr", "dx": 300, "dy": -5, "buttons": 0})
        self.assertTrue(wait_for(lambda: h.device.rel_moves))
        self.assertEqual([sum(m[i] for m in h.device.rel_moves) for i in (0, 1)], [300, -5])
        self.assertEqual(h.device.rel_moves[0], (127, -5))
        h.link.submit({"op": "mr", "dx": 0, "dy": 0, "buttons": 2})
        h.link.submit({"op": "mr", "dx": 0, "dy": 0, "buttons": 0})
        self.assertTrue(wait_for(lambda: h.device.clicks))
        self.assertEqual(h.device.clicks, [(None, None, 2)])

    def test_wheel(self):
        h = self.start()
        h.link.submit({"op": "wh", "v": -3, "h": 0, "buttons": 0})
        self.assertTrue(wait_for(lambda: h.device.wheel))
        self.assertEqual(sum(h.device.wheel), -3)
        h.link.submit({"op": "wh", "v": 0, "h": 9, "buttons": 0})  # no horizontal wheel on this firmware
        time.sleep(0.2)
        self.assertEqual(sum(h.device.wheel), -3)

    # -- safety -----------------------------------------------------------------------------
    def test_stop_reaches_the_device_and_kill_is_reported(self):
        h = self.start()
        h.kb(0, [4])
        self.assertTrue(wait_for(lambda: h.device.keys == {4}))
        h.link.submit({"op": "stop"})
        self.assertTrue(wait_for(lambda: h.ops("stop")))
        self.assertTrue(h.device.killed)
        self.assertEqual(h.device.keys, set())
        h.kb(0, [5])
        self.assertTrue(wait_for(lambda: h.link.status()["killed"]))
        self.assertTrue(wait_for(lambda: h.link.status()["state"] == "killed"))
        self.assertTrue(any(m.get("t") == "notice" and "Emergency stop" in m.get("text", "") for m in h.messages))
        self.assertEqual(h.link.held_kb, {"mods": 0, "keys": []})
        self.assertEqual(h.device.keys, set())  # the latched board ignores the key
        self.assertIn("KILLED", [s for _, _, s in h.device.rejected])
        self.assertEqual(h.link.driver.kb, set())  # and nothing is re-pressed later

    def test_a_latched_board_is_reported_even_if_the_stop_came_from_the_boot_button(self):
        h = self.start()
        h.device.killed = True  # BOOT button pressed on the board
        h.link.submit({"op": "ping"})
        self.assertTrue(wait_for(lambda: any(m.get("t") == "ping" and not m["ok"] and m["status"] == "KILLED"
                                             for m in h.messages)))
        self.assertTrue(wait_for(lambda: h.link.status()["state"] == "killed"))
        h.device.reset()  # reset the board
        h.kb(0, [4])
        self.assertTrue(wait_for(lambda: h.device.keys == {4}))
        self.assertTrue(wait_for(lambda: not h.link.status()["killed"]))

    def test_unverified_map_sends_no_keys_but_still_pings(self):
        h = self.start(verified=False)
        h.kb(0, [4])
        h.move(0.5, 0.5, 1)
        h.link.submit({"op": "mr", "dx": 5, "dy": 5, "buttons": 0})
        h.link.submit({"op": "wh", "v": 1, "h": 0, "buttons": 0})
        time.sleep(0.3)
        self.assertEqual(h.hid_ops(), [])  # not even release_all
        self.assertFalse(h.link.status()["hid"])
        self.assertTrue(any(m.get("t") == "notice" for m in h.messages))
        h.link.submit({"op": "ping"})
        self.assertTrue(wait_for(lambda: any(m.get("t") == "ping" and m["ok"] for m in h.messages)))
        self.assertTrue(h.ops("ping"))


if __name__ == "__main__":
    unittest.main()
