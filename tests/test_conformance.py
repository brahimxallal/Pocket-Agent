"""Checks the bridge and the fake ESP32 against the firmware's own code and headers.

* conformance/conformance.cpp uses make_frame() and is_stop_frame() exactly as the Pocket HID firmware's
  native tests and stop path define them (needs g++).
* conformance/keyboard_state.cpp compiles the firmware's real keyboard_contract.h (needs g++ and the
  firmware folder, found through the same default as the app's firmware_dir) and runs the same key
  payloads through it and through the fake ESP32 and the driver.
* The opcodes in the driver, the fake and the stub header must equal the real protocol_defs.h.

Everything that needs g++ or the firmware folder is skipped, with the reason, when it is missing.
"""

import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

import fake_esp32 as fake  # noqa: E402

from kvm.config import DEFAULTS  # noqa: E402
from kvm.drivers.pockethid import FIRMWARE_CMDS, PocketHidDriver, build_frame  # noqa: E402
from kvm.headers import parse_header, read_firmware  # noqa: E402

TEST_MAP = json.loads((HERE / "test_map.json").read_text(encoding="utf-8"))
FIRMWARE_DIR = Path(os.environ.get("POCKETHID_FIRMWARE_DIR") or DEFAULTS["link"]["firmware_dir"])
FW_INCLUDE = FIRMWARE_DIR / "include"
HAVE_GPP = shutil.which("g++") is not None
HAVE_KEYBOARD_HEADER = (FW_INCLUDE / "keyboard_contract.h").is_file()
HAVE_PROTOCOL_HEADER = (FW_INCLUDE / "protocol_defs.h").is_file()


def compile_cpp(source, exe, *extra):
    subprocess.run(["g++", "-std=c++17", "-Wall", "-Wextra", "-O1", *extra, "-o", exe, str(source)],
                   check=True, capture_output=True, text=True)


@unittest.skipUnless(HAVE_GPP, "g++ not installed")
class FirmwareConformance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.exe = str(Path(cls.tmp) / "conformance")
        subprocess.run(["g++", "-std=c++11", "-Wall", "-Wextra", "-Werror", "-O1", "-o", cls.exe,
                        str(HERE / "conformance" / "conformance.cpp")], check=True)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def check(self, frames):
        lines = []
        for seq, cmd, payload, data in frames:
            lines.append(f"{seq} {cmd} {payload.hex() or '-'} {data.hex()}")
        result = subprocess.run([self.exe], input="\n".join(lines) + "\n", capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout[-2000:])
        self.assertIn(f"{len(frames)} frames, 0 failures", result.stdout)

    def test_random_frames_match_the_firmware_builder(self):
        rng = random.Random(3)
        frames = []
        for _ in range(500):
            seq, cmd = rng.randrange(65536), rng.randrange(256)
            payload = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 256)))
            frames.append((seq, cmd, payload, build_frame(seq, cmd, payload)))
        self.check(frames)

    def test_bridge_stop_and_hid_frames_are_read_correctly_by_the_firmware(self):
        driver = PocketHidDriver(TEST_MAP, {}, seq_start=65530)  # also crosses the 16-bit wrap
        frames = []
        script = [("stop", {}), ("ping", {}),
                  ("key_report", {"mods": 0x42, "keys": [4, 0xA4]}), ("key_report", {"mods": 0, "keys": []}),
                  ("mouse_abs", {"x": 0.25, "y": 0.75, "buttons": 0}), ("mouse_abs", {"x": 1.0, "y": 0.0, "buttons": 8}),
                  ("mouse_abs", {"x": 1.0, "y": 0.0, "buttons": 0}),
                  ("mouse_abs", {"x": 0.5, "y": 0.5, "buttons": 1}), ("mouse_abs", {"x": 0.5, "y": 0.5, "buttons": 0}),
                  ("mouse_rel", {"dx": 300, "dy": -300, "buttons": 0}), ("wheel", {"v": -2, "h": 0}),
                  ("stop", {}), ("release_all", {}), ("stop", {})]
        for op, args in script:
            for f in driver.encode(op, **args):
                frames.append((f.key, f.data[4], f.data[6:-4], f.data))
        self.assertGreater(len(frames), 14)
        legacy = build_frame(77, 0x03)
        frames.append((77, 0x03, b"", legacy))
        self.check(frames)

    def test_the_fakes_frames_are_valid_too(self):
        frames = [(s, c, p, fake.frame(s, c, p)) for s, c, p in
                  [(1, 0x01, b""), (2, 0x10, b"\x04"), (3, 0xFF, b""), (4, 0x03, b""), (5, 0x22, bytes(5))]]
        self.check(frames)


