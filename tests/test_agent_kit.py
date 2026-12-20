"""Tests for agent_kit (client, MCP server, browser-use tools) against a stub agent API.

The real backend (kvm.agent) is not imported and LocalKVM is never started: a small stub HTTP
server on 127.0.0.1:<random port> implements the tech_doc §3 contract and records every request.
browser-use is replaced by a fake module in sys.modules.
"""

import asyncio
import base64
import dataclasses
import inspect
import json
import os
import queue
import socket
import subprocess
import sys
import tempfile
import threading
import types
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent_kit import kvm_client  # noqa: E402
from agent_kit.kvm_client import LocalKVMClient, LocalKVMError  # noqa: E402
from agent_kit.mcp_server import McpServer  # noqa: E402

PREFIX = "/api/agent/v1"
TOKEN = "test-agent-token-0123456789"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
IMAGE_W, IMAGE_H, SCREEN_W, SCREEN_H = 320, 180, 1920, 1080
ACTION_ROUTES = {
    "actions", "click", "double_click", "move", "drag", "scroll", "type", "key", "key_down",
    "key_up", "mouse_down", "mouse_up", "release_all", "wait",
}
CONTROL_ROUTES = {"pause", "resume", "release", "emergency_stop"}


def status_body(paused: bool = False, reason: str = "") -> Dict[str, Any]:
    return {
        "ok": True, "app": "LocalKVM-Agent", "version": "2.0.0",
        "agent": {"enabled": True, "paused": paused, "reason": reason, "active": False, "busy": False,
                  "last_action_ago_s": None},
        "link": {"state": "up", "text": "Connected", "hid": True, "killed": False, "rtt_ms": 4.2},
        "screen": {"available": True, "width": SCREEN_W, "height": SCREEN_H, "label": "USB Video", "age_s": 0.4},
        "coordinates": {"default_space": "px", "spaces": ["px", "norm", "norm1000", "percent"]},
        "typing": {"layouts": ["us", "fr"], "default_layout": "us", "speeds": ["fast", "normal", "careful"]},
        "limits": {"max_actions": 200, "max_text_chars": 5000, "max_timeout_ms": 120000},
    }


class StubState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: List[Dict[str, Any]] = []
        self.fail_next: Optional[tuple] = None  # (status, dict-or-bytes) for the next request
        self.ticket = 0

    def reset(self) -> None:
        with self.lock:
            self.requests = []
            self.fail_next = None

    def posts(self, route: str) -> List[Dict[str, Any]]:
        with self.lock:
            return [r for r in self.requests if r["method"] == "POST" and r["path"] == PREFIX + "/" + route]


