"""Local HTTP + WebSocket server. Binds to 127.0.0.1 only.

Every API call and the WebSocket need the per-run token that is embedded in the served page, and
the Host and Origin headers must name this server. A web page from anywhere else therefore cannot
send keystrokes to the target, even though it runs on the same PC.
"""

from __future__ import annotations

import hmac
import json
import logging
import math
import os
import queue
import re
import secrets
import socket
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from . import APP_NAME, __version__
from .agent import ACTION_TYPES, AgentError, AgentService, build_openapi
from .autosetup import plan_link
from .config import Config, ConfigError
from .drivers.pockethid import write_verified
from .link import Link
from .headers import read_firmware
from .transports import list_serial_ports, pick_link_port
from .ws import WebSocket, WSClosed, accept_key, set_send_timeout, valid_client_key

log = logging.getLogger("localkvm")

UI_DIR = Path(__file__).resolve().parent.parent / "ui"
STATIC = {
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/hid.js": ("hid.js", "text/javascript; charset=utf-8"),
    "/frame.js": ("frame.js", "text/javascript; charset=utf-8"),
    "/calibrate.js": ("calibrate.js", "text/javascript; charset=utf-8"),
    "/frame-encoder-worker.js": ("frame-encoder-worker.js", "text/javascript; charset=utf-8"),
    "/agent.js": ("agent.js", "text/javascript; charset=utf-8"),
    "/agent.css": ("agent.css", "text/css; charset=utf-8"),
    "/llms.txt": ("llms.txt", "text/plain; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
    "/favicon.png": ("favicon.png", "image/png"),
}
PAGES = {"/": "index.html", "/index.html": "index.html", "/agent": "agent.html", "/agent/": "agent.html",
         "/agent.html": "agent.html"}
AGENT_PREFIX = "/api/agent/v1/"
MAX_BODY = 64 * 1024
REJECT_DRAIN_S = 0.2
MAX_STEPS = 40000
WS_MAX_MESSAGE = 8 << 20  # relayed screen frames (binary) can be a few MiB
WS_SEND_TIMEOUT_S = 2.0
_TOKEN_PARAM_RE = re.compile(r"([?&]token=)[^&\s\"']*", re.IGNORECASE)


class EventError(ValueError):
    pass


def _int(msg: Dict[str, Any], key: str, lo: int, hi: int, default: Optional[int] = None) -> int:
    value = msg.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise EventError(f"{key} must be a number")
    value = int(value)
    if not lo <= value <= hi:
        raise EventError(f"{key} out of range")
    return value


def _keys(raw: Any) -> List[int]:
    if not isinstance(raw, list) or len(raw) > 6:
        raise EventError("keys must be a list of at most 6 usages")
    keys: List[int] = []
    for value in raw:
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 255:
            raise EventError("bad key usage")
        if value not in keys:
            keys.append(value)
    return keys


def validate_event(msg: Any) -> Optional[Dict[str, Any]]:
    """Turn one UI message into a link event. Returns None for messages that need no action."""
    if not isinstance(msg, dict):
        raise EventError("message must be an object")
    kind = msg.get("t")
    if kind == "kb":
        return {"op": "kb", "mods": _int(msg, "m", 0, 255), "keys": _keys(msg.get("k", []))}
    if kind == "ma":
        out = {"op": "ma", "buttons": _int(msg, "b", 0, 31, 0)}
        for key in ("x", "y"):
            value = msg.get(key)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise EventError(f"{key} must be a number")
            out[key] = min(max(float(value), 0.0), 1.0)
        return out
    if kind == "mr":
        return {"op": "mr", "dx": _int(msg, "dx", -8192, 8192), "dy": _int(msg, "dy", -8192, 8192),
                "buttons": _int(msg, "b", 0, 31, 0)}
    if kind == "wh":
        return {"op": "wh", "v": _int(msg, "v", -127, 127, 0), "h": _int(msg, "h", -127, 127, 0),
                "buttons": _int(msg, "b", 0, 31, 0)}
    if kind == "steps":
        raw = msg.get("s")
        if not isinstance(raw, list) or not raw or len(raw) > MAX_STEPS:
            raise EventError(f"steps must be a list of 1..{MAX_STEPS} entries")
        steps = []
        for step in raw:
            if not isinstance(step, list) or len(step) != 3:
                raise EventError("each step is [mods, keys, hold_ms]")
            mods, keys, hold = step
            mods = _int({"m": mods}, "m", 0, 255)
            hold = _int({"h": hold}, "h", 0, 3000)
            steps.append((mods, _keys(keys), hold))
        return {"op": "steps", "steps": steps}
    if kind in ("rel", "stop", "ping", "cancel"):
        return {"op": {"rel": "release"}.get(kind, kind)}
    if kind in ("hello", "bye"):
        return None
    raise EventError(f"unknown message type {kind!r}")


class Hub:
    """Fans status messages out to every open UI window from one sender thread, so a slow
    window can never stall the HID link."""

    def __init__(self) -> None:
        self.clients: Set[WebSocket] = set()
        self.lock = threading.Lock()
        self.queue: "queue.Queue[str]" = queue.Queue(maxsize=1024)
        self.last_status = ""
        threading.Thread(target=self._run, name="ui-hub", daemon=True).start()

    def add(self, ws: WebSocket) -> None:
        with self.lock:
            self.clients.add(ws)

    def remove(self, ws: WebSocket) -> int:
        with self.lock:
            self.clients.discard(ws)
            return len(self.clients)

    def count(self) -> int:
        with self.lock:
            return len(self.clients)

    def publish(self, msg: Dict[str, Any]) -> None:
        text = json.dumps(msg, separators=(",", ":"))
        if msg.get("t") == "status":
            self.last_status = text
        try:
            self.queue.put_nowait(text)
        except queue.Full:
            pass

    def _run(self) -> None:
        while True:
            text = self.queue.get()
            with self.lock:
                clients = list(self.clients)
            for ws in clients:
                try:
                    ws.send_text(text)
                except WSClosed:
                    self.remove(ws)
                    ws.close()


class App:
    def __init__(self, config: Config, port: int, keep_open: bool = False) -> None:
        self.config = config
        self.port = port
        self.keep_open = keep_open
        self.token = secrets.token_urlsafe(24)
        self.console_token = secrets.token_urlsafe(24)
        self.hub = Hub()
        self.link = Link(config, self.hub.publish)
        self.agent = AgentService(config, self.link, self.hub.publish)
        self.httpd: Optional[ThreadingHTTPServer] = None
        self.had_client = False
        self.last_client_seen = time.monotonic()
        self.started_at = time.monotonic()
        self.autosetup_notes: List[str] = []
        self._quit = threading.Event()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def hosts(self) -> Set[str]:
        return {f"127.0.0.1:{self.port}", f"localhost:{self.port}"}

    def origins(self) -> Set[str]:
        return {f"http://127.0.0.1:{self.port}", f"http://localhost:{self.port}"}

    def bind(self) -> None:
        handler = type("Handler", (Handler,), {"app": self})

        def handle_error(_server: Any, _request: Any, client_address: Any) -> None:
            # A browser closing a keep-alive connection is normal: log it quietly.
            log.debug("connection from %s ended abruptly", client_address, exc_info=True)

        server_class = type("Server", (ThreadingHTTPServer,), {
            "allow_reuse_address": os.name != "nt",
            "daemon_threads": True,
            "handle_error": handle_error,
        })
        self.httpd = server_class(("127.0.0.1", self.port), handler)

    def autosetup(self) -> List[str]:
        """Fill an empty link from the ports and firmware headers this PC can see (kvm/autosetup.py)."""
        link = self.config.link()
        ports, has_pyserial = list_serial_ports()
        changes, notes = plan_link(link, ports, has_pyserial, read_firmware(link.get("firmware_dir", "")))
        if changes:
            try:
                self.config.update(link=changes)
            except (ConfigError, OSError) as exc:
                log.warning("Automatic link setup was not saved: %s", exc)
                return []
            for note in notes:
                log.info("Automatic link setup: %s", note)
        self.autosetup_notes = notes if changes else []
        return self.autosetup_notes

    def start(self) -> None:
        self.autosetup()
        self.link.start()
        threading.Thread(target=self._watchdog, name="exit-watchdog", daemon=True).start()

    def serve(self) -> None:
        assert self.httpd is not None
        try:
            self.httpd.serve_forever(poll_interval=0.25)
        finally:
            self.link.shutdown()
            self.httpd.server_close()

    def quit(self) -> None:
        if not self._quit.is_set():
            self._quit.set()
            if self.httpd is not None:
                threading.Thread(target=self.httpd.shutdown, daemon=True).start()

    def client_joined(self) -> None:
        self.had_client = True
        self.last_client_seen = time.monotonic()

    def client_left(self) -> None:
        self.last_client_seen = time.monotonic()

    def _watchdog(self) -> None:
        while not self._quit.wait(1.0):
            if self.keep_open:
                continue
            idle = time.monotonic() - self.last_client_seen
            agent_call = self.agent.last_call_at
            if self.hub.count():
                self.last_client_seen = time.monotonic()
            elif agent_call and time.monotonic() - agent_call < 600:
                continue  # an agent is using the API (it may think for a while between calls)
            elif self.had_client and idle > 20:
                log.info("No LocalKVM window for 20 s: shutting down.")
                self.quit()
            elif not self.had_client and time.monotonic() - self.started_at > 600:
                log.info("No window ever connected: shutting down.")
                self.quit()

    def state(self) -> Dict[str, Any]:
        ports, has_pyserial = list_serial_ports()
        link_info = self.link.describe()
        firmware = link_info.get("firmware") or {}
        map_path = self.config.resolve(self.config.link().get("map_file", ""))
        return {
            "app": APP_NAME,
            "version": __version__,
            "config": self.config.snapshot(),
            "config_note": self.config.load_error,
            "status": self.link.status(),
            "driver": link_info.get("driver"),
            "config_error": link_info.get("config_error", ""),
            "firmware": {k: firmware.get(k) for k in ("dir", "found", "missing", "commands", "sync",
                                                      "ip_candidates", "port_candidates",
                                                      "host_candidates", "error")},
            "map_path": str(map_path),
            "map_exists": map_path.is_file(),
            "ports": ports,
            "pyserial": has_pyserial,
            "auto_port": pick_link_port(ports) if has_pyserial else "",
            "autosetup_notes": list(self.autosetup_notes),
        }


class Handler(BaseHTTPRequestHandler):
    app: App
    server_version = f"{APP_NAME}/{__version__}"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # route to our logger, quietly
        text = _TOKEN_PARAM_RE.sub(r"\1REDACTED", fmt % args)
        log.debug("%s %s", self.address_string(), text)

    # ---- helpers ------------------------------------------------------------------
    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in self.app.hosts()

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        return origin is not None and origin in self.app.origins()

    def _token_ok(self, token: Optional[str]) -> bool:
        return bool(token) and hmac.compare_digest(token.encode(), self.app.token.encode())

    def _console_token_ok(self, token: Optional[str]) -> bool:
        return bool(token) and hmac.compare_digest(token.encode(), self.app.console_token.encode())

    def _send(self, status: int, body: bytes, content_type: str, extra: Optional[Dict[str, str]] = None) -> None:
        rejected_body = (status >= 400 and self.command == "POST" and
                         not getattr(self, "_post_body_consumed", False))
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        if rejected_body:
            self.send_header("Connection", "close")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        if rejected_body:
            self._close_rejected_body()

    def _close_rejected_body(self) -> None:
        """Deliver the rejection before a bounded, opaque discard (RFC 9112 section 9.6)."""
        self.close_connection = True
        try:
            self.wfile.flush()
            self.connection.shutdown(socket.SHUT_WR)
            deadline = time.monotonic() + REJECT_DRAIN_S
            remaining_bytes = MAX_BODY
            while remaining_bytes > 0:
                remaining_time = deadline - time.monotonic()
                if remaining_time <= 0:
                    break
                self.connection.settimeout(remaining_time)
                # Use the buffered reader: request-header parsing may already have read body bytes.
                chunk = self.rfile.read1(min(8192, remaining_bytes))
                if not chunk:
                    break
                remaining_bytes -= len(chunk)
        except OSError:
            pass  # Deadline, peer close or reset: never parse or dispatch rejected body bytes.

    def _json(self, status: int, payload: Dict[str, Any]) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": message})

    def _read_json(self) -> Any:
        if self.headers.get("Transfer-Encoding") is not None:
            raise EventError("Transfer-Encoding is not supported")
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0 or length > MAX_BODY:
            raise EventError("missing or oversized body")
        raw = self.rfile.read(length)
        self._post_body_consumed = len(raw) == length
        return json.loads(raw.decode("utf-8"))

    def _api_allowed(self) -> bool:
        if not self._token_ok(self.headers.get("X-KVM-Token")):
            self._error(HTTPStatus.FORBIDDEN, "bad token")
            return False
        origin = self.headers.get("Origin")
        if (self.command == "POST" or origin is not None) and not self._origin_ok():
            self._error(HTTPStatus.FORBIDDEN, "bad origin")
            return False
        return True

    # ---- routes -------------------------------------------------------------------
    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        if not self._host_ok():
            self._error(HTTPStatus.MISDIRECTED_REQUEST, "wrong host")
            return
        path = urllib.parse.urlsplit(self.path).path
        if path == "/ws":
            if self.command != "GET":
                self._send(HTTPStatus.METHOD_NOT_ALLOWED,
                           json.dumps({"error": "method not allowed"}).encode("utf-8"),
                           "application/json; charset=utf-8", {"Allow": "GET"})
                return
            self._websocket()
            return
        if path in PAGES:
            self._page(PAGES[path])
            return
        if path.startswith(AGENT_PREFIX):
            self._agent_request("GET", path[len(AGENT_PREFIX):])
            return
        if path == "/api/hello":
            self._json(HTTPStatus.OK, {"app": APP_NAME, "version": __version__})
            return
        if path == "/api/state":
            if self._api_allowed():
                self._json(HTTPStatus.OK, self.app.state())
            return
        if path in STATIC:
            name, content_type = STATIC[path]
            try:
                body = (UI_DIR / name).read_bytes()
            except OSError:
                self._error(HTTPStatus.NOT_FOUND, "not found")
                return
            self._send(HTTPStatus.OK, body, content_type)
            return
        self._error(HTTPStatus.NOT_FOUND, "not found")

    def do_POST(self) -> None:
        self._post_body_consumed = False
        if not self._host_ok():
            self._error(HTTPStatus.MISDIRECTED_REQUEST, "wrong host")
            return
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith(AGENT_PREFIX):
            self._agent_request("POST", path[len(AGENT_PREFIX):])
            return
        if not self._api_allowed():
            return
        try:
            body = self._read_json()
            if not isinstance(body, dict):
                raise EventError("body must be an object")
            if path == "/api/config":
                _, changed = self.app.config.update(body.get("link"), body.get("timing"))
                if changed:
                    self.app.link.reconfigure()
                    time.sleep(0.05)
                self._json(HTTPStatus.OK, self.app.state())
            elif path == "/api/map/verified":
                verified = body.get("verified")
                if not isinstance(verified, bool):
                    raise EventError("verified must be true or false")
                map_path = self.app.config.resolve_confined(self.app.config.link()["map_file"], is_map=True)
                write_verified(map_path, verified)
                self.app.link.reconfigure()
                time.sleep(0.05)
                self._json(HTTPStatus.OK, self.app.state())
            elif path == "/api/quit":
                self._json(HTTPStatus.OK, {"ok": True})
                self.app.quit()
            else:
                self._error(HTTPStatus.NOT_FOUND, "not found")
        except (ConfigError, EventError) as exc:
            self._error(HTTPStatus.BAD_REQUEST, str(exc))
        except (OSError, ValueError) as exc:
            self._error(HTTPStatus.BAD_REQUEST, f"could not apply: {exc}")

    # ---- agent API (docs/plan/tech_doc.md) ---------------------------------------------
    def _agent_error(self, exc: AgentError) -> None:
        extra: Dict[str, str] = {}
        if exc.code == "busy":
            extra["Retry-After"] = "1"
        if exc.http == HTTPStatus.METHOD_NOT_ALLOWED:
            extra["Allow"] = "GET"
        self._send(exc.http, json.dumps(exc.body()).encode("utf-8"), "application/json; charset=utf-8",
                   extra or None)

    def _agent_auth(self) -> bool:
        """Bearer agent token (local tools) or a viewer/console token from a same-origin page."""
        origin = self.headers.get("Origin")
        auth = self.headers.get("Authorization", "")
        if auth[:7].lower() == "bearer ":
            if not self.app.agent.token_ok(auth[7:].strip()):
                self._agent_error(AgentError("unauthorized", "bad agent token"))
                return False
            if origin is not None and origin not in self.app.origins():
                self._agent_error(AgentError("bad_origin", "requests from web pages are not allowed"))
                return False
            return True
        kvm_token = self.headers.get("X-KVM-Token")
        if self._token_ok(kvm_token) or self._console_token_ok(kvm_token):
            if (self.command == "POST" or origin is not None) and not self._origin_ok():
                self._agent_error(AgentError("bad_origin", "bad origin"))
                return False
            return True
        self._agent_error(AgentError("unauthorized", "send 'Authorization: Bearer <agent token>' "
                                                     "(file agent-token, or LocalKVM.pyw --print-agent-token)"))
        return False

    def _agent_body(self) -> Dict[str, Any]:
        if self.headers.get("Transfer-Encoding") is not None:
            raise AgentError("bad_request", "Transfer-Encoding is not supported")
        length = int(self.headers.get("Content-Length") or 0)
        if length == 0:
            self._post_body_consumed = True
            return {}
        if length < 0 or length > MAX_BODY:
            raise AgentError("bad_request", "body too large")
        try:
            raw = self.rfile.read(length)
            self._post_body_consumed = len(raw) == length
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise AgentError("bad_request", "the body must be JSON") from None
        if not isinstance(body, dict):
            raise AgentError("bad_request", "the body must be a JSON object")
        return body

    def _agent_request(self, method: str, route: str) -> None:
        if not self._agent_auth():
            return
        agent = self.app.agent
        agent.touch()
        try:
            if method == "GET":
                self._agent_get(route)
            else:
                self._agent_post(route, self._agent_body())
        except AgentError as exc:
            self._agent_error(exc)
        except (ConfigError, ValueError) as exc:
            self._agent_error(AgentError("bad_request", str(exc)))
        except (WSClosed, OSError, RuntimeError, IndexError):
            log.warning("Agent request failed internally (%s)", method)
            self._agent_error(AgentError("failed", "Internal request failure; check local service health.", http=500))

    def _agent_get(self, route: str) -> None:
        agent = self.app.agent
        if route == "status":
            self._json(HTTPStatus.OK, agent.status())
        elif route == "screenshot":
            self._screenshot()
        elif route == "openapi.json":
            self._json(HTTPStatus.OK, build_openapi(self.app.url))
        elif route.startswith("tickets/") and route[8:].isdigit():
            status, body = agent.ticket(int(route[8:]))
            self._json(status, body)
        elif route.startswith("requests/"):
            status, body = agent.request(urllib.parse.unquote(route[9:]))
            self._json(status, body)
        else:
            raise AgentError("not_found", f"no GET {AGENT_PREFIX}{route}")

    def _agent_post(self, route: str, body: Dict[str, Any]) -> None:
        agent = self.app.agent
        if route == "actions":
            status, result = agent.run(body.get("actions"), body.get("space"), body.get("timeout_ms"),
                                       body.get("control_epoch"), body.get("observation_id"), body.get("request_id"))
            self._json(status, result)
        elif route in ACTION_TYPES:
            action = {k: v for k, v in body.items() if k not in ("space", "timeout_ms", "control_epoch", "observation_id", "request_id")}
            action["type"] = route
            status, result = agent.run([action], body.get("space"), body.get("timeout_ms"),
                                       body.get("control_epoch"), body.get("observation_id"), body.get("request_id"))
            self._json(status, result)
        elif route == "pause":
            agent.pause(str(body.get("reason") or "paused through the agent API")[:200])
            self._json(HTTPStatus.OK, agent.status())
        elif route == "resume":
            agent.resume()
            self._json(HTTPStatus.OK, agent.status())
        elif route == "release":
            agent.release()
            self._json(HTTPStatus.OK, agent.status())
        elif route == "emergency_stop":
            agent.emergency_stop(body.get("confirm"))
            self._json(HTTPStatus.OK, agent.status())
        else:
            raise AgentError("not_found", f"no POST {AGENT_PREFIX}{route}")

    def _screenshot(self) -> None:
        if self.command == "HEAD":
            raise AgentError("method_not_allowed", "HEAD is not supported for screenshot; use GET",
                             http=HTTPStatus.METHOD_NOT_ALLOWED)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)

        def arg(name: str, default: str) -> str:
            return (query.get(name) or [default])[0]

        fmt = arg("format", "jpeg").lower()
        if fmt not in ("jpeg", "jpg", "png"):
            raise AgentError("bad_request", "format must be jpeg or png")
        fmt = "png" if fmt == "png" else "jpeg"
        try:
            quality = float(arg("quality", "0.85"))
            max_width = int(arg("max_width", "0"))
        except ValueError:
            raise AgentError("bad_request", "quality and max_width must be numbers") from None
        if not (0.1 <= quality <= 1.0) or not (max_width == 0 or 64 <= max_width <= 3840):
            raise AgentError("bad_request", "quality must be 0.1..1 and max_width 64..3840")
        grid = arg("grid", "0").lower() in ("1", "true", "yes")
        fresh = arg("fresh", "0").lower() in ("1", "true", "yes")
        roi = None
        if "roi" in query:
            try:
                values = [int(value) for value in arg("roi", "").split(",")]
                if len(values) != 4:
                    raise ValueError
                roi = dict(zip(("x", "y", "width", "height"), values))
            except ValueError:
                raise AgentError("bad_request", "roi must be x,y,width,height in full-screen pixels") from None
        frame, meta = self.app.agent.observe(fmt, quality, max_width, grid, fresh, roi)
        headers = {
            "X-Screen-Width": str(frame.screen_w), "X-Screen-Height": str(frame.screen_h),
            "X-Image-Width": str(frame.image_w), "X-Image-Height": str(frame.image_h),
            "X-Frame-Age-Ms": str(int(meta["received_age_ms"])),
            "X-Observation-Id": meta["observation_id"], "X-Control-Epoch": meta["control_epoch"],
            "X-Source-Generation": meta["source_generation"], "X-Frame-Freshness": meta["freshness"],
            "X-Source-Mode": meta["source_mode"],
            "X-Source-Age-Basis": meta["source_age_basis"],
        }
        for name, value in meta["roi"].items():
            headers["X-Crop-" + name.title()] = str(value)
        for name, header in (("source_age_ms", "X-Source-Age-Ms"), ("source_seq", "X-Source-Seq"),
                             ("capture_ms", "X-Capture-Ms"), ("encode_ms", "X-Encode-Ms")):
            if meta[name] is not None:
                headers[header] = str(meta[name])
        self._send(HTTPStatus.OK, frame.data, frame.mime, headers)

    def _page(self, name: str) -> None:
        try:
            html = (UI_DIR / name).read_text(encoding="utf-8")
        except OSError:
            self._error(HTTPStatus.NOT_FOUND, f"ui/{name} is missing")
            return
        page_token = self.app.console_token if name == "agent.html" else self.app.token
        html = html.replace("{{TOKEN}}", page_token).replace("{{VERSION}}", __version__)
        port = self.app.port
        csp = ("default-src 'self'; script-src 'self'; worker-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
               f"media-src 'self' blob: mediastream:; connect-src 'self' ws://127.0.0.1:{port} "
               f"ws://localhost:{port}; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
               "form-action 'none'")
        self._send(HTTPStatus.OK, html.encode("utf-8"), "text/html; charset=utf-8",
                   {"Content-Security-Policy": csp,
                    "Permissions-Policy": "camera=(self), microphone=(self), fullscreen=(self), "
                                          "clipboard-read=(self), clipboard-write=(self), "
                                          "keyboard-map=(self)"})

    def _websocket(self) -> None:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        key = self.headers.get("Sec-WebSocket-Key")
        upgrade = self.headers.get("Upgrade", "").lower()
        connection = [t.strip().lower() for t in self.headers.get("Connection", "").split(",")]
        if (upgrade != "websocket" or "upgrade" not in connection or not valid_client_key(key)
                or self.headers.get("Sec-WebSocket-Version") != "13"):
            self._error(HTTPStatus.BAD_REQUEST, "not a websocket request")
            return
        ws_token = (query.get("token") or [""])[0]
        is_viewer = self._token_ok(ws_token)
        is_console = (not is_viewer) and self._console_token_ok(ws_token)
        if not self._origin_ok() or not (is_viewer or is_console):
            self._error(HTTPStatus.FORBIDDEN, "forbidden")
            return
        self.send_response(HTTPStatus.SWITCHING_PROTOCOLS)
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept_key(key))  # type: ignore[arg-type]
        self.end_headers()
        self.wfile.flush()
        self.close_connection = True
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass
        try:
            set_send_timeout(self.connection, WS_SEND_TIMEOUT_S)
        except OSError:
            pass
        ws = WebSocket(self.rfile, self.wfile, max_message=WS_MAX_MESSAGE, sock=self.connection)
        app = self.app
        frames = app.agent.frames
        conn_id = frames.register(ws)
        app.hub.add(ws)
        app.client_joined()
        try:
            ws.send_text(json.dumps({"t": "hello", "app": APP_NAME, "version": __version__}))
            ws.send_text(json.dumps(app.link.status()))
            while True:
                message = ws.recv()
                if not isinstance(message, str):
                    frames.deliver_binary(conn_id, message)  # a screen frame for the agent API
                    continue
                try:
                    msg = json.loads(message)
                    kind = msg.get("t") if isinstance(msg, dict) else None
                    if kind == "hello":
                        frames.hello(conn_id, "console" if is_console else msg.get("role"), msg.get("caps"))
                        continue
                    if kind == "video":
                        frames.video(conn_id, msg)
                        continue
                    if kind == "frame_err":
                        frames.deliver_error(conn_id, msg)
                        continue
                    if kind == "frame_meta":
                        frames.deliver_metadata(conn_id, msg)
                        continue
                    if kind == "agent":
                        action = msg.get("action")
                        if action == "pause":
                            app.agent.pause(str(msg.get("reason") or "paused by the operator")[:200])
                        elif action == "resume":
                            app.agent.resume()
                        elif is_console:
                            log.warning("Ignored unsupported console agent action %r", action)
                            ws.send_text(json.dumps({"t": "error", "code": "forbidden",
                                                     "error": "unsupported agent action on console websocket"}))
                        continue
                    if is_console:
                        log.warning("Rejected non-console WebSocket message type %r", kind)
                        ws.send_text(json.dumps({"t": "error", "code": "forbidden",
                                                 "error": f"message type {kind!r} is not allowed on console websocket"}))
                        continue
                    event = validate_event(msg)
                except (EventError, ValueError) as exc:
                    log.warning("Ignored UI message: %s", exc)
                    continue
                if event is not None:
                    app.agent.note_human(event)
                    app.link.submit(event)
        except WSClosed:
            pass
        except OSError:
            pass
        finally:
            frames.remove(conn_id)
            remaining = app.hub.remove(ws)
            ws.close()
            if remaining == 0:
                # The last window closed (or crashed): never leave a key held on the target.
                app.link.submit({"op": "release"})
            app.client_left()
