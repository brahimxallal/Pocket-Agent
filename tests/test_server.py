"""The helper's HTTP and WebSocket surface, driving a fake ESP32 v2 over UDP on 127.0.0.1.

Every App here runs on a free port with a temp config (never config.json, never 8765/8766)."""

import base64
import json
import os
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))

from fake_esp32 import FakeEsp32, FakeEsp32Udp, names_from_map  # noqa: E402

from kvm import APP_NAME  # noqa: E402
from kvm.config import Config  # noqa: E402
from kvm.server import App, EventError, validate_event  # noqa: E402
from kvm.ws import OP_CLOSE, OP_PING, OP_PONG, OP_TEXT, accept_key, encode_frame  # noqa: E402

MAP = HERE / "test_map.json"
NAMES = names_from_map(MAP)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def px(value):
    return round(min(max(value, 0.0), 1.0) * 32767)


def wait_for(predicate, timeout=3.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(step)
    return predicate()


class ValidateTests(unittest.TestCase):
    def test_accepts_good_events(self):
        self.assertEqual(validate_event({"t": "kb", "m": 2, "k": [4, 4, 5]}), {"op": "kb", "mods": 2, "keys": [4, 5]})
        self.assertEqual(validate_event({"t": "ma", "x": 1.7, "y": -1, "b": 1})["x"], 1.0)
        self.assertEqual(validate_event({"t": "rel"}), {"op": "release"})
        self.assertIsNone(validate_event({"t": "hello"}))

    def test_rejects_bad_events(self):
        for bad in ({"t": "kb", "m": 300, "k": []}, {"t": "kb", "m": 0, "k": [1, 2, 3, 4, 5, 6, 7]},
                    {"t": "ma", "x": float("nan"), "y": 0}, {"t": "ma", "x": "1", "y": 0},
                    {"t": "steps", "s": []}, {"t": "steps", "s": [[0, [4], 99999]]}, {"t": "nope"}, [],
                    {"t": "kb", "m": True, "k": []}):
            with self.assertRaises(EventError, msg=bad):
                validate_event(bad)


class WsClient:
    """Tiny WebSocket client (masked frames) for tests."""

    def __init__(self, port, token, origin):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=3)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET /ws?token={token} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n"
               f"Origin: {origin}\r\n\r\n")
        self.sock.sendall(req.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                break
            head += chunk
        self.status = int(head.split(b" ")[1]) if head else 0
        self.accept_ok = accept_key(key).encode() in head
        self.buf = b""

    def send(self, obj):
        self.sock.sendall(encode_frame(OP_TEXT, json.dumps(obj).encode(), mask=os.urandom(4)))

    def send_raw(self, opcode, payload):
        self.sock.sendall(encode_frame(opcode, payload, mask=os.urandom(4)))

    def _read(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self):
        b1, b2 = self._read(2)
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack("!H", self._read(2))[0]
        elif n == 127:
            n = struct.unpack("!Q", self._read(8))[0]
        return b1 & 0x0F, self._read(n)

    def recv_until(self, predicate, what="message", timeout=3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            op, data = self.recv()
            if op == OP_TEXT:
                msg = json.loads(data)
                if predicate(msg):
                    return msg
        raise AssertionError(f"no {what}")

    def recv_json(self, kind, timeout=3.0):
        return self.recv_until(lambda m: m.get("t") == kind, f"{kind} message", timeout)

    def close(self):
        self.sock.close()


class AppFixture:
    """An App wired to its own fake ESP32 and a temp config."""

    def __init__(self, verified=True):
        self.tmp = tempfile.mkdtemp()
        self.map_path = Path(self.tmp) / "map.json"
        data = json.loads(MAP.read_text(encoding="utf-8"))
        data["verified"] = verified
        self.map_path.write_text(json.dumps(data), encoding="utf-8")
        self.device = FakeEsp32(NAMES)
        self.udp = FakeEsp32Udp(self.device)
        self.udp.start()
        config = Config(Path(self.tmp) / "config.json")
        config.update({"udp_host": "127.0.0.1", "udp_port": self.udp.port, "map_file": str(self.map_path),
                       "firmware_dir": ""})
        self.port = free_port()
        self.app = App(config, self.port, keep_open=True)
        self.app.bind()
        self.app.start()
        self.thread = threading.Thread(target=self.app.serve, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.port}"
        self.origin = self.base

    def close(self):
        self.app.quit()
        self.thread.join(3)
        self.udp.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def request(self, path, body=None, token=True, origin=True, host=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-KVM-Token"] = self.app.token
        if origin:
            headers["Origin"] = self.origin
        if host:
            headers["Host"] = host
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, headers=headers,
                                     method="POST" if data else "GET")
        try:
            with urllib.request.urlopen(req, timeout=3) as res:
                return res.status, res.read(), dict(res.headers)
        except urllib.error.HTTPError as err:
            return err.code, err.read(), dict(err.headers)

    def ws(self):
        return WsClient(self.port, self.app.token, self.origin)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = AppFixture()
        cls.device = cls.fixture.device
        cls.app = cls.fixture.app
        cls.port = cls.fixture.port
        cls.base = cls.fixture.base
        cls.origin = cls.fixture.origin

    @classmethod
    def tearDownClass(cls):
        cls.fixture.close()

    def request(self, *args, **kwargs):
        return self.fixture.request(*args, **kwargs)

    def setUp(self):
        self.assertTrue(wait_for(lambda: self.app.link.status()["state"] == "up"), self.app.link.status())

    def test_index_embeds_token_and_csp(self):
        status, body, headers = self.request("/", token=False)
        self.assertEqual(status, 200)
        self.assertIn(self.app.token.encode(), body)
        self.assertIn("script-src 'self'", headers["Content-Security-Policy"])
        self.assertIn("worker-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")

    def test_static_files_only_from_the_list(self):
        self.assertEqual(self.request("/app.js", token=False)[0], 200)
        self.assertEqual(self.request("/../kvm/server.py", token=False)[0], 404)
        self.assertEqual(self.request("/config.json", token=False)[0], 404)

    def test_frame_encoder_worker_is_same_origin_static_javascript(self):
        status, body, headers = self.request("/frame-encoder-worker.js", token=False)
        self.assertEqual(status, 200)
        self.assertIn("text/javascript", headers["Content-Type"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn(b"convertToBlob", body)
        self.assertEqual(self.request("/frame-encoder-worker.js", token=False,
                                      host="evil.example:80")[0], 421)

    def test_api_needs_token_origin_and_host(self):
        self.assertEqual(self.request("/api/state", token=False)[0], 403)
        self.assertEqual(self.request("/api/state")[0], 200)
        self.assertEqual(self.request("/api/config", {"link": {}}, origin=False)[0], 403)
        self.assertEqual(self.request("/api/state", host="evil.example:80")[0], 421)  # DNS rebinding

    def test_config_validation(self):
        status, body, _ = self.request("/api/config", {"link": {"udp_host": "999.1.1.1"}})
        self.assertEqual(status, 400)
        self.assertIn("valid IPv4", json.loads(body)["error"])
        status, body, _ = self.request("/api/config", {"timing": {"keepalive_ms": 5}})
        self.assertEqual(status, 400)

    def test_state_describes_the_press_release_command_map(self):
        status, body, _ = self.request("/api/state")
        self.assertEqual(status, 200)
        state = json.loads(body)
        self.assertEqual(state["app"], APP_NAME)
        self.assertTrue(state["map_exists"])
        self.assertEqual(state["config_error"], "")
        driver = state["driver"]
        self.assertTrue(driver["hid_enabled"] and driver["verified"])
        self.assertEqual(driver["commands"]["key_press"], ["0x10"])
        self.assertEqual(driver["commands"]["mouse_move_abs"], ["0x20"])
        self.assertEqual(driver["commands"]["stop"], ["0xFF"])
        self.assertEqual(state["status"]["state"], "up")
        self.assertTrue(state["status"]["hid"])

    def test_websocket_rejects_foreign_origin_and_bad_token(self):
        ws = WsClient(self.port, self.app.token, "http://evil.example")
        self.assertEqual(ws.status, 403)
        ws.close()
        ws = WsClient(self.port, "wrong", self.origin)
        self.assertEqual(ws.status, 403)
        ws.close()

    def test_websocket_drives_the_device_and_releases_on_disconnect(self):
        ws = self.fixture.ws()
        self.assertEqual(ws.status, 101)
        self.assertTrue(ws.accept_ok)
        hello = ws.recv_json("hello")
        self.assertEqual(hello["app"], APP_NAME)
        self.assertTrue(hello["app"].startswith("LocalKVM"))
        ws.send_raw(OP_PING, b"hi")
        op, data = ws.recv()
        while op != OP_PONG:
            op, data = ws.recv()
        self.assertEqual(data, b"hi")
        ws.send({"t": "ping"})
        self.assertTrue(ws.recv_json("ping")["ok"])
        before = self.device.release_all_count
        ws.send({"t": "kb", "m": 2, "k": [4]})
        ws.send({"t": "ma", "x": 0.5, "y": 0.5, "b": 0})
        self.assertTrue(wait_for(lambda: self.device.keys == {0xE1, 0x04} and self.device.pos == (px(0.5), px(0.5))),
                        (self.device.keys, self.device.pos))
        ws.send_raw(OP_CLOSE, struct.pack("!H", 1000))
        ws.close()
        self.assertTrue(wait_for(lambda: self.device.release_all_count > before))
        self.assertEqual(self.device.keys, set())  # never leave a key held on the target

    def test_websocket_click_scroll_and_typing(self):
        ws = self.fixture.ws()
        ws.recv_json("hello")
        self.device.clear_history()
        ws.send({"t": "ma", "x": 0.25, "y": 0.75, "b": 0})
        ws.send({"t": "ma", "x": 0.25, "y": 0.75, "b": 1})
        ws.send({"t": "ma", "x": 0.25, "y": 0.75, "b": 0})
        ws.send({"t": "wh", "v": -3, "h": 0, "b": 0})
        ws.send({"t": "steps", "s": [[2, [0x0B], 5], [0, [], 5], [0, [0x0C], 5], [0, [], 5]]})
        self.assertTrue(wait_for(lambda: self.device.clicks and self.device.wheel
                                 and len(self.device.key_events) >= 6))
        self.assertEqual(self.device.clicks, [(px(0.25), px(0.75), 1)])
        self.assertEqual(sum(self.device.wheel), -3)
        self.assertEqual(self.device.key_events, [("press", 0xE1), ("press", 0x0B), ("release", 0x0B),
                                                  ("release", 0xE1), ("press", 0x0C), ("release", 0x0C)])
        ws.close()
        self.assertTrue(wait_for(lambda: not self.device.keys))

    def test_bad_websocket_messages_are_ignored_not_fatal(self):
        ws = self.fixture.ws()
        ws.recv_json("hello")
        self.device.clear_history()
        ws.send({"t": "kb", "m": 999, "k": []})
        ws.send({"t": "kb", "m": 0, "k": [1, 2, 3, 4, 5, 6, 7]})
        ws.send({"t": "nope"})
        ws.sock.sendall(encode_frame(OP_TEXT, b"{not json", mask=os.urandom(4)))
        ws.send({"t": "kb", "m": 0, "k": [4]})
        self.assertTrue(wait_for(lambda: self.device.keys == {4}))
        self.assertEqual(self.device.key_events, [("press", 4)])
        ws.close()
        self.assertTrue(wait_for(lambda: not self.device.keys))


class ServerMapTests(unittest.TestCase):
    def setUp(self):
        self.fixture = None

    def tearDown(self):
        if self.fixture:
            self.fixture.close()

    def start(self, **kw):
        self.fixture = AppFixture(**kw)
        self.assertTrue(wait_for(lambda: self.fixture.app.link.status()["state"] == "up"),
                        self.fixture.app.link.status())
        return self.fixture

    def test_unverified_map_keeps_the_keyboard_and_mouse_off(self):
        f = self.start(verified=False)
        state = json.loads(f.request("/api/state")[1])
        self.assertFalse(state["driver"]["hid_enabled"])
        self.assertIn("Keyboard and mouse are off", state["status"]["notice"])
        ws = f.ws()
        ws.recv_json("hello")
        ws.send({"t": "kb", "m": 0, "k": [4]})
        ws.send({"t": "ma", "x": 0.5, "y": 0.5, "b": 1})
        ws.send({"t": "ping"})
        self.assertTrue(ws.recv_json("ping")["ok"])
        time.sleep(0.2)
        self.assertEqual([n for n, _ in f.device.commands() if n != "ping"], [])
        ws.close()

    def test_confirming_the_map_turns_the_keyboard_on(self):
        f = self.start(verified=False)
        status, body, _ = f.request("/api/map/verified", {"verified": True})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["driver"]["hid_enabled"])
        self.assertTrue(json.loads(f.map_path.read_text(encoding="utf-8"))["verified"])
        self.assertTrue(wait_for(lambda: f.app.link.status()["state"] == "up"))
        ws = f.ws()
        ws.recv_json("hello")
        ws.send({"t": "kb", "m": 0, "k": [4]})
        self.assertTrue(wait_for(lambda: f.device.keys == {4}))
        self.assertEqual(f.request("/api/map/verified", {"verified": "yes"})[0], 400)
        status, body, _ = f.request("/api/map/verified", {"verified": False})
        self.assertFalse(json.loads(body)["driver"]["hid_enabled"])
        ws.close()

    def test_stop_latches_the_board_and_the_page_is_told(self):
        f = self.start()
        ws = f.ws()
        ws.recv_json("hello")
        ws.send({"t": "kb", "m": 0, "k": [4]})
        self.assertTrue(wait_for(lambda: f.device.keys == {4}))
        ws.send({"t": "stop"})
        notice = ws.recv_until(lambda m: m.get("t") == "notice" and "Emergency stop" in m.get("text", ""), "stop notice")
        self.assertIn("confirmed", notice["text"])
        self.assertTrue(f.device.killed)
        self.assertEqual(f.device.keys, set())
        ws.send({"t": "kb", "m": 0, "k": [5]})
        status = ws.recv_until(lambda m: m.get("t") == "status" and m.get("killed"), "killed status")
        self.assertTrue(status["killed"])
        self.assertEqual(f.device.keys, set())
        self.assertTrue(wait_for(lambda: f.app.link.status()["state"] == "killed"))
        ws.close()


if __name__ == "__main__":
    unittest.main()