class StubHandler(BaseHTTPRequestHandler):
    server_version = "AgentStub/1"

    def log_message(self, format: str, *args: Any) -> None:  # keep test output quiet
        pass

    @property
    def state(self) -> StubState:
        return self.server.state  # type: ignore[attr-defined]

    def _send(self, status: int, body: Any, ctype: str = "application/json", extra: Optional[dict] = None) -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def _record(self, body: Any) -> bool:
        path, _, query = self.path.partition("?")
        with self.state.lock:
            self.state.requests.append({
                "method": self.command, "path": path, "query": dict(urllib.parse.parse_qsl(query)),
                "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body,
            })
            fail, self.state.fail_next = self.state.fail_next, None
        if self.headers.get("Authorization") != "Bearer " + TOKEN:
            self._send(401, {"ok": False, "code": "unauthorized", "error": "missing or bad agent token"})
            return False
        if fail is not None:
            status, payload = fail
            self._send(status, payload, "application/json" if isinstance(payload, dict) else "text/plain")
            return False
        return True

    def do_GET(self) -> None:
        if not self._record(None):
            return
        path = self.path.partition("?")[0]
        if path == PREFIX + "/status":
            self._send(200, status_body())
        elif path == PREFIX + "/screenshot":
            self._send(200, PNG, "image/png", {
                "X-Screen-Width": str(SCREEN_W), "X-Screen-Height": str(SCREEN_H),
                "X-Image-Width": str(IMAGE_W), "X-Image-Height": str(IMAGE_H), "X-Frame-Age-Ms": "42",
                "X-Observation-Id": "stub-observation", "X-Control-Epoch": "stub-epoch",
                "X-Source-Generation": "stub-source-generation", "X-Frame-Freshness": "fresh",
                "X-Source-Age-Ms": "12", "X-Crop-X": "0", "X-Crop-Y": "0",
                "X-Crop-Width": str(SCREEN_W), "X-Crop-Height": str(SCREEN_H),
            })
        elif path.startswith(PREFIX + "/requests/"):
            self._send(200, {"ok": True, "request_id": path.rsplit("/", 1)[1], "status": "done"})
        elif path.startswith(PREFIX + "/tickets/"):
            ticket = int(path.rsplit("/", 1)[1])
            self._send(200, {"ok": True, "ticket": ticket, "status": "done", "elapsed_ms": 3, "results": [],
                             "error": "", "code": ""})
        else:
            self._send(404, {"ok": False, "code": "not_found", "error": "no such route"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            body = "<invalid json>"
        if not self._record(body):
            return
        route = self.path.partition("?")[0][len(PREFIX) + 1:]
        if not isinstance(body, dict):
            self._send(400, {"ok": False, "code": "bad_request", "error": "body must be a JSON object"})
        elif route in CONTROL_ROUTES:
            self._send(200, status_body(paused=route == "pause", reason=body.get("reason", "")))
        elif route in ACTION_ROUTES:
            with self.state.lock:
                self.state.ticket += 1
                ticket = self.state.ticket
            count = len(body.get("actions", [])) if route == "actions" else 1
            results = [{"index": i, "type": route, "ok": True, "status": "done", "detail": ""} for i in range(count)]
            self._send(200, {"ok": True, "ticket": ticket, "status": "done", "elapsed_ms": 7,
                             "results": results, "error": "", "code": ""})
        else:
            self._send(404, {"ok": False, "code": "not_found", "error": "no such route"})


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class StubTestCase(unittest.TestCase):
    """Starts one stub server per test class; requests are cleared before each test."""

    httpd: ThreadingHTTPServer
    state: StubState
    url: str
    tmp: tempfile.TemporaryDirectory
    token_file: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
        cls.httpd.daemon_threads = True
        cls.state = StubState()
        cls.httpd.state = cls.state  # type: ignore[attr-defined]
        cls.url = "http://127.0.0.1:{}".format(cls.httpd.server_address[1])
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.token_file = os.path.join(cls.tmp.name, "agent-token")
        with open(cls.token_file, "w", encoding="utf-8") as fh:
            fh.write(TOKEN + "\n")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def setUp(self) -> None:
        self.state.reset()
        self.client = LocalKVMClient(self.url, token_file=self.token_file, timeout=10)

    def last(self) -> Dict[str, Any]:
        with self.state.lock:
            return self.state.requests[-1]


# ============================================================================ client
class ClientTests(StubTestCase):
    def test_status_sends_bearer_token_and_no_origin(self) -> None:
        st = self.client.status()
        self.assertEqual(st["screen"]["width"], SCREEN_W)
        req = self.last()
        self.assertEqual(req["path"], PREFIX + "/status")
        self.assertEqual(req["headers"]["authorization"], "Bearer " + TOKEN)
        self.assertNotIn("origin", req["headers"])
        self.assertEqual(req["headers"]["host"], self.url[len("http://"):])

    def test_action_bodies_match_tech_doc(self) -> None:
        c = self.client
        cases = [
            (lambda: c.click(10, 20), "click", {"x": 10, "y": 20, "button": "left", "count": 1, "space": "px"}),
            (lambda: c.click(), "click", {"button": "left", "count": 1, "space": "px"}),
            (lambda: c.double_click(0.5, 0.25, space="norm"), "double_click",
             {"x": 0.5, "y": 0.25, "button": "left", "space": "norm"}),
            (lambda: c.move(50, 60, space="percent"), "move", {"x": 50, "y": 60, "space": "percent"}),
            (lambda: c.mouse_down(1, 2, button="right"), "mouse_down",
             {"x": 1, "y": 2, "button": "right", "space": "px"}),
            (lambda: c.mouse_up(), "mouse_up", {"button": "left", "space": "px"}),
            (lambda: c.drag(1, 2, 3, 4), "drag",
             {"x1": 1, "y1": 2, "x2": 3, "y2": 4, "button": "left", "space": "px"}),
            (lambda: c.drag(1, 2, 3, 4, steps=5, hold_ms=100, space="norm1000"), "drag",
             {"x1": 1, "y1": 2, "x2": 3, "y2": 4, "button": "left", "steps": 5, "hold_ms": 100,
              "space": "norm1000"}),
            (lambda: c.scroll(), "scroll", {"direction": "down", "amount": 3, "space": "px"}),
            (lambda: c.scroll("up", 5, x=10, y=20, space="percent"), "scroll",
             {"direction": "up", "amount": 5, "x": 10, "y": 20, "space": "percent"}),
            (lambda: c.type_text("hello"), "type", {"text": "hello"}),
            (lambda: c.type_text("é", layout="fr", speed="careful"), "type",
             {"text": "é", "layout": "fr", "speed": "careful"}),
            (lambda: c.key("ctrl+c"), "key", {"keys": "ctrl+c"}),
            (lambda: c.key(["win+r", "enter"], hold_ms=80), "key", {"keys": ["win+r", "enter"], "hold_ms": 80}),
            (lambda: c.key_down("shift"), "key_down", {"key": "shift"}),
            (lambda: c.key_up("shift"), "key_up", {"key": "shift"}),
            (lambda: c.release_all(), "release_all", {}),
            (lambda: c.wait(250), "wait", {"ms": 250}),
            (lambda: c.click(5, 6, timeout_ms=5000), "click",
             {"x": 5, "y": 6, "button": "left", "count": 1, "space": "px", "timeout_ms": 5000}),
        ]
        for call, route, expected in cases:
            with self.subTest(route=route, expected=expected):
                self.state.reset()
                result = call()
                self.assertTrue(result["ok"])
                req = self.last()
                self.assertEqual(req["method"], "POST")
                self.assertEqual(req["path"], PREFIX + "/" + route)
                self.assertEqual(req["body"], expected)
                self.assertEqual(req["headers"]["content-type"], "application/json")
                self.assertNotIn("origin", req["headers"])

    def test_actions_batch_body(self) -> None:
        steps = [{"type": "click", "x": 50, "y": 50}, {"type": "type", "text": "hi"}]
        result = self.client.actions(steps, space="percent", timeout_ms=4000)
        self.assertEqual(len(result["results"]), 2)
        self.assertEqual(self.last()["body"], {"actions": steps, "space": "percent", "timeout_ms": 4000})

    def test_control_bodies_are_objects(self) -> None:
        self.assertTrue(self.client.pause("lunch")["agent"]["paused"])
        self.assertEqual(self.last()["body"], {"reason": "lunch"})
        self.client.pause()
        self.assertEqual(self.last()["body"], {})
        self.client.resume()
        self.assertEqual((self.last()["path"], self.last()["body"]), (PREFIX + "/resume", {}))
        self.client.release()
        self.assertEqual((self.last()["path"], self.last()["body"]), (PREFIX + "/release", {}))

    def test_point_needs_both_coordinates(self) -> None:
        with self.assertRaises(ValueError):
            self.client.click(10, None)
        self.assertEqual(self.state.requests, [])

    def test_error_shape_becomes_localkvm_error(self) -> None:
        self.state.fail_next = (409, {"ok": False, "code": "paused", "error": "agent paused by the operator",
                                      "ticket": 7, "status": "failed", "results": []})
        with self.assertRaises(LocalKVMError) as ctx:
            self.client.click(1, 1)
        err = ctx.exception
        self.assertEqual(err.code, "paused")
        self.assertEqual(err.status_code, 409)
        self.assertEqual(err.message, "agent paused by the operator")
        self.assertEqual(err.body["status"], "failed")
        self.assertEqual(err.ticket, 7)
        self.assertIn("operator", err.hint)
        self.assertIn("paused", err.describe())

    def test_error_without_json_uses_http_status(self) -> None:
        self.state.fail_next = (502, b"bad gateway")
        with self.assertRaises(LocalKVMError) as ctx:
            self.client.status()
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("failed", 502))
        self.assertEqual(ctx.exception.message, "bad gateway")

    def test_ok_false_with_200_raises(self) -> None:
        self.state.fail_next = (200, {"ok": False, "code": "hid_off", "error": "keyboard/mouse are off"})
        with self.assertRaises(LocalKVMError) as ctx:
            self.client.key("enter")
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("hid_off", 200))

    def test_unauthorized(self) -> None:
        client = LocalKVMClient(self.url, token="wrong-token", timeout=10)
        with self.assertRaises(LocalKVMError) as ctx:
            client.status()
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("unauthorized", 401))

    def test_unreachable_server(self) -> None:
        client = LocalKVMClient("http://127.0.0.1:{}".format(closed_port()), token=TOKEN, timeout=5)
        with self.assertRaises(LocalKVMError) as ctx:
            client.status()
        self.assertEqual((ctx.exception.code, ctx.exception.status_code), ("unreachable", 0))

    def test_proxy_environment_is_ignored(self) -> None:
        bogus = "http://127.0.0.1:{}".format(closed_port())
        env = {"HTTP_PROXY": bogus, "http_proxy": bogus, "ALL_PROXY": bogus, "NO_PROXY": "", "no_proxy": ""}
        with mock.patch.dict(os.environ, env):
            client = LocalKVMClient(self.url, token=TOKEN, timeout=5)
            self.assertTrue(client.status()["ok"])

    def test_screenshot_metadata(self) -> None:
        shot = self.client.screenshot(format="png", quality=0.5, max_width=320, grid=True)
        self.assertEqual(shot.data, PNG)
        self.assertEqual(shot.mime, "image/png")
        self.assertEqual((shot.image_w, shot.image_h, shot.screen_w, shot.screen_h), (320, 180, 1920, 1080))
        self.assertEqual(shot.age_ms, 42.0)
        self.assertEqual(base64.b64decode(shot.base64()), PNG)
        self.assertEqual(shot.to_norm(159.5, 89.5), (0.5, 0.5))
        self.assertNotIn("data", repr(shot))
        req = self.last()
        self.assertEqual(req["path"], PREFIX + "/screenshot")
        self.assertEqual(req["query"], {"format": "png", "quality": "0.5", "max_width": "320", "grid": "1"})
        self.client.screenshot()
        self.assertEqual(self.last()["query"], {"format": "jpeg", "quality": "0.85", "grid": "0"})

    def test_ticket(self) -> None:
        self.assertEqual(self.client.ticket(12)["ticket"], 12)
        self.assertEqual(self.last()["path"], PREFIX + "/tickets/12")
        failed = {"ok": False, "ticket": 5, "status": "failed", "code": "killed", "error": "kill switch on"}
        self.state.fail_next = (409, failed)
        self.assertEqual(self.client.ticket(5), failed)

    def test_emergency_stop_requires_confirm(self) -> None:
        with self.assertRaises(ValueError):
            self.client.emergency_stop()
        with self.assertRaises(ValueError):
            self.client.emergency_stop(confirm="yes")  # type: ignore[arg-type]
        self.assertEqual(self.state.requests, [])
        self.client.emergency_stop(confirm=True)
        self.assertEqual((self.last()["path"], self.last()["body"]), (PREFIX + "/emergency_stop", {"confirm": True}))

    def test_token_sources(self) -> None:
        missing = os.path.join(self.tmp.name, "no-such-token")
        with mock.patch.dict(os.environ, {"LOCALKVM_AGENT_TOKEN": TOKEN}):
            self.assertTrue(LocalKVMClient(self.url).status()["ok"])  # env token
        with mock.patch.dict(os.environ, {"LOCALKVM_AGENT_TOKEN": "env-is-wrong"}):
            # an explicit token_file wins over the environment
            self.assertTrue(LocalKVMClient(self.url, token_file=self.token_file).status()["ok"])
        env = {k: v for k, v in os.environ.items() if k != "LOCALKVM_AGENT_TOKEN"}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(kvm_client, "DEFAULT_TOKEN_FILE", missing):
            client = LocalKVMClient(self.url)  # no error until the first request
            with self.assertRaises(LocalKVMError) as ctx:
                client.status()
            self.assertEqual(ctx.exception.code, "no_token")
            self.assertIn("--print-agent-token", ctx.exception.message)

    def test_base_url_from_env_and_validation(self) -> None:
        with mock.patch.dict(os.environ, {"LOCALKVM_AGENT_URL": self.url + "/"}):
            client = LocalKVMClient(token=TOKEN)
        self.assertEqual(client.base_url, self.url)
        self.assertEqual(client.console_url, self.url + "/agent")
        self.assertTrue(client.status()["ok"])
        with self.assertRaises(ValueError):
            LocalKVMClient("ftp://127.0.0.1:8766", token=TOKEN)

    def test_repr_hides_token(self) -> None:
        self.assertNotIn(TOKEN, repr(LocalKVMClient(self.url, token=TOKEN)))


