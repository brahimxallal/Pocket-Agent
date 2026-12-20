"""Agent API end to end: real server + link + pockethid driver against the fake ESP32 (127.0.0.1 only).

Never uses the repo's config.json (it points at the real ESP32): every App gets a temp config.
"""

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
from typing import Any, Dict, Optional, Tuple

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_esp32 import FakeEsp32, FakeEsp32Udp  # noqa: E402

from kvm.config import Config  # noqa: E402
from kvm.server import App  # noqa: E402
from kvm.ws import OP_BINARY, OP_TEXT, encode_frame  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"fake-jpeg-body" * 10


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for(predicate, timeout: float = 5.0, step: float = 0.02) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(step)
    return predicate()


class Harness:
    """A LocalKVM Agent server on a free port, talking to a fake ESP32 over UDP on 127.0.0.1."""

    def __init__(self, supervised_mode: bool = False, **fake_options: Any) -> None:
        # Keep writing the retired flag so old configuration compatibility is exercised.
        self.tmp = tempfile.mkdtemp(prefix="lkvm-agent-test-")
        self.device = FakeEsp32(**fake_options)
        self.udp = FakeEsp32Udp(self.device)
        self.udp.start()
        map_path = Path(self.tmp) / "map.json"
        shutil.copy(ROOT / "protocol" / "pockethid_map.json", map_path)
        cfg_path = Path(self.tmp) / "config.json"
        cfg_path.write_text(json.dumps({
            "link": {"protocol": "pockethid", "transport": "udp", "udp_host": "127.0.0.1",
                     "udp_port": self.udp.port, "map_file": str(map_path), "firmware_dir": ""},
            "timing": {"ack_timeout_ms": 80, "max_retries": 3, "keepalive_ms": 150, "ping_ms": 400},
            "agent": {"supervised_mode": supervised_mode},
        }), encoding="utf-8")
        self.config = Config(cfg_path)
        assert not self.config.load_error, self.config.load_error
        self.port = free_port()
        self.app = App(self.config, self.port, keep_open=True)
        self.app.bind()
        self.app.start()
        self.thread = threading.Thread(target=self.app.serve, daemon=True)
        self.thread.start()
        self.token = self.app.agent.token
        assert wait_for(lambda: self.app.link.status()["state"] == "up", 8.0), self.app.link.status()

    def close(self) -> None:
        self.app.quit()
        self.thread.join(5)
        self.udp.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # http
    def call(self, method: str, path: str, body: Optional[Dict[str, Any]] = None,
             headers: Optional[Dict[str, str]] = None, bearer: Optional[str] = "default",
             timeout: float = 30.0) -> Tuple[int, Dict[str, str], bytes]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode() if body is not None else (b"{}" if method == "POST" else None)
        request = urllib.request.Request(url, data=data, method=method)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        if bearer == "default":
            bearer = self.token
        if bearer:
            request.add_header("Authorization", f"Bearer {bearer}")
        for key, value in (headers or {}).items():
            request.add_header(key, value)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def api(self, method: str, route: str, body: Optional[Dict[str, Any]] = None, **kw: Any):
        status, _, raw = self.call(method, f"/api/agent/v1/{route}", body, **kw)
        return status, json.loads(raw.decode() or "{}")