class HeaderConformance(unittest.TestCase):
    def test_stub_header_matches_the_fake_and_the_driver(self):
        stub = parse_header((HERE / "conformance" / "protocol_defs.h").read_text(encoding="utf-8"))["ints"]
        for symbol, value in fake.HEADER_SYMBOLS.items():
            self.assertEqual(stub[symbol], value, symbol)
        for name, (symbol, value) in FIRMWARE_CMDS.items():
            self.assertEqual(stub[symbol], value, name)
        self.assertEqual((stub["SYNC_0"], stub["SYNC_1"]), (0xAA, 0x55))

    @unittest.skipUnless(HAVE_PROTOCOL_HEADER, f"firmware folder not found: {FIRMWARE_DIR}")
    def test_opcodes_equal_the_real_protocol_defs_h(self):
        ints = read_firmware(str(FIRMWARE_DIR))["ints"]
        for name, (symbol, value) in FIRMWARE_CMDS.items():
            self.assertEqual(ints[symbol], value, f"driver {name}")
        for symbol, value in fake.HEADER_SYMBOLS.items():
            self.assertEqual(ints[symbol], value, f"fake {symbol}")
        self.assertEqual({s for s in ints if s.startswith("CMD_")}, set(fake.HEADER_SYMBOLS))
        self.assertEqual((ints["SYNC_0"], ints["SYNC_1"]), (0xAA, 0x55))
        # With the header found, the shipped map resolves to the same numbers.
        shipped = json.loads((HERE.parent / "protocol" / "pockethid_map.json").read_text(encoding="utf-8"))
        driver = PocketHidDriver(shipped, ints, 1)
        self.assertEqual(driver.fw, {name: value for name, (_, value) in FIRMWARE_CMDS.items()})
        self.assertEqual(driver.sync, (0xAA, 0x55))

    @unittest.skipUnless(HAVE_PROTOCOL_HEADER, f"firmware folder not found: {FIRMWARE_DIR}")
    def test_the_fake_and_firmware_share_core_status_strings(self):
        source = (FIRMWARE_DIR / "src" / "main.cpp").read_text(encoding="utf-8")
        # The fake retains legacy sequence-only DUPLICATE_SUPPRESSED for host
        # compatibility tests. The bundled firmware instead caches the original
        # result; its replay/error behavior is exercised by the native contracts.
        for status in ("OK", "STOPPED", "KILLED", "ERR_CRC", "ERR_LEN", "ERR_KEYBOARD", "ERR_BUSY",
                       "ERR_KEY_CAPACITY"):
            self.assertTrue(f'"{status}"' in source, f"Missing core status: {status}")
        self.assertIn("get_ack_cmd", (FW_INCLUDE / "protocol_defs.h").read_text(encoding="utf-8"))
        self.assertTrue(re.search(r"0x7F", (FW_INCLUDE / "protocol_defs.h").read_text(encoding="utf-8")))


@unittest.skipUnless(HAVE_GPP and HAVE_KEYBOARD_HEADER,
                     "needs g++ and the firmware folder with keyboard_contract.h")