# ============================================================================ MCP (subprocess)
class McpProcess:
    def __init__(self, url: str, token_file: str) -> None:
        env = {k: v for k, v in os.environ.items() if not k.startswith("LOCALKVM_AGENT_")}
        self.proc = subprocess.Popen(
            [sys.executable, str(ROOT / "agent_kit" / "mcp_server.py"), "--url", url, "--token-file", token_file,
             "--legacy", "--protocol-compatibility", "--tool-surface", "granular"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=str(ROOT),
        )
        self.lines: "queue.Queue[bytes]" = queue.Queue()
        self.stderr: List[bytes] = []
        self.next_id = 0
        self.pumps = [
            threading.Thread(target=self._pump, args=(self.proc.stdout, self.lines.put), daemon=True),
            threading.Thread(target=self._pump, args=(self.proc.stderr, self.stderr.append), daemon=True),
        ]
        for pump in self.pumps:
            pump.start()

    @staticmethod
    def _pump(stream: Any, sink: Any) -> None:
        for line in iter(stream.readline, b""):
            sink(line)

    def send(self, obj: Any) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(obj).encode("utf-8") + b"\n")
        self.proc.stdin.flush()

    def read(self, timeout: float = 20.0) -> Any:
        return json.loads(self.lines.get(timeout=timeout).decode("utf-8"))

    def request(self, method: str, params: Optional[dict] = None) -> Dict[str, Any]:
        self.next_id += 1
        msg: Dict[str, Any] = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        if params is not None:
            msg["params"] = params
        self.send(msg)
        reply = self.read()
        assert reply.get("id") == self.next_id, reply
        return reply

    def call(self, name: str, **arguments: Any) -> Dict[str, Any]:
        reply = self.request("tools/call", {"name": name, "arguments": arguments})
        assert "result" in reply, reply
        return reply["result"]

    def close(self) -> str:
        if self.proc.stdin is not None:
            self.proc.stdin.close()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=10)
        for pump in self.pumps:
            pump.join(timeout=10)
        for stream in (self.proc.stdout, self.proc.stderr):
            if stream is not None:
                stream.close()
        return b"".join(self.stderr).decode("utf-8", "replace")


