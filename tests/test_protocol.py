"""Driver unit tests: the Pocket HID press/release protocol, the frame parser, the fake ESP32 v2 and
the two together. Time is injected, so nothing here sleeps."""

import json
import random
import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import fake_esp32 as fake  # noqa: E402
from fake_esp32 import FakeEsp32, names_from_map  # noqa: E402

from kvm.drivers import make_driver  # noqa: E402
from kvm.drivers import pockethid  # noqa: E402
from kvm.drivers.pockethid import (PocketHidDriver, DriverError, FrameParser, build_frame,  # noqa: E402
                                crc32_ieee, decode_status, write_verified)
from kvm.drivers.base import split_relative  # noqa: E402
from kvm.drivers.ch9329 import Ch9329Driver, build_frame as ch_frame  # noqa: E402
from kvm.headers import parse_header, read_firmware  # noqa: E402

MAP_PATH = HERE / "test_map.json"
TEST_MAP = json.loads(MAP_PATH.read_text(encoding="utf-8"))
NAMES = names_from_map(MAP_PATH)

FIRMWARE_DEFAULTS = {
    "ping": 0x01, "release_all": 0x02, "key_press": 0x10, "key_release": 0x11,
    "mouse_move_abs": 0x20, "mouse_button": 0x21, "mouse_click": 0x22, "mouse_scroll": 0x23,
    "mouse_move_rel": 0x24, "stop": 0xFF,
}


def px(value):
    """Pointer fraction -> firmware units, as the driver rounds it."""
    return round(min(max(value, 0.0), 1.0) * 32767)


def decode(frame):
    """(command name, payload) of a frame the driver built."""
    return NAMES.get(frame.data[4], f"0x{frame.data[4]:02X}"), bytes(frame.data[6:-4])


def ops(frames):
    return [decode(f) for f in frames]


def press(usage):
    return ("key_press", bytes([usage]))


def release(usage):
    return ("key_release", bytes([usage]))


def move(x, y):
    return ("mouse_move_abs", struct.pack(">HH", x, y))


def click(x, y, button):
    return ("mouse_click", struct.pack(">HHB", x, y, button))


def button(mask, action):
    return ("mouse_button", bytes([mask, action]))


def scroll(v):
    return ("mouse_scroll", struct.pack(">b", v))


class Clock:
    """A clock the test moves by hand. Steps are powers of two, so sums stay exact."""

    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FramingTests(unittest.TestCase):
    def test_crc_is_ieee(self):
        self.assertEqual(crc32_ieee(b"123456789"), 0xCBF43926)

    def test_frame_layout_matches_firmware_helper(self):
        # Same layout as make_frame() in the firmware's tests/native/firmware_contracts.cpp.
        f = build_frame(0xBEEF, 0x21, b"\x04\x00\x23")
        self.assertEqual(f[:6], bytes([0xAA, 0x55, 0xBE, 0xEF, 0x21, 3]))
        self.assertEqual(f[6:9], b"\x04\x00\x23")
        self.assertEqual(struct.unpack(">I", f[9:])[0], crc32_ieee(f[:9]))
        self.assertEqual(len(build_frame(1, 0xFF)), 10)

    def test_fake_and_driver_build_identical_frames(self):
        for seq, cmd, payload in [(1, 0x01, b""), (0xBEEF, 0x22, b"\x40\x00\x20\x00\x01"), (7, 0xFF, bytes(255))]:
            self.assertEqual(build_frame(seq, cmd, payload), fake.frame(seq, cmd, payload))

    def test_payload_limit(self):
        build_frame(1, 1, bytes(255))
        with self.assertRaises(DriverError):
            build_frame(1, 1, bytes(256))

    def test_parser_resyncs_through_garbage_and_split_frames(self):
        rng = random.Random(7)
        frames = [build_frame(i, rng.randrange(256), bytes(rng.randrange(256) for _ in range(rng.randrange(20))))
                  for i in range(200)]
        stream = bytearray()
        for f in frames:
            stream += bytes(rng.randrange(256) for _ in range(rng.randrange(4)))
            stream += f
        parser = FrameParser()
        got = []
        i = 0
        while i < len(stream):
            n = rng.randrange(1, 40)
            got += parser.feed(bytes(stream[i:i + n]))
            i += n
        seqs = [seq for seq, _, _ in got]
        # Random garbage can fake a header, but a CRC-valid fake is ~1 in 4 billion: every real frame survives.
        for f in frames:
            self.assertIn((f[2] << 8) | f[3], seqs)

    def test_parser_rejects_bad_crc(self):
        f = bytearray(build_frame(9, 0x10, b"OK"))
        f[-1] ^= 1
        parser = FrameParser()
        self.assertEqual(parser.feed(bytes(f)), [])
        self.assertEqual(parser.crc_errors, 1)

    def test_corrupted_frame_does_not_hide_the_next_one(self):
        bad = bytearray(build_frame(1, 0x90, b"OK"))
        bad[7] ^= 0x20  # payload bit flip: CRC no longer matches
        good = build_frame(2, 0x90, b"OK")
        parser = FrameParser()
        self.assertEqual(parser.feed(bytes(bad) + good), [(2, 0x90, b"OK")])
        self.assertEqual(parser.crc_errors, 1)

    def test_wrong_length_byte_stalls_then_resyncs(self):
        bad = bytearray(build_frame(1, 0x90, b"OK"))
        bad[5] = 200  # claims 200 payload bytes
        parser = FrameParser()
        self.assertEqual(parser.feed(bytes(bad)), [])  # waits for the rest of a frame that never comes
        good = [build_frame(10 + i, 0x90, b"OK") for i in range(25)]
        got = parser.feed(b"".join(good))
        self.assertEqual([seq for seq, _, _ in got], [10 + i for i in range(25)])
        self.assertEqual(parser.crc_errors, 1)

    def test_frame_split_across_feeds_and_sync_bytes_inside_payload(self):
        f = build_frame(0x55AA, 0x80, b"\xaa\x55\xaa\x55 tail")
        parser = FrameParser()
        out = []
        for i in range(len(f)):
            out += parser.feed(f[i:i + 1])
        self.assertEqual(out, [(0x55AA, 0x80, b"\xaa\x55\xaa\x55 tail")])
        self.assertEqual(parser.crc_errors, 0)

    def test_back_to_back_frames_and_max_payload(self):
        a, b = build_frame(1, 0x91, bytes(255)), build_frame(2, 0x91, b"")
        got = FrameParser().feed(a + b)
        self.assertEqual([(s, c, len(p)) for s, c, p in got], [(1, 0x91, 255), (2, 0x91, 0)])

    def test_garbage_is_dropped_and_a_lone_sync_byte_is_kept(self):
        parser = FrameParser()
        self.assertEqual(parser.feed(b"\x01\x02\x03\xaa"), [])
        self.assertEqual(parser.dropped_bytes, 3)
        self.assertEqual(parser.feed(b"\x55" + build_frame(3, 0x90, b"OK")[2:]), [(3, 0x90, b"OK")])

    def test_reset_drops_a_partial_frame(self):
        parser = FrameParser()
        parser.feed(build_frame(1, 0x90, b"OK")[:7])
        parser.reset()
        self.assertEqual(parser.feed(build_frame(2, 0x90, b"OK")), [(2, 0x90, b"OK")])

    def test_custom_sync_bytes(self):
        parser = FrameParser((0x5A, 0xA5))
        f = build_frame(4, 0x90, b"OK", (0x5A, 0xA5))
        self.assertEqual(parser.feed(build_frame(1, 0x90, b"OK") + f), [(4, 0x90, b"OK")])

    def test_status_text(self):
        self.assertEqual(decode_status(b"\xffSTOPPED"), "STOPPED")
        self.assertEqual(decode_status(b"\x21ERR_BUSY\x00"), "ERR_BUSY")
        self.assertEqual(decode_status(b""), "OK")
        self.assertEqual(decode_status(b"DUPLICATE_SUPPRESSED"), "DUPLICATE_SUPPRESSED")
        self.assertEqual(decode_status(b"ERR_KEY_CAPACITY"), "ERR_KEY_CAPACITY")
        self.assertEqual(decode_status(b"\x01\x02"), "01 02")