class KeyboardContractConformance(unittest.TestCase):
    """The firmware's real keyboard_contract.h against the fake ESP32's port of it and the driver."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.exe = str(Path(cls.tmp) / "keyboard_state")
        compile_cpp(HERE / "conformance" / "keyboard_state.cpp", cls.exe, "-I", str(FW_INCLUDE))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def firmware(self, lines):
        text = "".join(f"{op:02x} {payload.hex() or '-'}\n" for op, payload in lines)
        result = subprocess.run([self.exe], input=text, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0)
        out = result.stdout.strip().split("\n")
        self.assertEqual(len(out), len(lines))
        return out

    @staticmethod
    def fake_esp(lines):
        dev = fake.FakeEsp32()
        out = []
        for i, (op, payload) in enumerate(lines):
            (reply,) = dev.handle(fake.frame(i + 1, op, payload))
            report = dev.report
            out.append(" ".join([reply[6:-4].decode(), f"{report.modifiers:02x}"] + [f"{k:02x}" for k in report.keys]))
        return out

    def assert_same(self, lines):
        real, fake_out = self.firmware(lines), self.fake_esp(lines)
        for i, (a, b) in enumerate(zip(real, fake_out)):
            self.assertEqual(b, a, f"line {i}: {lines[i][0]:02x} {lines[i][1].hex()}")

    def test_every_single_usage_byte_for_press_release_and_tap(self):
        lines = []
        for opcode in (0x10, 0x11, 0x12):
            for usage in range(256):
                lines += [(opcode, bytes([usage])), (0x02, b"")]
        self.assert_same(lines)
        valid = [line[1][0] for line, out in zip(lines, self.firmware(lines)) if line[0] == 0x10 and out.startswith("OK")]
        self.assertEqual(valid, [u for u in range(256) if 0 < u < 0xA5 or 0xE0 <= u <= 0xE7])

    def test_random_payloads_and_sequences(self):
        rng = random.Random(5)
        names = [b"a", b"Z", b"7", b"0", b"!", b"~", b" ", b"enter", b"tab", b"f1", b"f5", b"f12", b"f13", b"f19",
                 b"ctrl", b"win", b"nope", b"", b"\x81", b"\x88", b"\x90", b"\xff", b"up", b"pagedown"]
        mods = [b"", b"ctrl", b"shift,alt", b"win", b"ctrl,shift,alt,win", b"bad", b"ctrl,", b",ctrl", b"Ctrl"]
        usages = [4, 5, 6, 7, 8, 9, 10, 11, 12, 0x28, 0xE0, 0xE1, 0xE2, 0xE7, 0, 0xA4, 0xA5, 0xE8, 0xFF]
        lines = []
        for _ in range(4000):
            roll = rng.random()
            if roll < 0.1:
                lines.append((0x02, b""))
                continue
            opcode = rng.choice([0x10, 0x10, 0x11, 0x12])
            if roll < 0.6:
                payload = bytes([rng.choice(usages)])
            elif roll < 0.7 and opcode == 0x12:
                payload = bytes([rng.choice(usages), rng.randrange(256), rng.randrange(256)])
            elif roll < 0.95:
                name, extra, hold = rng.choice(names), rng.choice(mods), rng.choice([0, 10, 500, 600])
                head = [len(name), len(extra), hold >> 8, hold & 0xFF]
                if rng.random() < 0.15:
                    head[rng.randrange(2)] ^= rng.randrange(1, 4)  # a length that no longer fits
                payload = bytes(head) + name + extra
            else:
                payload = bytes(rng.randrange(256) for _ in range(rng.randrange(0, 9)))
            lines.append((opcode, payload))
        self.assert_same(lines)
        statuses = {out.split()[0] for out in self.firmware(lines)}
        self.assertIn("ERR_KEY_CAPACITY", statuses)  # the sequences did fill the report
        self.assertIn("ERR_KEYBOARD", statuses)

    def test_what_the_driver_sends_leaves_the_firmware_in_the_state_the_driver_expects(self):
        rng = random.Random(9)
        driver = PocketHidDriver(TEST_MAP, {}, 1)
        lines, boundaries, expected = [], [], []
        for _ in range(500):
            keys = rng.sample([4, 5, 6, 7, 8, 9, 10, 11, 12, 13], rng.randrange(0, 7))  # up to a full report
            mods = rng.choice([0, 0, 1, 2, 3, 0x41, 0x80])
            full = rng.random() < 0.1
            for f in driver.encode("key_report", mods=mods, keys=keys, full=full):
                if f.data[4] in (0x10, 0x11):
                    lines.append((f.data[4], bytes(f.data[6:-4])))
            boundaries.append(len(lines))
            expected.append({0xE0 + b for b in range(8) if mods & (1 << b)} | set(keys))
        out = self.firmware(lines)
        self.assertEqual({o.split()[0] for o in out}, {"OK"})  # releases come first, so it never overflows
        for end, want in zip(boundaries, expected):
            if end == 0:
                continue
            fields = out[end - 1].split()
            held = {0xE0 + b for b in range(8) if int(fields[1], 16) & (1 << b)} | {int(k, 16) for k in fields[2:]}
            self.assertEqual(held, want)


if __name__ == "__main__":
    unittest.main()