class McpSubprocessTests(StubTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.mcp = McpProcess(self.url, self.token_file)
        init = self.mcp.request("initialize", {"protocolVersion": "2025-03-26", "capabilities": {},
                                               "clientInfo": {"name": "test", "version": "0"}})
        self.init_result = init["result"]
        self.mcp.send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def tearDown(self) -> None:
        self.stderr_text = self.mcp.close()

    def test_initialize_ping_and_tools_list(self) -> None:
        self.assertEqual(self.init_result["protocolVersion"], "2025-03-26")
        self.assertEqual(self.init_result["capabilities"], {"tools": {}})
        self.assertEqual(self.init_result["serverInfo"]["name"], "localkvm-agent")
        # the notification got no reply: the next line is the ping's answer
        self.assertEqual(self.mcp.request("ping")["result"], {})
        again = self.mcp.request("initialize", {"protocolVersion": "1999-01-01"})
        self.assertEqual(again["error"]["code"], -32600)
        tools = self.mcp.request("tools/list")["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertEqual(names, {
            "screenshot", "status", "click", "double_click", "move", "drag", "scroll", "type_text", "key",
            "key_down", "key_up", "release_all", "wait", "pause", "resume", "ticket_status", "request_status", "cancel",
        })
        for tool in tools:
            self.assertTrue(tool["description"])
            self.assertEqual(tool["inputSchema"]["type"], "object")
        click = next(t for t in tools if t["name"] == "click")
        self.assertEqual(click["inputSchema"]["required"], ["x", "y"])
        self.assertEqual(click["inputSchema"]["properties"]["space"]["default"], "screenshot")

    def test_screenshot_then_click_in_screenshot_space(self) -> None:
        early = self.mcp.call("click", x=10, y=10)
        self.assertTrue(early["isError"])
        self.assertIn("screenshot", early["content"][0]["text"])
        self.assertEqual(self.state.posts("click"), [])

        shot = self.mcp.call("screenshot")
        self.assertFalse(shot["isError"])
        image, text = shot["content"]
        self.assertEqual(image["type"], "image")
        self.assertEqual(image["mimeType"], "image/png")
        self.assertEqual(base64.b64decode(image["data"]), PNG)
        self.assertIn("320x180", text["text"])
        self.assertIn("1920x1080", text["text"])
        self.assertEqual(self.last()["query"]["max_width"], "1280")

        result = self.mcp.call("click", x=160, y=90)
        self.assertFalse(result["isError"], result)
        body = self.state.posts("click")[-1]["body"]
        self.assertEqual(body["space"], "norm")
        self.assertAlmostEqual(body["x"], (160 + 0.5) / IMAGE_W)
        self.assertAlmostEqual(body["y"], (90 + 0.5) / IMAGE_H)
        self.assertEqual((body["button"], body["count"]), ("left", 1))

        self.assertFalse(self.mcp.call("drag", x1=0, y1=0, x2=319, y2=179)["isError"])
        drag = self.state.posts("drag")[-1]["body"]
        self.assertEqual(drag["space"], "norm")
        self.assertAlmostEqual(drag["x1"], 0.5 / IMAGE_W)
        self.assertAlmostEqual(drag["x2"], 319.5 / IMAGE_W)
        self.assertAlmostEqual(drag["y2"], 179.5 / IMAGE_H)

        self.assertFalse(self.mcp.call("click", x=25, y=75, space="percent", button="right")["isError"])
        self.assertEqual(self.state.posts("click")[-1]["body"],
                         {"x": 25, "y": 75, "button": "right", "count": 1, "space": "percent"})

        outside = self.mcp.call("click", x=999, y=10)
        self.assertTrue(outside["isError"])
        self.assertIn("outside", outside["content"][0]["text"])

    def test_tool_errors_and_protocol_errors(self) -> None:
        self.state.fail_next = (409, {"ok": False, "code": "paused", "error": "agent paused by the operator"})
        paused = self.mcp.call("click", x=50, y=50, space="percent")
        self.assertTrue(paused["isError"])
        self.assertIn("paused", paused["content"][0]["text"])

        missing = self.mcp.call("move", x=1)
        self.assertTrue(missing["isError"])
        self.assertIn("'y'", missing["content"][0]["text"])

        unknown_tool = self.mcp.request("tools/call", {"name": "format_disk", "arguments": {}})
        self.assertEqual(unknown_tool["error"]["code"], -32602)
        bad_params = self.mcp.request("tools/call", {"arguments": {}})
        self.assertEqual(bad_params["error"]["code"], -32602)
        unknown_method = self.mcp.request("resources/list")
        self.assertEqual(unknown_method["error"]["code"], -32601)

    def test_typed_text_and_token_never_logged(self) -> None:
        secret = "s3cret-passphrase-XYZ"
        result = self.mcp.call("type_text", text=secret, layout="us")
        self.assertFalse(result["isError"], result)
        self.assertNotIn(secret, result["content"][0]["text"])
        self.assertEqual(self.state.posts("type")[-1]["body"], {"text": secret, "layout": "us"})
        stderr = self.mcp.close()
        self.assertNotIn(secret, stderr)
        self.assertNotIn(TOKEN, stderr)