class OpcodeTests(unittest.TestCase):
    def test_defaults_are_the_flashed_firmware_opcodes(self):
        self.assertEqual(PocketHidDriver({}, {}, 1).fw, FIRMWARE_DEFAULTS)
        self.assertEqual(PocketHidDriver(TEST_MAP, {}, 1).fw, FIRMWARE_DEFAULTS)
        self.assertEqual(PocketHidDriver({"firmware": None}, None, 1).fw, FIRMWARE_DEFAULTS)

    def test_cmd_names_come_from_the_firmware_header(self):
        header = {"CMD_KEY_PRESS": 0x40, "CMD_KEY_RELEASE": 0x41, "CMD_PING": 0x09}
        d = PocketHidDriver({"verified": True, "firmware": {"ping": "CMD_PING"}}, header, 1)
        self.assertEqual((d.fw["key_press"], d.fw["key_release"], d.fw["ping"]), (0x40, 0x41, 0x09))
        self.assertEqual(d.fw["mouse_move_abs"], 0x20)  # not in the header: built-in value
        self.assertEqual(ops(d.encode("key_report", mods=0, keys=[4]))[0][0], "0x40")

    def test_numbers_in_the_map_win_over_the_header(self):
        header = {"CMD_KEY_PRESS": 0x40, "CMD_MOUSE_SCROLL": 0x50}
        fw = {"key_press": "0x33", "mouse_scroll": 77, "stop": "3", "mouse_click": "0x122"}
        d = PocketHidDriver({"firmware": fw}, header, 1)
        self.assertEqual(d.fw["key_press"], 0x33)
        self.assertEqual(d.fw["mouse_scroll"], 77)
        self.assertEqual(d.fw["stop"], 3)  # decimal text
        self.assertEqual(d.fw["mouse_click"], 0x22)  # "0x122" is not a byte: built-in value
        self.assertEqual(d.encode("stop")[0].data[4], 3)

    def test_unusable_entries_fall_back(self):
        fw = {"ping": "CMD_NOPE", "release_all": None, "key_press": True, "key_release": [1],
              "mouse_move_abs": "", "mouse_button": {"id": 5}, "mouse_click": "zz", "stop": 1.5}
        d = PocketHidDriver({"firmware": fw}, {"CMD_NOPE": 99}, 1)
        # An unknown CMD_ name is a header lookup that can succeed: CMD_NOPE is 99 here.
        self.assertEqual(d.fw["ping"], 99)
        self.assertEqual({k: v for k, v in d.fw.items() if k != "ping"},
                         {k: v for k, v in FIRMWARE_DEFAULTS.items() if k != "ping"})
        d = PocketHidDriver({"firmware": {"ping": "CMD_NOPE"}}, {}, 1)
        self.assertEqual(d.fw["ping"], 0x01)

    def test_sync_bytes_from_map_header_or_default(self):
        self.assertEqual(PocketHidDriver({}, {}, 1).sync, (0xAA, 0x55))
        self.assertEqual(PocketHidDriver({"sync": [0x5A, 0xA5]}, {}, 1).sync, (0x5A, 0xA5))
        self.assertEqual(PocketHidDriver({"sync": None}, {"SYNC_0": 0x12, "SYNC_1": 0x34}, 1).sync, (0x12, 0x34))
        for bad in ([1], [1, 2, 3], [256, 1], ["a", "b"], "AA55", {"a": 1}):
            self.assertEqual(PocketHidDriver({"sync": bad}, {}, 1).sync, (0xAA, 0x55), bad)
        d = PocketHidDriver({"sync": [0x5A, 0xA5]}, {}, 1)
        self.assertEqual(d.encode("stop")[0].data[:2], b"\x5a\xa5")

    def test_describe(self):
        d = PocketHidDriver(TEST_MAP, {}, 5, map_path="x.json")
        info = d.describe()
        self.assertEqual(info["name"], "pockethid")
        self.assertTrue(info["verified"] and info["hid_enabled"])
        self.assertEqual(info["sync"], ["0xAA", "0x55"])
        self.assertEqual(info["commands"]["key_press"], ["0x10"])
        self.assertEqual(info["commands"]["stop"], ["0xFF"])
        self.assertEqual(info["map_path"], "x.json")
        self.assertEqual(info["notice"], "")
        self.assertEqual(set(info["ops"]), {"key_report", "mouse_abs", "mouse_rel", "wheel", "release_all",
                                            "ping", "stop"})

    def test_unverified_map_blocks_keyboard_and_mouse_but_not_ping_or_stop(self):
        d = PocketHidDriver(dict(TEST_MAP, verified=False), {}, 100)
        self.assertFalse(d.hid_enabled())
        self.assertIn("Keyboard and mouse are off", d.notice())
        for op, args in [("key_report", {"mods": 0, "keys": []}), ("mouse_abs", {"x": 0, "y": 0, "buttons": 0}),
                         ("mouse_rel", {"dx": 1, "dy": 1, "buttons": 0}), ("wheel", {"v": 1, "h": 0}),
                         ("release_all", {})]:
            with self.assertRaises(DriverError, msg=op):
                d.encode(op, **args)
        self.assertEqual(d.encode("ping")[0].data[4], 0x01)
        self.assertEqual(d.encode("stop")[0].data[4], 0xFF)

    def test_unknown_operation(self):
        with self.assertRaises(DriverError):
            PocketHidDriver(TEST_MAP, {}, 1).encode("format_disk")

    def test_seq_never_zero_and_jumps(self):
        d = PocketHidDriver(TEST_MAP, {}, 100)
        d.seq = 0xFFFF
        self.assertEqual(d.next_seq(), 1)
        d.jump_seq()
        self.assertEqual(d.seq, 1 + 16384)
        self.assertEqual(PocketHidDriver(TEST_MAP, {}, 0).seq, 1)
        frames = [PocketHidDriver(TEST_MAP, {}, 0xFFFE).encode("ping")[0] for _ in range(1)]
        self.assertEqual(frames[0].key, 0xFFFF)

    def test_frames_carry_increasing_seq_and_key(self):
        d = PocketHidDriver(TEST_MAP, {}, 100)
        frames = d.encode("key_report", mods=3, keys=[4]) + d.encode("ping")
        self.assertEqual([f.key for f in frames], [101, 102, 103, 104])
        self.assertEqual([(f.data[2] << 8) | f.data[3] for f in frames], [101, 102, 103, 104])

    def test_make_driver_and_verified_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "map.json"
            path.write_text(json.dumps(dict(TEST_MAP, verified=False)), encoding="utf-8")
            d, err = make_driver("pockethid", path, {}, 5)
            self.assertEqual(err, "")
            self.assertFalse(d.hid_enabled())
            write_verified(path, True)
            d, _ = make_driver("pockethid", path, {}, 5)
            self.assertTrue(d.hid_enabled())
            saved = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("_readme", saved)
            self.assertEqual(saved["firmware"], TEST_MAP["firmware"])
            d, err = make_driver("pockethid", Path(tmp) / "missing.json", {}, 5)
            self.assertIsNone(d)
            self.assertIn("not found", err)
            path.write_text("[1, 2]", encoding="utf-8")
            d, err = make_driver("pockethid", path, {}, 5)
            self.assertIsNone(d)
            self.assertIn("could not be read", err)
            self.assertIsNone(make_driver("nope", path, {}, 5)[0])

    def test_shipped_map_is_valid_and_names_the_real_opcodes(self):
        path = HERE.parent / "protocol" / "pockethid_map.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        d, err = make_driver("pockethid", path, {}, 1)
        self.assertEqual(err, "")
        self.assertEqual(d.hid_enabled(), bool(raw["verified"]))
        self.assertEqual(d.fw, FIRMWARE_DEFAULTS)
        self.assertEqual(d.describe()["commands"]["stop"], ["0xFF"])
        self.assertEqual(set(raw["firmware"]), set(FIRMWARE_DEFAULTS))
        with_header, _ = make_driver("pockethid", path, {"CMD_PING": 2}, 1)
        self.assertEqual(with_header.fw["ping"], 2)  # CMD_ names are looked up in the header


class DriverCase(unittest.TestCase):
    """A verified driver and a clock the test controls."""

    def setUp(self):
        self.clock = Clock()
        patcher = mock.patch.object(pockethid, "time", types.SimpleNamespace(monotonic=self.clock))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.d = PocketHidDriver(TEST_MAP, {}, 100)

    def keys(self, mods=0, keys=(), **kw):
        return ops(self.d.encode("key_report", mods=mods, keys=list(keys), **kw))

    def abs(self, x, y, buttons=0, **kw):
        return ops(self.d.encode("mouse_abs", x=x, y=y, buttons=buttons, **kw))

    def rel(self, dx, dy, buttons=0, **kw):
        return ops(self.d.encode("mouse_rel", dx=dx, dy=dy, buttons=buttons, **kw))

    def wheel(self, v, h=0):
        return ops(self.d.encode("wheel", v=v, h=h, buttons=0))