class FakePage:
    """A raw WebSocket client acting as the LocalKVM window that owns the capture card."""

    def __init__(self, harness: Harness, image: bytes = JPEG, size=(1920, 1080)) -> None:
        self.image, self.size = image, size
        self.requests = []
        self.sock = socket.create_connection(("127.0.0.1", harness.port), timeout=5)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            f"GET /ws?token={harness.app.token} HTTP/1.1\r\nHost: 127.0.0.1:{harness.port}\r\n"
            f"Origin: http://127.0.0.1:{harness.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += self.sock.recv(1)
        assert b" 101 " in head.split(b"\r\n")[0], head
        self.closed = False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()
        self.send_json({"t": "hello", "role": "viewer", "caps": ["frames"]})
        self.send_json({"t": "video", "ok": True, "w": size[0], "h": size[1], "label": "Fake capture",
                        "visible": True})

    def send(self, opcode: int, payload: bytes) -> None:
        self.sock.sendall(encode_frame(opcode, payload, mask=os.urandom(4)))

    def send_json(self, msg: Dict[str, Any]) -> None:
        self.send(OP_TEXT, json.dumps(msg).encode())

    def _read(self, n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = self.sock.recv(n - len(data))
            if not chunk:
                raise ConnectionError("closed")
            data += chunk
        return data

    def _loop(self) -> None:
        self.sock.settimeout(None)
        try:
            while not self.closed:
                b1, b2 = self._read(2)
                length = b2 & 0x7F
                if length == 126:
                    length = struct.unpack("!H", self._read(2))[0]
                elif length == 127:
                    length = struct.unpack("!Q", self._read(8))[0]
                payload = self._read(length)
                if b1 & 0x0F != OP_TEXT:
                    continue
                msg = json.loads(payload.decode())
                if msg.get("t") == "frame_req":
                    self.requests.append(msg)
                    self.answer(msg)
        except (OSError, ConnectionError, ValueError):
            pass

    def answer(self, req: Dict[str, Any]) -> None:
        w, h = self.size
        iw = min(w, req.get("max_width") or w)
        ih = round(h * iw / w)
        header = struct.pack(">IHHHHB3x", req["id"], iw, ih, w, h, 1 if req["format"] == "jpeg" else 2)
        self.send(OP_BINARY, header + self.image)

    def close(self) -> None:
        self.closed = True
        try:
            self.sock.close()
        except OSError:
            pass


class AgentApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.h = Harness(watchdog=True)  # the firmware's 500 ms stuck-key watchdog is emulated

    @classmethod
    def tearDownClass(cls) -> None:
        cls.h.close()

    def setUp(self) -> None:
        self.h.app.agent.resume()
        status, _ = self.h.api("POST", "release")
        self.assertEqual(status, 200)
        self.assertTrue(wait_for(lambda: not self.h.app.link.agent_busy()))
        self.d = self.h.device

    # ---- auth -----------------------------------------------------------------------------
    def test_auth(self):
        self.assertEqual(self.h.api("GET", "status", bearer=None)[0], 401)
        self.assertEqual(self.h.api("GET", "status", bearer="x" * 43)[0], 401)
        status, body = self.h.api("GET", "status")
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["app"], "LocalKVM-Agent")
        self.assertEqual(body["link"]["state"], "up")
        self.assertIn("percent", body["coordinates"]["spaces"])
        # A web page from another origin can never use the agent token.
        status, body = self.h.api("GET", "status", headers={"Origin": "http://evil.example"})
        self.assertEqual((status, body["code"]), (403, "bad_origin"))
        # Wrong Host (DNS rebinding) is refused before anything else.
        status, _, _ = self.h.call("GET", "/api/agent/v1/status", headers={"Host": "evil.example"})
        self.assertEqual(status, 421)

    def test_page_token_needs_same_origin_for_post(self):
        page = {"X-KVM-Token": self.h.app.token}
        status, _ = self.h.api("GET", "status", bearer=None, headers=page)
        self.assertEqual(status, 200)
        status, body = self.h.api("POST", "wait", {"ms": 0}, bearer=None, headers=page)
        self.assertEqual((status, body["code"]), (403, "bad_origin"))
        page["Origin"] = f"http://127.0.0.1:{self.h.port}"
        status, body = self.h.api("POST", "wait", {"ms": 0}, bearer=None, headers=page)
        self.assertEqual(status, 200, body)

    def test_agent_token_cannot_change_settings(self):
        status, _, _ = self.h.call("POST", "/api/config", {"link": {"udp_host": "10.0.0.9"}},
                                   headers={"Origin": f"http://127.0.0.1:{self.h.port}"})
        self.assertEqual(status, 403)
        self.assertEqual(self.h.config.link()["udp_host"], "127.0.0.1")

    # ---- mouse ----------------------------------------------------------------------------
    def test_click_percent_is_one_firmware_click(self):
        before = len(self.d.clicks)
        status, body = self.h.api("POST", "click", {"x": 25, "y": 75, "space": "percent"})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["ok"])
        self.assertEqual(body["results"][0]["status"], "done")
        clicks = self.d.clicks[before:]
        self.assertEqual(len(clicks), 1, clicks)
        x, y, button = clicks[0]
        self.assertAlmostEqual(x, round(0.25 * 32767), delta=1)
        self.assertAlmostEqual(y, round(0.75 * 32767), delta=1)
        self.assertEqual(button, 1)

    def test_double_and_right_click(self):
        before = len(self.d.clicks)
        self.assertEqual(self.h.api("POST", "double_click", {"x": 0.5, "y": 0.5, "space": "norm"})[0], 200)
        self.assertEqual(self.h.api("POST", "click", {"x": 500, "y": 500, "space": "norm1000",
                                                       "button": "right"})[0], 200)
        buttons = [c[2] for c in self.d.clicks[before:]]
        self.assertEqual(buttons, [1, 1, 2])

    def test_pixel_space_needs_a_screen(self):
        status, body = self.h.api("POST", "click", {"x": 10, "y": 10})
        self.assertEqual((status, body["code"]), (503, "no_screen"))

    def test_out_of_range_and_bad_requests(self):
        for body in ({"x": 101, "y": 5, "space": "percent"}, {"x": "a", "y": 1, "space": "norm"},
                     {"x": 1, "y": 1, "space": "inches"}, {"x": 1, "y": 1, "space": "norm", "button": "x"}):
            status, result = self.h.api("POST", "click", body)
            self.assertEqual((status, result["code"]), (400, "bad_request"), body)
        status, result = self.h.api("POST", "actions", {"actions": [{"type": "fly"}]})
        self.assertEqual(status, 400)
        self.assertIn("unknown type", result["error"])
        self.assertEqual(self.h.api("POST", "actions", {"actions": []})[0], 400)

    def test_drag_presses_moves_and_releases(self):
        before_moves = len(self.d.moves)
        status, body = self.h.api("POST", "drag", {"x1": 10, "y1": 10, "x2": 60, "y2": 40, "steps": 5,
                                                    "space": "percent"})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.d.buttons, 0)
        self.assertGreaterEqual(len(self.d.moves) - before_moves, 5)
        self.assertAlmostEqual(self.d.pos[0], round(0.6 * 32767), delta=1)
        presses = [e for e in self.d.button_events if e[0] == "press"]
        self.assertTrue(presses, self.d.button_events)

    def test_scroll(self):
        self.d.wheel.clear()
        self.assertEqual(self.h.api("POST", "scroll", {"direction": "down", "amount": 3})[0], 200)
        self.assertEqual(self.h.api("POST", "scroll", {"direction": "up", "amount": 2})[0], 200)
        self.assertEqual(self.h.api("POST", "scroll", {"dy": 4})[0], 200)
        self.assertEqual(self.d.wheel, [-3, 2, -4])

    # ---- keyboard -------------------------------------------------------------------------
    def test_type_text(self):
        start = len(self.d.key_events)
        status, body = self.h.api("POST", "type", {"text": "Hi!", "layout": "us", "speed": "fast"})
        self.assertEqual(status, 200, body)
        self.assertIn("typed 3 characters", body["results"][0]["detail"])
        presses = [u for kind, u in self.d.key_events[start:] if kind == "press"]
        self.assertEqual(presses, [0xE1, 0x0B, 0x0C, 0xE1, 0x1E])
        self.assertEqual(self.d.keys, set())

    def test_type_reports_skipped_characters(self):
        status, body = self.h.api("POST", "type", {"text": "a✓", "layout": "us", "speed": "fast"})
        self.assertEqual(status, 200)
        self.assertIn("skipped", body["results"][0]["detail"])

    def test_key_combo_and_sequence(self):
        start = len(self.d.key_events)
        status, body = self.h.api("POST", "key", {"keys": ["ctrl+c", "enter"]})
        self.assertEqual(status, 200, body)
        events = self.d.key_events[start:]
        self.assertEqual(events[:2], [("press", 0xE0), ("press", 0x06)])
        self.assertIn(("press", 0x28), events)
        self.assertEqual(self.d.keys, set())
        status, body = self.h.api("POST", "key", {"keys": "ctrl+bogus"})
        self.assertEqual(status, 400)
        self.assertIn("bogus", body["error"])

    def test_key_down_is_kept_alive_until_key_up(self):
        status, body = self.h.api("POST", "key_down", {"key": "shift"})
        self.assertEqual(status, 200, body)
        self.assertEqual(self.d.keys, {0xE1})
        trips = self.d.watchdog_trips
        time.sleep(1.2)  # longer than the firmware watchdog: the link must refresh the held key
        self.d.tick()
        self.assertEqual(self.d.keys, {0xE1})
        self.assertEqual(self.d.watchdog_trips, trips)
        status, _ = self.h.api("POST", "key_up", {"key": "shift"})
        self.assertEqual(status, 200)
        self.assertEqual(self.d.keys, set())

    # ---- tickets, pause, release ----------------------------------------------------------
    def test_wait_ticket_and_poll(self):
        status, body = self.h.api("POST", "wait", {"ms": 400, "timeout_ms": 50})
        self.assertEqual((status, body["status"], body["code"]), (504, "pending", "timeout"))
        ticket = body["ticket"]
        self.assertTrue(wait_for(lambda: self.h.api("GET", f"tickets/{ticket}")[1]["status"] == "done", 3))
        self.assertEqual(self.h.api("GET", "tickets/999999")[0], 404)

    def test_pause_refuses_and_resume_allows(self):
        status, body = self.h.api("POST", "pause", {"reason": "operator test"})
        self.assertEqual(status, 200)
        self.assertTrue(body["agent"]["paused"])
        status, body = self.h.api("POST", "click", {"x": 1, "y": 1, "space": "percent"})
        self.assertEqual((status, body["code"]), (409, "paused"))
        self.assertIn("operator test", body["error"])
        self.assertEqual(self.h.api("POST", "resume")[0], 200)
        self.assertEqual(self.h.api("POST", "click", {"x": 1, "y": 1, "space": "percent"})[0], 200)

    def test_pause_cancels_queued_work_and_releases(self):
        results = {}

        def long_job():
            results["r"] = self.h.api("POST", "actions", {"actions": [
                {"type": "key_down", "key": "ctrl"}, {"type": "wait", "ms": 3000},
                {"type": "key_up", "key": "ctrl"}]})

        worker = threading.Thread(target=long_job)
        worker.start()
        self.assertTrue(wait_for(lambda: self.d.keys == {0xE0}, 3))
        self.h.app.agent.pause("human took over")
        worker.join(5)
        status, body = results["r"]
        self.assertEqual(status, 409, body)
        self.assertEqual(body["status"], "cancelled")
        self.assertEqual([r["status"] for r in body["results"]], ["done", "cancelled", "skipped"])
        self.assertTrue(wait_for(lambda: self.d.keys == set(), 3), self.d.keys)

    def test_human_input_pauses_an_active_agent(self):
        self.assertEqual(self.h.api("POST", "move", {"x": 50, "y": 50, "space": "percent"})[0], 200)
        self.h.app.agent.note_human({"op": "ma", "x": 0.1, "y": 0.1, "buttons": 0})
        self.assertFalse(self.h.app.link.agent_paused)  # a plain hover is not a takeover
        self.h.app.agent.note_human({"op": "kb", "mods": 0, "keys": [4]})
        self.assertTrue(self.h.app.link.agent_paused)
        self.assertIn("operator", self.h.app.link.pause_reason)

    def test_release_is_immediate(self):
        self.assertEqual(self.h.api("POST", "key_down", {"key": "alt"})[0], 200)
        self.assertEqual(self.d.keys, {0xE2})
        self.assertEqual(self.h.api("POST", "release")[0], 200)
        self.assertTrue(wait_for(lambda: self.d.keys == set(), 3))

    def test_emergency_stop_needs_confirm(self):
        status, body = self.h.api("POST", "emergency_stop", {})
        self.assertEqual(status, 400)
        self.assertIn("confirm", body["error"])
        self.assertFalse(self.d.killed)

    # ---- screen frames --------------------------------------------------------------------
    def test_screenshot_without_a_page(self):
        status, body = self.h.api("GET", "screenshot")
        self.assertEqual((status, body["code"]), (503, "no_screen"))

    def test_screenshot_relay_and_pixel_clicks(self):
        page = FakePage(self.h)
        try:
            self.assertTrue(wait_for(lambda: self.h.app.agent.frames.size() == (1920, 1080)))
            status, headers, data = self.h.call("GET", "/api/agent/v1/screenshot?format=jpeg&max_width=960&grid=1")
            self.assertEqual(status, 200)
            self.assertEqual(headers["Content-Type"], "image/jpeg")
            self.assertEqual(data, JPEG)
            self.assertEqual((headers["X-Screen-Width"], headers["X-Screen-Height"]), ("1920", "1080"))
            self.assertEqual((headers["X-Image-Width"], headers["X-Image-Height"]), ("960", "540"))
            self.assertEqual(page.requests[-1]["grid"], True)
            status, body = self.h.api("GET", "status")
            self.assertTrue(body["screen"]["available"])
            self.assertEqual(body["screen"]["width"], 1920)
            # Now pixel coordinates work: the centre pixel of a 1920x1080 capture.
            before = len(self.d.clicks)
            status, body = self.h.api("POST", "click", {"x": 959.5, "y": 539.5})
            self.assertEqual(status, 200, body)
            x, y, _ = self.d.clicks[before]
            self.assertAlmostEqual(x, 16384, delta=10)
            self.assertAlmostEqual(y, 16384, delta=20)
        finally:
            page.close()
        self.assertTrue(wait_for(lambda: not self.h.app.agent.frames.screen()["available"]))

    def test_unreadable_frame_is_rejected(self):
        page = FakePage(self.h, image=b"<html>not an image</html>")
        try:
            self.assertTrue(wait_for(lambda: self.h.app.agent.frames.size() is not None))
            status, body = self.h.api("GET", "screenshot")
            self.assertEqual((status, body["code"]), (503, "no_screen"))
            self.assertIn("unreadable", body["error"])
        finally:
            page.close()

    # ---- discovery ------------------------------------------------------------------------
    def test_openapi_and_pages(self):
        status, body = self.h.api("GET", "openapi.json")
        self.assertEqual(status, 200)
        self.assertIn("/click", body["paths"])
        self.assertEqual(self.h.call("GET", "/api/agent/v1/nope")[0], 404)
        if (ROOT / "ui" / "agent.html").exists():
            status, headers, html = self.h.call("GET", "/agent", bearer=None)
            self.assertEqual(status, 200)
            self.assertIn("Content-Security-Policy", headers)
            self.assertIn(self.h.app.console_token.encode(), html)
            self.assertNotIn(self.h.app.token.encode(), html)
        if (ROOT / "ui" / "llms.txt").exists():
            status, headers, _ = self.h.call("GET", "/llms.txt", bearer=None)
            self.assertEqual(status, 200)
            self.assertTrue(headers["Content-Type"].startswith("text/plain"))


class KillSwitchTests(unittest.TestCase):
    def test_emergency_stop_latches_and_agent_is_told(self):
        h = Harness()
        try:
            status, body = h.api("POST", "emergency_stop", {"confirm": True})
            self.assertEqual(status, 200, body)
            self.assertTrue(wait_for(lambda: h.device.killed, 3))
            status, body = h.api("POST", "click", {"x": 50, "y": 50, "space": "percent"})
            self.assertEqual(status, 409, body)
            self.assertEqual(body["code"], "killed")
        finally:
            h.close()

    def test_agent_api_can_be_disabled(self):
        h = Harness()
        try:
            h.config.update_agent({"enabled": False})
            h.app.link.agent_enabled = False
            status, body = h.api("POST", "click", {"x": 50, "y": 50, "space": "percent"})
            self.assertEqual((status, body["code"]), (403, "disabled"))
        finally:
            h.close()


if __name__ == "__main__":
    unittest.main()
