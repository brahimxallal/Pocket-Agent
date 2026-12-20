"""USB serial transport, run against a stand-in for the parts of pyserial it uses.

pyserial itself is not installed here: these tests check the transport's own logic (DTR/RTS
held low before opening, stream reassembly across arbitrary splits, both protocols end to end).
"""

import random
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from fake_esp32 import FakeEsp32, names_from_map  # noqa: E402

MAP = HERE / "test_map.json"


class FakePort:
    """What the ESP32 end of a USB serial cable sees: bytes in, bytes out, arbitrary chunking."""

    def __init__(self, respond, seed=1):
        self.respond = respond
        self.rx = bytearray()     # bytes waiting for the PC to read
        self.lock = threading.Lock()
        self.rng = random.Random(seed)
        self.pending = bytearray()

    def from_pc(self, data):
        replies = self.respond(bytes(data))
        with self.lock:
            for reply in replies:
                self.rx += reply

    def read(self, n):
        with self.lock:
            n = min(n, len(self.rx), self.rng.randint(1, 7))  # deliver in small random pieces
            out = bytes(self.rx[:n])
            del self.rx[:n]
            return out

    def waiting(self):
        with self.lock:
            return min(len(self.rx), self.rng.randint(0, 5))


def make_serial_module(port_factory, events):
    mod = types.ModuleType("serial")

    class SerialException(Exception):
        pass

    class Serial:
        def __init__(self):
            self.port = None
            self.baudrate = 9600
            self.timeout = None
            self.write_timeout = None
            self._dtr = True
            self._rts = True
            self.is_open = False
            self.dev = None

        @property
        def dtr(self):
            return self._dtr

        @dtr.setter
        def dtr(self, value):
            events.append(("dtr", value, self.is_open))
            self._dtr = value

        @property
        def rts(self):
            return self._rts

        @rts.setter
        def rts(self, value):
            events.append(("rts", value, self.is_open))
            self._rts = value

        def open(self):
            if self.port == "COM99":
                raise SerialException("could not open port 'COM99': FileNotFoundError")
            events.append(("open", self._dtr, self._rts))
            self.dev = port_factory()
            self.is_open = True

        @property
        def in_waiting(self):
            return self.dev.waiting()

        def read(self, n=1):
            data = self.dev.read(n)
            if not data and self.timeout:
                time.sleep(self.timeout)
            return data

        def write(self, data):
            self.dev.from_pc(data)
            return len(data)

        def close(self):
            self.is_open = False

    mod.Serial = Serial
    mod.SerialException = SerialException
    return mod


def ch9329_respond(buffer):
    """A CH9329: checks the sum and answers CMD|0x80 with status 0 (GET_INFO returns 8 bytes)."""
    out = []
    buffer = bytearray(buffer)
    while len(buffer) >= 6 and buffer[:2] == b"\x57\xab":
        n = 5 + buffer[4] + 1
        frame, buffer = bytes(buffer[:n]), buffer[n:]
        if sum(frame[:-1]) & 0xFF != frame[-1]:
            reply = bytes([0x57, 0xAB, 0x00, frame[3] | 0xC0, 1, 0xE4])
        elif frame[3] == 0x01:
            reply = bytes([0x57, 0xAB, 0x00, 0x81, 8, 0x30, 0x01, 0x02, 0, 0, 0, 0, 0])
        else:
            reply = bytes([0x57, 0xAB, 0x00, frame[3] | 0x80, 1, 0x00])
        out.append(reply + bytes([sum(reply) & 0xFF]))
        CH_LOG.append(frame)
    return out


CH_LOG = []


class SerialLinkTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.tmp = tempfile.mkdtemp()
        self.saved = sys.modules.get("serial")

    def tearDown(self):
        if self.link:
            self.link.shutdown()
        if self.saved is None:
            sys.modules.pop("serial", None)
        else:
            sys.modules["serial"] = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    link = None

    def start(self, protocol, respond, port="COM7"):
        sys.modules["serial"] = make_serial_module(lambda: FakePort(respond), self.events)
        from kvm.config import Config
        from kvm.link import Link

        config = Config(Path(self.tmp) / "config.json")
        config.update({"protocol": protocol, "transport": "serial", "serial_port": port, "serial_baud": 115200,
                       "map_file": str(MAP), "firmware_dir": ""}, {"ping_ms": 300})
        self.messages = []
        self.link = Link(config, self.messages.append, Path(self.tmp) / "state.json")
        self.link.start()
        return self.link

    def wait(self, pred, timeout=4.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if pred():
                return True
            time.sleep(0.01)
        return pred()

    def test_dtr_and_rts_are_released_before_the_port_opens(self):
        device = FakeEsp32(names_from_map(MAP))
        self.start("pockethid", device.handle)
        self.assertTrue(self.wait(lambda: any(e[0] == "open" for e in self.events)))
        opened = next(e for e in self.events if e[0] == "open")
        self.assertEqual(opened, ("open", False, False))  # GPIO0 (kill switch) and EN untouched
        self.assertTrue(all(not e[2] for e in self.events if e[0] in ("dtr", "rts")))

    def test_pockethid_over_a_chunked_serial_stream(self):
        device = FakeEsp32(names_from_map(MAP))
        link = self.start("pockethid", device.handle)
        self.assertTrue(self.wait(lambda: link.status()["state"] == "up"), link.status())
        expected = []
        for i in range(25):
            link.submit({"op": "kb", "mods": 0, "keys": [4 + i]})
            link.submit({"op": "kb", "mods": 0, "keys": []})
            expected += [("press", 4 + i), ("release", 4 + i)]
        self.assertTrue(self.wait(lambda: len(device.key_events) >= len(expected)))
        self.assertEqual(device.key_events, expected)
        self.assertEqual(device.commands()[0], ("release_all", b""))  # resync after the port opened
        self.assertEqual(link.counters["lost"], 0)
        self.assertEqual(device.violations, [])

    def test_pointer_wheel_and_modifiers_over_serial(self):
        device = FakeEsp32(names_from_map(MAP))
        link = self.start("pockethid", device.handle)
        self.assertTrue(self.wait(lambda: link.status()["state"] == "up"), link.status())
        link.submit({"op": "kb", "mods": 0x02, "keys": [4]})
        link.submit({"op": "ma", "x": 0.25, "y": 0.75, "buttons": 0})
        link.submit({"op": "ma", "x": 0.25, "y": 0.75, "buttons": 1})
        link.submit({"op": "ma", "x": 0.25, "y": 0.75, "buttons": 0})
        link.submit({"op": "wh", "v": -2, "h": 0, "buttons": 0})
        self.assertTrue(self.wait(lambda: device.wheel and device.clicks))
        self.assertEqual(device.keys, {0xE1, 4})
        self.assertEqual(device.clicks, [(round(0.25 * 32767), round(0.75 * 32767), 1)])
        self.assertEqual(device.wheel, [-2])

    def test_boot_noise_on_the_line_is_skipped(self):
        # The ROM prints boot text on the same UART before the firmware starts: the parser resyncs.
        device = FakeEsp32(names_from_map(MAP))
        noise = [b"ets Jun  8 2016 00:22:57\r\nrst:0x1 (POWERON_RESET)\r\n", b"\xaa", b"\x00\xff\xaa\xaa"]

        def respond(data):
            replies = device.handle(data)
            return [noise[device.received % len(noise)] + r for r in replies]

        link = self.start("pockethid", respond)
        self.assertTrue(self.wait(lambda: link.status()["state"] == "up"), link.status())
        for i in range(10):
            link.submit({"op": "kb", "mods": 0, "keys": [4 + i]})
            link.submit({"op": "kb", "mods": 0, "keys": []})
        self.assertTrue(self.wait(lambda: len(device.key_events) >= 20))
        self.assertEqual(link.counters["lost"], 0)

    def test_stop_over_serial_latches_the_board(self):
        device = FakeEsp32(names_from_map(MAP))
        link = self.start("pockethid", device.handle)
        self.assertTrue(self.wait(lambda: link.status()["state"] == "up"), link.status())
        link.submit({"op": "kb", "mods": 0, "keys": [4]})
        self.assertTrue(self.wait(lambda: device.keys == {4}))
        link.submit({"op": "stop"})
        self.assertTrue(self.wait(lambda: device.killed))
        self.assertEqual(device.keys, set())
        link.submit({"op": "kb", "mods": 0, "keys": [5]})
        self.assertTrue(self.wait(lambda: link.status()["state"] == "killed"), link.status())
        self.assertEqual(device.keys, set())

    def test_ch9329_over_serial(self):
        CH_LOG.clear()
        link = self.start("ch9329", ch9329_respond)
        self.assertTrue(self.wait(lambda: link.status()["state"] == "up"), link.status())
        link.submit({"op": "kb", "mods": 0x02, "keys": [4]})
        link.submit({"op": "ma", "x": 1.0, "y": 0.5, "buttons": 1})
        link.submit({"op": "wh", "v": -2, "h": 0, "buttons": 0})
        self.assertTrue(self.wait(lambda: any(f[3] == 0x05 and f[9] == 0xFE for f in CH_LOG)))
        kb = next(f for f in CH_LOG if f[3] == 0x02 and f[7] == 4)
        self.assertEqual(kb[5:13], bytes([0x02, 0, 4, 0, 0, 0, 0, 0]))
        ms = next(f for f in CH_LOG if f[3] == 0x04)
        self.assertEqual(ms[5:12], bytes([0x02, 0x01, 0xFF, 0x0F, 0x00, 0x08, 0]))  # x 4095, y 2048

    def test_missing_port_is_reported(self):
        link = self.start("pockethid", lambda b: [], port="COM99")
        self.assertTrue(self.wait(lambda: link.status()["state"] == "error"))
        self.assertIn("COM99", link.status()["text"])

    def test_without_pyserial_the_message_says_how_to_install_it(self):
        sys.modules["serial"] = None  # makes "import serial" fail
        from kvm.transports import SerialTransport, TransportError

        with self.assertRaises(TransportError) as ctx:
            SerialTransport("COM5", 115200).open()
        self.assertIn("pip install pyserial", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