class KeyboardEncodingTests(DriverCase):
    def test_modifiers_are_pressed_before_keys(self):
        got = self.keys(mods=0x03, keys=[5, 4])  # ctrl + shift, then b and a
        self.assertEqual(got, [press(0xE0), press(0xE1), press(4), press(5)])

    def test_keys_are_released_before_modifiers(self):
        self.keys(mods=0x03, keys=[5, 4])
        self.assertEqual(self.keys(), [release(4), release(5), release(0xE0), release(0xE1)])

    def test_only_the_difference_is_sent(self):
        self.keys(mods=0x02, keys=[4])
        self.assertEqual(self.keys(mods=0x02, keys=[5]), [release(4), press(5)])  # shift stays down
        self.assertEqual(self.keys(mods=0x04, keys=[5]), [release(0xE1), press(0xE2)])
        self.assertEqual(self.keys(mods=0x04, keys=[5]), [])

    def test_release_comes_before_press_in_one_change(self):
        self.keys(mods=0x01, keys=[4])
        self.assertEqual(self.keys(mods=0x02, keys=[5]), [release(4), release(0xE0), press(0xE1), press(5)])

    def test_every_modifier_bit_maps_to_its_usage(self):
        for bit in range(8):
            d = PocketHidDriver(TEST_MAP, {}, 1)
            self.assertEqual(ops(d.encode("key_report", mods=1 << bit, keys=[])), [press(0xE0 + bit)])

    def test_invalid_usages_are_dropped(self):
        got = self.keys(keys=[0, 0xA5, 0xFF, 0x100, -5, 4])
        self.assertEqual(got, [press(4)])
        self.assertEqual(self.keys(keys=[0xE8, 4]), [])  # 0xE8 is no modifier; the rest is unchanged
        # 0xA4 is the last key usage, 0xE0..0xE7 are the modifiers: all four are valid.
        self.assertEqual(self.keys(keys=[0xA4, 0xE7]), [release(4), press(0xE7), press(0xA4)])

    def test_modifier_byte_uses_the_low_eight_bits_only(self):
        self.assertEqual(self.keys(mods=0x100), [])

    def test_at_most_six_keys_and_duplicates_collapse(self):
        got = self.keys(keys=[4, 5, 6, 7, 8, 9, 10, 11])
        self.assertEqual(got, [press(u) for u in (4, 5, 6, 7, 8, 9)])
        self.assertEqual(self.keys(keys=[4, 4, 4]), [release(u) for u in (5, 6, 7, 8, 9)])

    def test_key_frames_are_one_usage_byte(self):
        frames = self.d.encode("key_report", mods=0, keys=[0x2C])
        self.assertEqual(frames[0].data[4:6], bytes([0x10, 1]))
        self.assertEqual(frames[0].data[6], 0x2C)

    def test_full_resend_presses_everything_again(self):
        self.keys(mods=0x02, keys=[4])
        self.assertEqual(self.keys(mods=0x02, keys=[4], full=True), [press(0xE1), press(4)])
        self.assertEqual(self.keys(mods=0x02, keys=[5], full=True), [release(4), press(0xE1), press(5)])

    def test_full_resend_releases_what_may_still_be_held(self):
        self.keys(keys=[4])
        self.assertEqual(self.keys(), [release(4)])  # suppose this release frame was lost
        self.assertEqual(self.keys(full=True), [release(4)])
        self.assertEqual(self.keys(), [])  # a plain event trusts the driver's state

    def test_forget_clears_what_the_driver_thinks_is_held(self):
        self.keys(mods=0x02, keys=[4])
        self.d.forget()
        self.assertEqual(self.keys(), [])  # nothing to release
        self.assertEqual(self.keys(full=True), [])  # not even on a full resend
        self.assertEqual(self.keys(keys=[4]), [press(4)])  # and it presses again from scratch

    def test_forget_also_drops_a_held_back_click(self):
        self.abs(0.5, 0.5)
        self.abs(0.5, 0.5, 1)
        self.d.forget()
        self.assertEqual(self.abs(0.5, 0.5), [])  # no MOUSE_CLICK out of a press nobody remembers

    def test_release_all_and_stop_forget_everything(self):
        for op, opcode in (("release_all", 0x02), ("stop", 0xFF)):
            d = PocketHidDriver(TEST_MAP, {}, 1)
            d.encode("key_report", mods=1, keys=[4])
            frames = d.encode(op)
            self.assertEqual([f.data[4] for f in frames], [opcode])
            self.assertEqual(d.encode("key_report", mods=0, keys=[]), [])
            self.assertEqual(len(d.encode("key_report", mods=1, keys=[4])), 2)  # pressed afresh


class MouseEncodingTests(DriverCase):
    def test_absolute_position_is_scaled_to_0_32767(self):
        self.assertEqual(self.abs(0.0, 0.0), [move(0, 0)])
        self.assertEqual(self.abs(1.0, 1.0), [move(32767, 32767)])
        self.assertEqual(self.abs(0.5, 0.25), [move(16384, 8192)])
        self.assertEqual(self.abs(-1.0, 2.0), [move(0, 32767)])  # clamped into the range

    def test_unchanged_position_sends_nothing(self):
        self.abs(0.3, 0.3)
        self.assertEqual(self.abs(0.3, 0.3), [])

    def test_quick_click_is_one_mouse_click_at_the_press_position(self):
        self.assertEqual(self.abs(0.5, 0.25), [move(16384, 8192)])
        self.assertEqual(self.abs(0.5, 0.25, 1), [])  # held back
        self.clock.advance(0.0625)
        self.assertEqual(self.abs(0.5, 0.25, 0), [click(16384, 8192, 1)])
        self.assertEqual(self.d.btn, 0)

    def test_click_at_a_new_position_moves_there_first(self):
        self.assertEqual(self.abs(0.25, 0.75, 1), [move(px(0.25), px(0.75))])
        self.assertEqual(self.abs(0.25, 0.75, 0), [click(px(0.25), px(0.75), 1)])

    def test_right_and_middle_clicks_carry_their_button(self):
        for buttons in (2, 4):
            d = PocketHidDriver(TEST_MAP, {}, 1)
            d.encode("mouse_abs", x=0.1, y=0.2, buttons=0)
            self.assertEqual(ops(d.encode("mouse_abs", x=0.1, y=0.2, buttons=buttons)), [])
            self.assertEqual(ops(d.encode("mouse_abs", x=0.1, y=0.2, buttons=0)),
                             [click(px(0.1), px(0.2), buttons)])

    def test_other_buttons_and_chords_press_at_once(self):
        for buttons in (8, 16, 3, 5, 7):
            d = PocketHidDriver(TEST_MAP, {}, 1)
            d.encode("mouse_abs", x=0.5, y=0.5, buttons=0)
            self.assertEqual(ops(d.encode("mouse_abs", x=0.5, y=0.5, buttons=buttons)),
                             [button(buttons, 1)], buttons)
            self.assertEqual(ops(d.encode("mouse_abs", x=0.5, y=0.5, buttons=0)), [button(buttons, 0)])

    def test_pending_press_waits_then_becomes_a_real_press(self):
        self.abs(0.5, 0.5)
        self.assertEqual(self.abs(0.5, 0.5, 1), [])
        self.clock.advance(0.125)
        self.assertEqual(self.abs(0.5, 0.5, 1), [])  # keep-alive inside the window: still waiting
        self.clock.advance(0.125)
        self.assertEqual(self.abs(0.5, 0.5, 1), [button(1, 1)])  # a long press
        self.assertEqual(self.d.btn, 1)
        self.assertEqual(self.abs(0.5, 0.5, 0), [button(1, 0)])  # and no click afterwards

    def test_drag_is_press_then_moves_then_release(self):
        self.abs(0.2, 0.5)
        self.assertEqual(self.abs(0.2, 0.5, 1), [])
        # The first move with the button down presses where the button went down, then moves.
        self.assertEqual(self.abs(0.3, 0.5, 1), [button(1, 1), move(px(0.3), px(0.5))])
        self.assertEqual(self.abs(0.4, 0.5, 1), [move(px(0.4), px(0.5))])
        self.assertEqual(self.abs(0.7, 0.5, 0), [move(px(0.7), px(0.5)), button(1, 0)])

    def test_changing_the_held_back_button_presses_and_releases_the_first(self):
        self.abs(0.5, 0.5)
        self.abs(0.5, 0.5, 1)
        self.assertEqual(self.abs(0.5, 0.5, 2), [button(1, 1), button(1, 0)])
        self.assertEqual(self.abs(0.5, 0.5, 0), [click(px(0.5), px(0.5), 2)])

    def test_adding_a_button_to_a_held_back_one_flushes_it(self):
        self.abs(0.5, 0.5)
        self.abs(0.5, 0.5, 1)
        self.assertEqual(self.abs(0.5, 0.5, 3), [button(1, 1), button(2, 1)])
        self.assertEqual(self.d.btn, 3)

    def test_full_resend_clears_a_held_back_press_and_all_buttons(self):
        self.abs(0.5, 0.5)
        self.abs(0.5, 0.5, 1)
        got = self.abs(0.5, 0.5, 0, full=True)
        self.assertEqual(got, [move(16384, 16384), button(0x1F, 0)])  # discard the deferred press
        self.assertEqual(self.d.btn, 0)
        self.assertEqual(self.abs(0.5, 0.5, 0, full=True), [move(16384, 16384), button(0x1F, 0)])

    def test_full_resend_presses_the_wanted_buttons_directly(self):
        self.abs(0.5, 0.5)
        self.assertEqual(self.abs(0.5, 0.5, 4, full=True),
                         [move(16384, 16384), button(0x1B, 0), button(4, 1)])

    def test_button_mask_is_limited_to_five_bits(self):
        self.abs(0.5, 0.5)
        self.assertEqual(self.abs(0.5, 0.5, 0xFF), [button(0x1F, 1)])

    def test_relative_moves_split_into_signed_bytes(self):
        got = self.rel(300, -5)
        self.assertEqual(got, [("mouse_move_rel", struct.pack(">bb", 127, -5)),
                               ("mouse_move_rel", struct.pack(">bb", 127, 0)),
                               ("mouse_move_rel", struct.pack(">bb", 46, 0))])
        self.assertEqual(self.rel(0, 0), [])
        self.assertEqual(self.rel(-1, 1), [("mouse_move_rel", b"\xff\x01")])
        self.assertEqual(len(self.rel(-8192, 0)), 64)  # the splitter never emits more than 64 steps

    def test_relative_click(self):
        self.assertEqual(self.rel(0, 0, 1), [])
        self.assertEqual(self.rel(0, 0, 0), [("mouse_click", b"\x01")])  # one byte: the relative mouse
        self.assertEqual(self.rel(0, 0, 2), [])
        self.assertEqual(self.rel(0, 0, 0), [("mouse_click", b"\x02")])

    def test_relative_move_with_button_down_is_a_drag(self):
        self.rel(0, 0, 1)
        self.assertEqual(self.rel(5, 0, 1), [button(1, 1), ("mouse_move_rel", b"\x05\x00")])
        self.assertEqual(self.rel(0, 0, 0), [button(1, 0)])

    def test_relative_long_press(self):
        self.rel(0, 0, 1)
        self.clock.advance(0.25)
        self.assertEqual(self.rel(0, 0, 1), [button(1, 1)])
        self.assertEqual(self.rel(0, 0, 0), [button(1, 0)])

    def test_abs_and_rel_share_the_held_back_click(self):
        self.d.encode("mouse_abs", x=0.5, y=0.5, buttons=0)
        self.d.encode("mouse_abs", x=0.5, y=0.5, buttons=1)
        self.assertEqual(self.rel(0, 0, 0), [("mouse_click", b"\x01")])