# ============================================================================ MCP (in process)
class McpInProcessTests(StubTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.server = McpServer(self.client, legacy=True, protocol_compatibility=True)

    def call(self, name: str, **arguments: Any) -> Dict[str, Any]:
        return self.server.call_tool({"name": name, "arguments": arguments})

    def test_jsonrpc_edge_cases(self) -> None:
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertIsNone(self.server.handle({"jsonrpc": "2.0", "id": 4, "result": {}}))
        self.assertEqual(self.server.handle([1])["error"]["code"], -32600)  # type: ignore[index]
        reply = self.server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": []})
        self.assertEqual(reply["error"]["code"], -32602)  # type: ignore[index]

    def test_scroll_key_wait_and_pause(self) -> None:
        self.assertFalse(self.call("scroll", direction="up", amount=2)["isError"])  # no screenshot needed
        self.assertEqual(self.state.posts("scroll")[-1]["body"], {"direction": "up", "amount": 2, "space": "norm"})
        self.call("screenshot", max_width=320)
        self.call("scroll", x=159.5, y=89.5)
        body = self.state.posts("scroll")[-1]["body"]
        self.assertEqual((body["x"], body["y"], body["space"]), (0.5, 0.5, "norm"))
        self.call("key", keys=["ctrl+a", "delete"])
        self.assertEqual(self.state.posts("key")[-1]["body"], {"keys": ["ctrl+a", "delete"]})
        self.assertTrue(self.call("wait")["isError"])
        self.assertTrue(self.call("wait", ms=20000)["isError"])
        self.assertFalse(self.call("wait", ms=100)["isError"])
        self.assertTrue(self.call("click", x=1, y=1, button="thumb")["isError"])
        paused = self.call("pause", reason="human takes over")
        self.assertIn('"paused": true', paused["content"][0]["text"])
        self.assertEqual(self.state.posts("pause")[-1]["body"], {"reason": "human takes over"})
        self.assertFalse(self.call("resume")["isError"])
        self.assertIn("1920", self.call("status")["content"][0]["text"])


# ============================================================================ browser-use tools
def fake_browser_use() -> types.ModuleType:
    module = types.ModuleType("browser_use")

    @dataclasses.dataclass
    class ActionResult:
        extracted_content: Optional[str] = None
        error: Optional[str] = None
        long_term_memory: Optional[str] = None
        is_done: bool = False
        images: Optional[List[Dict[str, Any]]] = None

    class Tools:
        def __init__(self) -> None:
            self.registry: Dict[str, Any] = {}

        def action(self, description: str, **kwargs: Any) -> Any:
            def decorator(func: Any) -> Any:
                self.registry[func.__name__] = (description, func)
                return func
            return decorator

    module.ActionResult = ActionResult  # type: ignore[attr-defined]
    module.Tools = Tools  # type: ignore[attr-defined]
    return module


class BrowserUseToolsTests(StubTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.fake = fake_browser_use()
        with mock.patch.dict(sys.modules, {"browser_use": self.fake}), mock.patch.dict(os.environ, {"ANONYMIZED_TELEMETRY": "false", "BROWSER_USE_CLOUD_SYNC": "false"}):
            from agent_kit.browser_use_tools import build_tools
            self.tools = build_tools(client=self.client, legacy=True)

    def run_tool(self, name: str, **kwargs: Any) -> Any:
        return asyncio.run(self.tools.registry[name][1](**kwargs))

    def test_tools_registered_with_typed_signatures(self) -> None:
        self.assertEqual(set(self.tools.registry), {
            "kvm_status", "kvm_click", "kvm_move", "kvm_drag", "kvm_scroll", "kvm_type", "kvm_key",
            "kvm_release_all", "kvm_observe", "kvm_ticket_status", "kvm_request_status", "kvm_cancel", "kvm_resume",
        })
        for name in ("kvm_click", "kvm_move", "kvm_drag"):
            description = self.tools.registry[name][0]
            self.assertIn("PERCENT", description)
            self.assertIn("observe={}", description)
        params = inspect.signature(self.tools.registry["kvm_click"][1]).parameters
        self.assertEqual([p for p in params], ["x_percent", "y_percent", "button", "double", "observation_id", "request_id", "observe"])
        self.assertIsNone(params["observe"].default)
        self.assertIs(params["x_percent"].annotation, float)  # real types, not strings
        self.assertIs(params["double"].annotation, bool)
        self.assertTrue(inspect.iscoroutinefunction(self.tools.registry["kvm_type"][1]))

    def test_tools_call_client_in_percent_space(self) -> None:
        result = self.run_tool("kvm_click", x_percent=25.0, y_percent=75.0)
        self.assertIsNone(result.error)
        self.assertIn("acknowledged", result.extracted_content)
        self.assertEqual(self.state.posts("click")[-1]["body"],
                         {"x": 25.0, "y": 75.0, "button": "left", "count": 1, "space": "percent"})
        self.run_tool("kvm_click", x_percent=10.0, y_percent=20.0, button="right", double=True)
        self.assertEqual(self.state.posts("click")[-1]["body"],
                         {"x": 10.0, "y": 20.0, "button": "right", "count": 2, "space": "percent"})
        self.run_tool("kvm_move", x_percent=50.0, y_percent=50.0)
        self.assertEqual(self.state.posts("move")[-1]["body"], {"x": 50.0, "y": 50.0, "space": "percent"})
        self.run_tool("kvm_drag", from_x_percent=1.0, from_y_percent=2.0, to_x_percent=3.0, to_y_percent=4.0)
        self.assertEqual(self.state.posts("drag")[-1]["body"],
                         {"x1": 1.0, "y1": 2.0, "x2": 3.0, "y2": 4.0, "button": "left", "space": "percent"})
        self.run_tool("kvm_scroll", direction="up", amount=4)
        self.assertEqual(self.state.posts("scroll")[-1]["body"], {"direction": "up", "amount": 4, "space": "percent"})
        typed = self.run_tool("kvm_type", text="private words", press_enter=True)
        self.assertNotIn("private words", typed.extracted_content)
        self.assertEqual(self.state.posts("actions")[-1]["body"]["actions"],
                         [{"type": "type", "text": "private words"}, {"type": "key", "keys": "enter"}])
        self.run_tool("kvm_key", keys="win+r")
        self.assertEqual(self.state.posts("key")[-1]["body"], {"keys": "win+r"})
        self.run_tool("kvm_release_all")
        self.assertEqual(self.state.posts("release")[-1]["body"], {})
        status = self.run_tool("kvm_status")
        self.assertIn("1920x1080", status.extracted_content)

    def test_errors_become_action_result_error(self) -> None:
        self.state.fail_next = (409, {"ok": False, "code": "paused", "error": "agent paused by the operator"})
        result = self.run_tool("kvm_click", x_percent=50.0, y_percent=50.0)
        self.assertIsNone(result.extracted_content)
        self.assertIn("paused", result.error)
        self.state.fail_next = (503, {"ok": False, "code": "no_screen", "error": "no capture page"})
        status = self.run_tool("kvm_status")
        self.assertIn("no_screen", status.error)

    def test_extends_given_tools_and_exports(self) -> None:
        from agent_kit import browser_use_tools as but
        existing = self.fake.Tools()
        with mock.patch.dict(sys.modules, {"browser_use": self.fake}), mock.patch.dict(os.environ, {"ANONYMIZED_TELEMETRY": "false", "BROWSER_USE_CLOUD_SYNC": "false"}):
            self.assertIs(but.build_tools(client=self.client, tools=existing, legacy=True), existing)
        self.assertIn("kvm_key", existing.registry)
        self.assertTrue(but.CONSOLE_URL.endswith("/agent"))
        self.assertEqual(but.console_url(self.client), self.url + "/agent")
        self.assertIn("--use-fake-ui-for-media-stream", but.recommended_browser_args())
        self.assertEqual(len(but.recommended_browser_args()), 5)
        self.assertIn("PERCENT", but.SYSTEM_HINT)

    def test_missing_browser_use_raises_clear_import_error(self) -> None:
        from agent_kit.browser_use_tools import build_tools
        with mock.patch.dict(sys.modules, {"browser_use": None}), mock.patch.dict(os.environ, {"ANONYMIZED_TELEMETRY": "false", "BROWSER_USE_CLOUD_SYNC": "false"}):
            with self.assertRaises(ImportError) as ctx:
                build_tools(client=self.client, legacy=True)
        self.assertIn("pip install browser-use", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