class WheelTests(DriverCase):
    def test_scroll_is_one_signed_byte(self):
        self.assertEqual(self.wheel(3), [scroll(3)])
        self.assertEqual(self.wheel(-3), [("mouse_scroll", b"\xfd")])
        self.assertEqual(self.wheel(-1), [("mouse_scroll", b"\xff")])

    def test_scroll_is_clamped_to_plus_minus_127(self):
        self.assertEqual(self.wheel(300), [scroll(127)])
        self.assertEqual(self.wheel(-300), [("mouse_scroll", b"\x81")])  # -127
        self.assertEqual(self.wheel(127), [scroll(127)])

    def test_zero_and_horizontal_scroll_send_nothing(self):
        self.assertEqual(self.wheel(0), [])
        self.assertEqual(self.wheel(0, h=5), [])
        self.assertEqual(self.wheel(2, h=-9), [scroll(2)])  # the firmware has no horizontal wheel


class RefreshTests(DriverCase):
    """The firmware releases every held input after 500 ms without a press."""

    def test_a_held_key_is_re_pressed_every_150_ms(self):
        self.assertEqual(self.keys(keys=[4]), [press(4)])
        self.clock.advance(0.125)
        self.assertEqual(self.keys(keys=[4]), [])
        self.clock.advance(0.125)
        self.assertEqual(self.keys(keys=[4]), [press(4)])  # 250 ms since the press
        self.clock.advance(0.0625)
        self.assertEqual(self.keys(keys=[4]), [])  # the refresh restarted the timer
        self.clock.advance(0.1875)
        self.assertEqual(self.keys(keys=[4]), [press(4)])

    def test_refresh_prefers_a_key_over_a_modifier(self):
        self.keys(mods=0x02, keys=[5, 4])
        self.clock.advance(0.25)
        self.assertEqual(self.keys(mods=0x02, keys=[5, 4]), [press(4)])
        d = PocketHidDriver(TEST_MAP, {}, 1)
        d.encode("key_report", mods=0x02, keys=[])
        self.clock.advance(0.25)
        self.assertEqual(ops(d.encode("key_report", mods=0x02, keys=[])), [press(0xE1)])

    def test_a_held_button_is_re_pressed_when_no_key_is_held(self):
        self.abs(0.5, 0.5, 8)  # the back button is pressed at once (left/right/middle wait for a click)
        self.clock.advance(0.125)
        self.assertEqual(self.abs(0.6, 0.5, 8), [move(px(0.6), px(0.5))])
        self.clock.advance(0.25)
        self.assertEqual(self.abs(0.6, 0.5, 8), [button(8, 1)])

    def test_one_refresh_frame_covers_key_and_button(self):
        self.keys(keys=[4])
        self.abs(0.5, 0.5, 8)
        self.clock.advance(0.25)
        self.assertEqual(self.abs(0.5, 0.5, 8), [press(4)])  # any press feeds the one watchdog

    def test_wheel_events_refresh_too(self):
        self.keys(keys=[4])
        self.clock.advance(0.25)
        self.assertEqual(self.wheel(1), [scroll(1), press(4)])

    def test_releasing_one_of_two_keys_keeps_the_other_alive(self):
        self.keys(keys=[4])
        self.clock.advance(0.125)
        self.keys(keys=[4, 5])
        self.clock.advance(0.1875)  # 312 ms after the first press, 187 ms after the second
        self.assertEqual(self.keys(keys=[4]), [release(5), press(4)])

    def test_nothing_held_means_no_refresh(self):
        self.keys(keys=[4])
        self.keys()
        self.clock.advance(10)
        self.assertEqual(self.keys(), [])
        self.assertEqual(self.abs(0.5, 0.5), [move(16384, 16384)])
        self.clock.advance(10)
        self.assertEqual(self.abs(0.5, 0.5), [])

    def test_ping_never_refreshes(self):
        self.keys(keys=[4])
        self.clock.advance(1)
        self.assertEqual(len(self.d.encode("ping")), 1)

    def test_a_new_press_counts_as_a_refresh(self):
        self.keys(keys=[4])
        self.clock.advance(0.125)
        self.assertEqual(self.keys(keys=[4, 5]), [press(5)])
        self.clock.advance(0.125)
        self.assertEqual(self.keys(keys=[4, 5]), [])


class ReplyTests(unittest.TestCase):
    def setUp(self):
        self.d = PocketHidDriver(TEST_MAP, {}, 100)

    def reply(self, status, seq=7, cmd=0x90):
        (r,) = self.d.feed(build_frame(seq, cmd, status.encode()))
        return r

    def test_ok(self):
        r = self.reply("OK")
        self.assertEqual((r.key, r.ok, r.status), (7, True, "OK"))
        self.assertEqual(r.info, {"cmd": 0x90, "dup": False, "killed": False})

    def test_stopped_is_a_success(self):
        r = self.reply("STOPPED", cmd=0x7F)
        self.assertTrue(r.ok)
        self.assertFalse(r.info["killed"])

    def test_duplicate_suppressed_counts_as_acknowledged_but_is_flagged(self):
        r = self.reply("DUPLICATE_SUPPRESSED")
        self.assertTrue(r.ok)
        self.assertTrue(r.info["dup"])
        self.assertFalse(r.info["killed"])

    def test_killed_is_a_refusal_that_latches(self):
        r = self.reply("KILLED", cmd=0x7F)
        self.assertFalse(r.ok)
        self.assertTrue(r.info["killed"])
        self.assertFalse(r.info["dup"])

    def test_errors_are_refusals(self):
        for status in ("ERR_CRC", "ERR_LEN", "ERR_KEYBOARD", "ERR_BUSY", "ERR_KEY_CAPACITY", "ERR_CANCELLED"):
            r = self.reply(status)
            self.assertFalse(r.ok, status)
            self.assertEqual(r.status, status)
            self.assertFalse(r.info["killed"] or r.info["dup"], status)

    def test_reply_key_is_the_request_seq(self):
        self.assertEqual(self.reply("OK", seq=0xBEEF).key, 0xBEEF)

    def test_several_replies_garbage_and_split_datagrams(self):
        stream = (b"\x00\x01" + build_frame(1, 0x90, b"OK") + b"\xaa" + build_frame(2, 0x91, b"ERR_BUSY")
                  + build_frame(3, 0x7F, b"KILLED"))
        got = []
        for i in range(0, len(stream), 5):
            got += self.d.feed(stream[i:i + 5])
        self.assertEqual([(r.key, r.status, r.ok) for r in got],
                         [(1, "OK", True), (2, "ERR_BUSY", False), (3, "KILLED", False)])

    def test_corrupt_reply_is_ignored(self):
        bad = bytearray(build_frame(1, 0x90, b"OK"))
        bad[-2] ^= 0xFF
        self.assertEqual(self.d.feed(bytes(bad)), [])
        self.d.reset_parser()
        self.assertEqual(self.d.feed(build_frame(2, 0x90, b"OK"))[0].key, 2)

    def test_reset_parser_drops_half_a_frame(self):
        self.d.feed(build_frame(1, 0x90, b"OK")[:6])
        self.d.reset_parser()
        self.assertEqual(self.d.feed(build_frame(2, 0x90, b"OK"))[0].key, 2)

    def test_printable_command_byte_is_not_part_of_the_status(self):
        d = PocketHidDriver(dict(TEST_MAP, firmware=dict(TEST_MAP["firmware"], ping="0x4F")), {}, 10)
        seq = d.encode("ping")[0].key
        reply = d.feed(build_frame(seq, 0x4F, b"OOK"))[0]  # an echoed command byte; 0x4F is "O"
        self.assertEqual(reply.status, "OK")
        reply = d.feed(build_frame(seq, 0x4F, b"OKILLED"))[0]
        self.assertEqual(reply.status, "KILLED")
        self.assertFalse(reply.ok)


class Rig:
    """A driver wired to a fake ESP32 v2, both on the same clock."""

    def __init__(self, test, watchdog=False):
        self.clock = Clock()
        patcher = mock.patch.object(pockethid, "time", types.SimpleNamespace(monotonic=self.clock))
        patcher.start()
        test.addCleanup(patcher.stop)
        self.fake = FakeEsp32(NAMES, watchdog=watchdog, clock=self.clock)
        self.d = PocketHidDriver(TEST_MAP, {}, 1000)
        self.replies = []

    def send(self, op, **args):
        got = []
        for f in self.d.encode(op, **args):
            for data in self.fake.handle(f.data):
                got += self.d.feed(data)
        self.replies += got
        return got

    def kb(self, mods=0, keys=(), **kw):
        return self.send("key_report", mods=mods, keys=list(keys), **kw)

    def abs(self, x, y, buttons=0, **kw):
        return self.send("mouse_abs", x=x, y=y, buttons=buttons, **kw)


class DriverAgainstFakeTests(unittest.TestCase):
    def test_shift_a_then_release(self):
        rig = Rig(self)
        rig.kb(0x02, [4])
        self.assertEqual(rig.fake.keys, {0xE1, 0x04})
        self.assertEqual(rig.fake.report, (0x02, (4,)))
        rig.kb()
        self.assertEqual(rig.fake.keys, set())
        self.assertEqual(rig.fake.key_events, [("press", 0xE1), ("press", 4), ("release", 4), ("release", 0xE1)])
        self.assertTrue(all(r.ok for r in rig.replies))

    def test_click_lands_at_the_scaled_position(self):
        rig = Rig(self)
        rig.abs(0.25, 0.75)
        rig.abs(0.25, 0.75, 1)
        rig.abs(0.25, 0.75, 0)
        self.assertEqual(rig.fake.clicks, [(px(0.25), px(0.75), 1)])
        self.assertEqual(rig.fake.pos, (px(0.25), px(0.75)))
        self.assertEqual((rig.fake.buttons, rig.fake.button_events[0][0]), (0, "click"))

    def test_drag_presses_where_it_started_and_releases_where_it_ended(self):
        rig = Rig(self)
        rig.abs(0.2, 0.5)
        rig.abs(0.2, 0.5, 1)
        rig.abs(0.3, 0.5, 1)
        rig.abs(0.6, 0.4, 1)
        self.assertEqual(rig.fake.buttons, 1)
        rig.abs(0.6, 0.4, 0)
        self.assertEqual(rig.fake.button_events, [("press", 1, px(0.2), px(0.5)), ("release", 1, px(0.6), px(0.4))])
        self.assertEqual(rig.fake.clicks, [])

    def test_long_press_through_the_refresh_stays_down_under_the_watchdog(self):
        rig = Rig(self, watchdog=True)
        rig.abs(0.5, 0.5)
        rig.abs(0.5, 0.5, 1)
        for _ in range(12):  # 3 s, a keep-alive every 250 ms
            rig.clock.advance(0.25)
            rig.abs(0.5, 0.5, 1)
            self.assertEqual(rig.fake.buttons, 1)
        self.assertEqual(rig.fake.watchdog_trips, 0)
        rig.abs(0.5, 0.5, 0)
        self.assertEqual(rig.fake.buttons, 0)
        self.assertEqual(rig.fake.clicks, [])

    def test_scroll_and_relative_moves(self):
        rig = Rig(self)
        rig.send("wheel", v=-3, h=0, buttons=0)
        rig.send("wheel", v=500, h=0, buttons=0)
        self.assertEqual(rig.fake.wheel, [-3, 127])
        rig.send("mouse_rel", dx=300, dy=-5, buttons=0)
        self.assertEqual(rig.fake.rel_moves, [(127, -5), (127, 0), (46, 0)])
        rig.send("mouse_rel", dx=0, dy=0, buttons=4)
        rig.send("mouse_rel", dx=0, dy=0, buttons=0)
        self.assertEqual(rig.fake.clicks, [(None, None, 4)])

    def test_release_all_empties_the_target(self):
        rig = Rig(self)
        rig.kb(0x01, [4, 5])
        rig.abs(0.5, 0.5, 8)
        self.assertEqual((len(rig.fake.keys), rig.fake.buttons), (3, 8))
        rig.send("release_all")
        self.assertEqual((rig.fake.keys, rig.fake.buttons), (set(), 0))

    def test_stop_latches_and_the_refusal_is_recognised(self):
        rig = Rig(self)
        rig.kb(0, [4])
        (stopped,) = rig.send("stop")
        self.assertEqual((stopped.status, stopped.ok, stopped.info["cmd"]), ("STOPPED", True, 0x7F))
        self.assertTrue(rig.fake.killed)
        self.assertEqual(rig.fake.keys, set())
        for result in (rig.kb(0, [5]), rig.abs(0.5, 0.5, 0), rig.send("ping"), rig.send("release_all")):
            self.assertEqual([(r.status, r.ok, r.info["killed"], r.info["cmd"]) for r in result],
                             [("KILLED", False, True, 0x7F)] * len(result))
        self.assertEqual(rig.fake.keys, set())

    def test_driver_state_follows_the_target_through_random_events(self):
        rng = random.Random(11)
        rig = Rig(self, watchdog=True)
        mods, keys, buttons = 0, [], 0
        for step in range(600):
            rig.clock.advance(rng.choice([0.0, 0.0625, 0.125, 0.25]))  # always under the 500 ms watchdog
            roll = rng.random()
            if roll < 0.35:
                mods = rng.choice([0, 0, 1, 2, 3, 0x40])
                keys = rng.sample(range(4, 30), rng.randrange(0, 4))
                rig.kb(mods, keys)
                self.assertEqual(rig.fake.keys, rig.d.kb, step)
            elif roll < 0.8:
                buttons = rng.choice([0, 0, 1, 2, 4, 3, 8])
                rig.abs(rng.random(), rng.random(), buttons)
            elif roll < 0.9:
                rig.send("wheel", v=rng.randrange(-5, 6), h=rng.randrange(-5, 6), buttons=0)
            else:
                rig.send("mouse_rel", dx=rng.randrange(-300, 300), dy=rng.randrange(-300, 300), buttons=buttons)
            self.assertEqual(rig.fake.buttons, rig.d.btn, step)
        self.assertEqual(rig.fake.violations, [])
        self.assertTrue(all(r.ok for r in rig.replies), [r.status for r in rig.replies if not r.ok][:3])
        self.assertEqual(rig.fake.count("DUPLICATE_SUPPRESSED"), 0)
        self.assertEqual(rig.fake.watchdog_trips, 0)

    def test_full_resend_repairs_a_lost_release(self):
        rig = Rig(self)
        rig.kb(0, [4])
        rig.fake.drop_names = {"key_release"}
        rig.kb()  # the release never arrives
        self.assertEqual(rig.fake.keys, {4})
        rig.fake.drop_names = set()
        rig.kb(full=True)
        self.assertEqual(rig.fake.keys, set())


class FakeEsp32Tests(unittest.TestCase):
    """The stand-in must keep the real firmware's rules, or the tests above prove nothing."""

    def setUp(self):
        self.clock = Clock(0.0)
        self.dev = FakeEsp32(clock=self.clock)
        self.seq = 0x100

    def send(self, cmd, payload=b"", seq=None):
        if seq is None:
            self.seq += 1
            seq = self.seq
        replies = self.dev.handle(fake.frame(seq, cmd, payload))
        return [self.parse(r) for r in replies]

    @staticmethod
    def parse(data):
        """(seq, cmd, status) of a reply, after checking the frame itself."""
        assert data[:2] == b"\xaa\x55", data
        assert len(data) == 6 + data[5] + 4, data
        assert struct.unpack(">I", data[-4:])[0] == crc32_ieee(data[:-4]), data
        return (data[2] << 8) | data[3], data[4], data[6:-4].decode("ascii")

    def status(self, cmd, payload=b"", seq=None):
        (seq_, ack, status), = self.send(cmd, payload, seq)
        return status, ack

    def test_reply_frame_format(self):
        self.assertEqual(self.send(0x01, seq=0x1234), [(0x1234, 0x81, "OK")])
        self.assertEqual(self.send(0x10, b"\x04", seq=0x1235), [(0x1235, 0x90, "OK")])

    def test_wrong_sync_and_short_datagrams_get_no_answer(self):
        self.assertEqual(self.dev.handle(b"\x5a\xa5" + fake.frame(1, 1, b"")[2:]), [])
        self.assertEqual(self.dev.handle(fake.frame(1, 1, b"")[:9]), [])
        self.assertEqual(self.dev.handle(b""), [])
        self.assertEqual(self.dev.log, [])

    def test_length_mismatch_is_err_len_and_bad_crc_is_err_crc(self):
        good = fake.frame(5, 0x10, b"\x04")
        self.assertEqual([self.parse(r) for r in self.dev.handle(good + b"\x00")], [(5, 0x7F, "ERR_LEN")])
        self.assertEqual([self.parse(r) for r in self.dev.handle(good[:-1] + b"\x00\x00")], [(5, 0x7F, "ERR_LEN")])
        bad = bytearray(good)
        bad[-1] ^= 1
        self.assertEqual([self.parse(r) for r in self.dev.handle(bytes(bad))], [(5, 0x7F, "ERR_CRC")])
        self.assertEqual(self.dev.keys, set())
        self.assertEqual(self.dev.log, [])

    def test_duplicate_sequence_is_suppressed_not_executed_twice(self):
        self.assertEqual(self.status(0x10, b"\x04", seq=50), ("OK", 0x90))
        self.assertEqual(self.status(0x11, b"\x04", seq=50), ("DUPLICATE_SUPPRESSED", 0x91))
        self.assertEqual(self.dev.keys, {4})  # the release with a used sequence did nothing
        self.assertEqual(self.dev.commands(), [("key_press", b"\x04")])
        self.assertEqual(self.dev.count("DUPLICATE_SUPPRESSED"), 1)

    def test_dedup_window_is_64_sequences(self):
        dedup = fake.SequenceDeduplicator()
        self.assertFalse(dedup.is_duplicate(1000))
        self.assertTrue(dedup.is_duplicate(1000))
        self.assertFalse(dedup.is_duplicate(1010))  # forward
        self.assertFalse(dedup.is_duplicate(1005))  # late, never seen: still new
        self.assertTrue(dedup.is_duplicate(1005))
        self.assertTrue(dedup.is_duplicate(1000))  # inside the window, seen
        self.assertFalse(dedup.is_duplicate(1073))  # 63 behind 1073 is 1010: window moved on
        self.assertTrue(dedup.is_duplicate(1005))   # now 68 behind the newest: stale
        self.assertFalse(dedup.is_duplicate(1073 + 64))  # a jump of 64 or more restarts the window
        self.assertFalse(dedup.is_duplicate(1073 + 64 - 1))
        self.assertTrue(dedup.is_duplicate(1000))  # far behind: stale, suppressed like a duplicate
        wrap = fake.SequenceDeduplicator()
        self.assertFalse(wrap.is_duplicate(0xFFF0))
        self.assertFalse(wrap.is_duplicate(0x0005))  # 21 ahead, across the 16-bit wrap
        self.assertTrue(wrap.is_duplicate(0xFFF0))
        self.assertFalse(wrap.is_duplicate(0xFFF1))

    def test_invalid_key_payloads_are_err_keyboard_and_do_not_use_the_sequence(self):
        for payload in (b"", b"\x00", b"\xa5", b"\xe8", b"\xff", b"\x04\x05"):
            self.assertEqual(self.status(0x10, payload, seq=60), ("ERR_KEYBOARD", 0x90), payload)
        self.assertEqual(self.status(0x11, b"\xff", seq=60), ("ERR_KEYBOARD", 0x91))
        self.assertEqual(self.status(0x10, b"\x04", seq=60), ("OK", 0x90))  # same sequence, valid now
        self.assertEqual(self.dev.keys, {4})

    def test_every_usage_the_firmware_accepts(self):
        valid = [u for u in range(256) if 0 < u < 0xA5 or 0xE0 <= u <= 0xE7]
        for usage in range(256):
            self.dev.reset()
            status = self.status(0x10, bytes([usage]))[0]
            self.assertEqual(status == "OK", usage in valid, usage)

    def test_modifiers_are_usages(self):
        self.status(0x10, b"\xe1")
        self.status(0x10, b"\x04")
        self.assertEqual(self.dev.keys, {0xE1, 4})
        self.assertEqual(self.dev.report, (0x02, (4,)))
        self.status(0x11, b"\xe1")
        self.assertEqual(self.dev.keys, {4})

    def test_pressing_a_held_key_again_is_fine_and_releasing_a_free_key_too(self):
        self.status(0x10, b"\x04")
        self.assertEqual(self.status(0x10, b"\x04")[0], "OK")
        self.assertEqual(self.status(0x11, b"\x09")[0], "OK")
        self.assertEqual(self.dev.key_events, [("press", 4)])  # nothing changed the second time

    def test_a_seventh_key_is_err_key_capacity_but_modifiers_always_fit(self):
        for usage in range(4, 10):
            self.assertEqual(self.status(0x10, bytes([usage]))[0], "OK")
        self.assertEqual(self.status(0x10, b"\x0a")[0], "ERR_KEY_CAPACITY")
        self.assertEqual(self.status(0x10, b"\x04")[0], "OK")  # already held
        for usage in range(0xE0, 0xE8):
            self.assertEqual(self.status(0x10, bytes([usage]))[0], "OK")
        self.assertEqual(len(self.dev.keys), 14)
        self.assertEqual([s for _, _, s in self.dev.rejected], ["ERR_KEY_CAPACITY"])

    def test_key_tap_presses_and_releases(self):
        self.assertEqual(self.status(0x12, b"\x04")[0], "OK")
        self.assertEqual(self.status(0x12, b"\xe1\x01\xf4")[0], "OK")  # shift for 500 ms
        self.assertEqual(self.dev.keys, set())
        self.assertEqual(self.dev.key_events, [("press", 4), ("release", 4), ("press", 0xE1), ("release", 0xE1)])
        self.assertEqual(self.dev.taps, [(4, 0, 35), (0xE1, 0, 500)])
        self.assertEqual(self.status(0x12, b"\x00")[0], "ERR_KEYBOARD")
        self.assertEqual(self.status(0x10, b"\x04\x00\x10")[0], "ERR_KEYBOARD")  # KEY_PRESS has no hold field

    def test_structured_key_payloads(self):
        def structured(name, mods=b"", hold=0):
            return bytes([len(name), len(mods), hold >> 8, hold & 0xFF]) + name + mods

        ok = [(b"a", b"", (4, 0)), (b"A", b"", (4, 2)), (b"enter", b"", (0x28, 0)), (b"f12", b"", (0x45, 0)),
              (b"f1", b"", (0x3A, 0)), (b"x", b"ctrl,shift", (0x1B, 3)), (b"win", b"", (0xE3, 0)),
              (b"!", b"", (0x1E, 2)), (b"\x81", b"", (0xE1, 0)), (b"\xff", b"", (0x77, 0))]
        for name, mods, (key, modifiers) in ok:
            cmd = fake.parse_keyboard("key_press", structured(name, mods, 100))
            self.assertEqual(cmd, fake.Command(key, modifiers, 100), name)
        for name, mods in [(b"f13", b""), (b"nope", b""), (b"a", b"hyper"), (b"a", b"ctrl,"), (b"", b""),
                           (b"\x88", b""), (b"\x80\x80", b"")]:
            self.assertIsNone(fake.parse_keyboard("key_press", structured(name, mods)), (name, mods))
        self.assertIsNone(fake.parse_keyboard("key_press", structured(b"a") + b"x"))  # length must match
        self.assertEqual(self.status(0x10, structured(b"c", b"ctrl"))[0], "OK")
        self.assertEqual(self.dev.keys, {0xE0, 6})  # Ctrl+C: the key owns the modifier
        self.status(0x11, structured(b"c", b"ctrl"))
        self.assertEqual(self.dev.keys, set())

    def test_type_text(self):
        self.assertEqual(self.status(0x13, b"Hi there!")[0], "OK")
        self.assertEqual(self.dev.typed, "Hi there!")
        self.status(0x10, b"\x04")
        self.assertEqual(self.status(0x13, b"x")[0], "ERR_BUSY")  # keys held: the text slot is taken
        self.assertEqual(self.dev.typed, "Hi there!")

    def test_mouse_commands(self):
        self.status(0x20, struct.pack(">HH", 100, 200))
        self.assertEqual((self.dev.pos, self.dev.moves), ((100, 200), [(100, 200)]))
        self.status(0x21, b"\x01\x01")
        self.assertEqual(self.dev.buttons, 1)
        self.status(0x21, b"\x02\x01")
        self.assertEqual(self.dev.buttons, 3)
        self.status(0x21, b"\x01\x00")
        self.assertEqual(self.dev.buttons, 2)
        self.status(0x21, b"\x04\x02")  # action 2 = click
        self.assertEqual(self.dev.clicks, [(100, 200, 4)])
        self.assertEqual(self.dev.buttons, 2)
        self.status(0x22, struct.pack(">HHB", 7, 8, 2))
        self.status(0x22, struct.pack(">HHB", 9, 10, 4))
        self.status(0x22, struct.pack(">HHB", 11, 12, 1))
        self.status(0x22, struct.pack(">HHB", 13, 14, 8))  # anything else clicks the left button
        self.status(0x22, b"\x02")
        self.assertEqual(self.dev.clicks[1:], [(7, 8, 2), (9, 10, 4), (11, 12, 1), (13, 14, 1), (None, None, 2)])
        self.assertEqual(self.dev.pos, (13, 14))
        self.status(0x23, b"\xfd")
        self.status(0x23, b"\x05")
        self.assertEqual(self.dev.wheel, [-3, 5])
        self.status(0x24, b"\x80\x7f")
        self.assertEqual(self.dev.rel_moves, [(-128, 127)])

    def test_short_mouse_payloads_do_nothing_but_are_answered_ok(self):
        for cmd, payload in ((0x20, b"\x00\x01"), (0x21, b"\x01"), (0x22, b""), (0x23, b""), (0x24, b"\x01")):
            self.assertEqual(self.status(cmd, payload)[0], "OK")
        self.assertEqual((self.dev.pos, self.dev.buttons, self.dev.clicks, self.dev.wheel, self.dev.rel_moves),
                         ((0, 0), 0, [], [], []))

    def test_misuse_is_recorded(self):
        self.status(0x20, struct.pack(">HH", 40000, 1))
        self.status(0x21, b"\x00\x01")
        self.status(0x21, b"\x20\x01")
        self.assertEqual(len(self.dev.violations), 3)

    def test_unknown_opcode_is_answered_ok_like_the_firmware_does(self):
        self.assertEqual(self.status(0x77, b"\x01")[0], "OK")
        self.assertEqual(self.dev.unknown, [(0x77, b"\x01")])

    def test_release_all_releases_everything(self):
        self.status(0x10, b"\x04")
        self.status(0x10, b"\xe0")
        self.status(0x21, b"\x01\x01")
        self.assertEqual(self.status(0x02)[0], "OK")
        self.assertEqual((self.dev.keys, self.dev.buttons, self.dev.release_all_count), (set(), 0, 1))
        self.assertIn(("release", 1, 0, 0), self.dev.button_events)

    def test_stop_latches_the_kill_switch(self):
        self.status(0x10, b"\x04")
        self.status(0x21, b"\x01\x01")
        self.assertEqual(self.status(0xFF), ("STOPPED", 0x7F))
        self.assertTrue(self.dev.killed)
        self.assertEqual((self.dev.keys, self.dev.buttons), (set(), 0))
        for cmd, payload in ((0x01, b""), (0x02, b""), (0x10, b"\x04"), (0x20, bytes(4)), (0x23, b"\x01"),
                             (0x13, b"x"), (0x10, b"\xff")):
            self.assertEqual(self.status(cmd, payload), ("KILLED", 0x7F), (cmd, payload))
        self.assertEqual(self.dev.keys, set())
        self.assertEqual(self.dev.wheel, [])
        self.assertEqual(self.status(0xFF), ("STOPPED", 0x7F))  # a second stop is still honoured
        self.assertEqual(self.status(0x03), ("STOPPED", 0x83))  # legacy stop keeps its own reply opcode
        self.dev.reset()
        self.assertEqual(self.status(0x01)[0], "OK")

    def test_stop_ignores_the_duplicate_window_and_the_kill_check_comes_before_key_parsing(self):
        self.status(0xFF, seq=70)
        self.assertEqual(self.status(0xFF, seq=70)[0], "STOPPED")
        self.assertEqual(self.status(0x10, b"\xff", seq=71)[0], "KILLED")  # not ERR_KEYBOARD

    def test_killed_constructor_option(self):
        dev = FakeEsp32(killed=True)
        self.assertEqual(self.parse(dev.handle(fake.frame(1, 0x10, b"\x04"))[0]), (1, 0x7F, "KILLED"))

    def test_loss_options(self):
        dev = FakeEsp32(drop_every=2)
        self.assertEqual(len(dev.handle(fake.frame(1, 1, b""))), 1)
        self.assertEqual(dev.handle(fake.frame(2, 1, b"")), [])  # lost on the way in: not executed
        self.assertEqual(dev.commands(), [("ping", b"")])
        dev = FakeEsp32(drop_reply_every=2)
        self.assertEqual(len(dev.handle(fake.frame(1, 1, b""))), 1)
        self.assertEqual(dev.handle(fake.frame(2, 1, b"")), [])  # executed, reply lost
        self.assertEqual(len(dev.commands()), 2)
        (retry,) = dev.handle(fake.frame(2, 1, b""))  # the PC retransmits
        self.assertEqual(self.parse(retry)[2], "DUPLICATE_SUPPRESSED")
        self.assertEqual(len(dev.commands()), 2)
        dev = FakeEsp32()
        dev.drop_names = {"mouse_scroll"}
        self.assertEqual(dev.handle(fake.frame(1, 0x23, b"\x01")), [])
        self.assertEqual(dev.wheel, [])

    def test_prime_dedup_and_reset(self):
        self.dev.prime_dedup(range(500, 520))
        self.assertEqual(self.status(0x01, seq=510)[0], "DUPLICATE_SUPPRESSED")
        self.assertEqual(self.status(0x01, seq=520)[0], "OK")
        self.dev.reset()
        self.assertEqual(self.status(0x01, seq=510)[0], "OK")

    def test_watchdog_releases_after_500_ms_without_a_press(self):
        dev = FakeEsp32(watchdog=True, clock=self.clock)
        dev.handle(fake.frame(1, 0x10, b"\x04"))
        self.clock.advance(0.4375)
        dev.tick()
        self.assertEqual(dev.keys, {4})
        self.clock.advance(0.0625)
        dev.tick()
        self.assertEqual((dev.keys, dev.watchdog_trips), (set(), 1))
        self.assertEqual(dev.key_events, [("press", 4), ("release", 4)])

    def test_watchdog_is_fed_by_presses_not_by_releases_or_moves(self):
        dev = FakeEsp32(watchdog=True, clock=self.clock)
        dev.handle(fake.frame(1, 0x10, b"\x04"))
        self.clock.advance(0.25)
        dev.handle(fake.frame(2, 0x10, b"\x05"))  # a new press feeds
        self.clock.advance(0.25)
        dev.handle(fake.frame(3, 0x20, bytes(4)))  # a mouse move does not
        dev.handle(fake.frame(4, 0x11, b"\x05"))   # neither does a release
        self.assertEqual(dev.keys, {4})
        self.clock.advance(0.25)
        dev.tick()
        self.assertEqual((dev.keys, dev.watchdog_trips), (set(), 1))
        dev = FakeEsp32(watchdog=True, clock=self.clock)
        dev.handle(fake.frame(1, 0x10, b"\x04"))
        for seq in range(2, 8):  # a re-press every 250 ms keeps it alive
            self.clock.advance(0.25)
            dev.handle(fake.frame(seq, 0x10, b"\x04"))
        self.assertEqual((dev.keys, dev.watchdog_trips), ({4}, 0))

    def test_watchdog_covers_mouse_buttons(self):
        dev = FakeEsp32(watchdog=True, clock=self.clock)
        dev.handle(fake.frame(1, 0x21, b"\x01\x01"))
        self.clock.advance(0.25)
        dev.handle(fake.frame(2, 0x21, b"\x01\x01"))  # re-press
        self.clock.advance(0.375)
        dev.tick()
        self.assertEqual((dev.buttons, dev.watchdog_trips), (1, 0))
        self.clock.advance(0.125)
        dev.tick()
        self.assertEqual((dev.buttons, dev.watchdog_trips), (0, 1))

    def test_watchdog_is_off_by_default(self):
        dev = FakeEsp32(clock=self.clock)
        dev.handle(fake.frame(1, 0x10, b"\x04"))
        self.clock.advance(60)
        dev.tick()
        self.assertEqual(dev.keys, {4})

    def test_driver_refresh_survives_a_release_that_does_not_feed(self):
        rig = Rig(self, watchdog=True)
        rig.kb(0, [4])
        rig.clock.advance(0.125)
        rig.kb(0, [4, 5])
        rig.clock.advance(0.1875)
        rig.kb(0, [4])  # releasing 5 does not feed; the driver adds a re-press of 4
        rig.clock.advance(0.375)
        rig.fake.tick()
        self.assertEqual((rig.fake.keys, rig.fake.watchdog_trips), ({4}, 0))

    def test_udp_server_answers_and_ticks(self):
        dev = FakeEsp32(watchdog=True)
        server = fake.FakeEsp32Udp(dev, delay_ms=0.5)
        server.start()
        try:
            import socket
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.settimeout(2)
                sock.sendto(fake.frame(9, 0x10, b"\x04"), ("127.0.0.1", server.port))
                self.assertEqual(self.parse(sock.recvfrom(2048)[0]), (9, 0x90, "OK"))
            deadline = 40
            while dev.keys and deadline:
                import time
                time.sleep(0.05)
                deadline -= 1
            self.assertEqual((dev.keys, dev.watchdog_trips), (set(), 1))  # the idle server ran the watchdog
        finally:
            server.stop()

    def test_names_from_map(self):
        self.assertEqual(NAMES, fake.DEFAULT_NAMES)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "map.json"
            path.write_text(json.dumps({"firmware": {"key_press": "0x40", "ping": 9, "stop": "CMD_EMERGENCY_STOP",
                                                     "mouse_click": "bogus", "mouse_scroll": None}}), encoding="utf-8")
            names = names_from_map(path)
            self.assertEqual(names[0x40], "key_press")
            self.assertEqual(names[9], "ping")
            self.assertEqual(names[0xFF], "stop")
            self.assertEqual(names[0x22], "mouse_click")
            self.assertEqual(names[0x23], "mouse_scroll")
            self.assertNotIn(0x10, names)
            path.write_text(json.dumps({"commands": {"ping": {"id": "0x01"}}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                names_from_map(path)
            path.write_text("{}", encoding="utf-8")
            self.assertEqual(names_from_map(path), fake.DEFAULT_NAMES)

    def test_clear_history(self):
        self.status(0x10, b"\x04")
        self.status(0x23, b"\x01")
        self.dev.clear_history()
        self.assertEqual((self.dev.log, self.dev.wheel, self.dev.key_events, self.dev.history), ([], [], [], []))
        self.assertEqual(self.dev.keys, {4})  # state is not history


class Ch9329Tests(unittest.TestCase):
    def test_reference_frames(self):
        # Key "a" down and all keys up, from the WCH CH9329 protocol examples.
        self.assertEqual(ch_frame(0x02, bytes([0, 0, 4, 0, 0, 0, 0, 0])).hex(" "),
                         "57 ab 00 02 08 00 00 04 00 00 00 00 00 10")
        self.assertEqual(ch_frame(0x02, bytes(8)).hex(" "), "57 ab 00 02 08 00 00 00 00 00 00 00 00 0c")

    def test_mouse_frames(self):
        d = Ch9329Driver()
        f = d.encode("mouse_abs", x=1.0, y=0.0, buttons=1)[0].data
        self.assertEqual(f[3], 0x04)
        self.assertEqual(f[5:12], bytes([0x02, 0x01, 0xFF, 0x0F, 0, 0, 0]))
        w = d.encode("wheel", v=-1, h=0, buttons=0)[0].data
        self.assertEqual(w[5:10], bytes([0x01, 0, 0, 0, 0xFF]))

    def test_replies(self):
        d = Ch9329Driver()
        ok = bytes([0x57, 0xAB, 0x00, 0x82, 0x01, 0x00])
        ok += bytes([sum(ok) & 0xFF])
        err = bytes([0x57, 0xAB, 0x00, 0xC2, 0x01, 0xE5])
        err += bytes([sum(err) & 0xFF])
        replies = d.feed(b"\x00" + ok + err)
        self.assertEqual([(r.key, r.ok, r.status) for r in replies], [(2, True, "OK"), (2, False, "ERR_PARAM")])


class HeaderTests(unittest.TestCase):
    SAMPLE = """
    #pragma once
    #include <stdint.h>
    /* frame */
    #define SYNC_0 0xAA
    #define SYNC_1 (0x55)  // second sync byte
    static const uint8_t CMD_PING = 0x01;
    constexpr uint8_t CMD_KEY_TAP{0x21};
    enum Command : uint8_t { CMD_MOUSE_ABS = 0x10, CMD_TYPE_TEXT = 34, };
    static constexpr uint16_t POCKETHID_UDP_PORT = 4210;
    #define OTA_PORT 3232
    IPAddress local_IP(192, 168, 1, 77);
    IPAddress gateway(192, 168, 1, 1);
    #define MDNS_HOSTNAME "pockethid-hid"
    """

    def test_parse(self):
        parsed = parse_header(self.SAMPLE)
        ints = parsed["ints"]
        self.assertEqual((ints["SYNC_0"], ints["SYNC_1"]), (0xAA, 0x55))
        self.assertEqual(ints["CMD_PING"], 1)
        self.assertEqual(ints["CMD_KEY_TAP"], 0x21)
        self.assertEqual(ints["CMD_TYPE_TEXT"], 34)
        self.assertEqual(parsed["ips"]["local_IP"], "192.168.1.77")

    def test_read_firmware_never_opens_wifi_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            inc = Path(tmp) / "include"
            inc.mkdir()
            (inc / "protocol_defs.h").write_text(self.SAMPLE, encoding="utf-8")
            (inc / "wifi_config.h").write_text('#define WIFI_PASS "secret"\n#define CMD_EVIL 0x99\n', encoding="utf-8")
            info = read_firmware(tmp)
            self.assertNotIn("CMD_EVIL", info["commands"])
            self.assertEqual(info["sync"], [0xAA, 0x55])
            self.assertEqual(info["ip_candidates"], [{"name": "local_IP", "value": "192.168.1.77"}])
            self.assertEqual(info["port_candidates"][0], {"name": "POCKETHID_UDP_PORT", "value": 4210, "udp": True})
            self.assertTrue(all(p["name"] != "OTA_PORT" for p in info["port_candidates"]))
            self.assertEqual(info["missing"], ["net_config.h"])

    def test_driver_uses_the_header_it_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            inc = Path(tmp) / "include"
            inc.mkdir()
            (inc / "protocol_defs.h").write_text(
                "#define SYNC_0 0x5A\n#define SYNC_1 0xA5\nenum C : uint8_t { CMD_KEY_PRESS = 0x44, CMD_PING = 5 };\n",
                encoding="utf-8")
            info = read_firmware(tmp)
            d = PocketHidDriver({"verified": True}, info["ints"], 1)
            self.assertEqual((d.fw["key_press"], d.fw["ping"], d.sync), (0x44, 5, (0x5A, 0xA5)))


class SplitTests(unittest.TestCase):
    def test_split_relative(self):
        self.assertEqual(split_relative(0, 0), [(0, 0)])
        self.assertEqual(split_relative(-200, 10), [(-127, 10), (-73, 0)])


if __name__ == "__main__":
    unittest.main()
