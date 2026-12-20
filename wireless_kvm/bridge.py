"""Bounded synchronous control, with one identical exactly-once wire resend."""
import base64
import hashlib
import http.client
import ipaddress
import json
import math
import os
import socket
import ssl
import struct
import threading
import time
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlsplit

from kvm.keys import parse_combo, text_to_steps
from wireless_kvm.sequence_wire import (MAX_HOLD_GAP_MS, MAX_STEPS, NOMINAL_REPORT_MS,
                                       OP_ABSOLUTE, OP_REPORT, WireStep, encode_sequence,
                                       holds_input, nominal_ms, valid_absolute, valid_report)

MAX_FRAME = 512 * 1024


class FrameError(ValueError):
    """A locally classified rejection; code never comes from device text."""

    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code = code
        self.details = dict(details or {})  # local numbers/enums only, never device text


def _windows_immediate_ack(sock):
    if os.name != "nt":
        return
    import ctypes
    dll = ctypes.WinDLL("Ws2_32.dll", use_last_error=True)
    ioctl = dll.WSAIoctl
    ioctl.argtypes = [ctypes.c_size_t, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong,
                      ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    ioctl.restype = ctypes.c_int
    frequency, returned = ctypes.c_ulong(1), ctypes.c_ulong()
    ioctl(sock.fileno(), 0x98000017, ctypes.byref(frequency), ctypes.sizeof(frequency),
          None, 0, ctypes.byref(returned), None, None)  # SIO_TCP_SET_ACK_FREQUENCY


def _configure_control_socket(sock):
    # Older OS/socket implementations may reject any of these options.
    for level, option in ((socket.SOL_SOCKET, socket.SO_KEEPALIVE),
                          (socket.IPPROTO_TCP, socket.TCP_NODELAY),
                          (socket.IPPROTO_TCP, getattr(socket, "TCP_QUICKACK", None))):
        if option is not None:
            try:
                sock.setsockopt(level, option, 1)
            except Exception:
                pass
    try:
        _windows_immediate_ack(sock)
    except Exception:
        pass


class _Step(NamedTuple):
    op: str
    report: bytes
    delay: float = 0


def parse_tailscale_proxy(value):
    """Only an explicit, literal loopback HTTP CONNECT listener is accepted."""
    if value is None:
        return None
    try:
        if not isinstance(value, str) or any(c.isspace() or ord(c) < 32 for c in value):
            raise ValueError
        proxy = urlsplit(value)
        host, port = proxy.hostname, proxy.port
        if (proxy.scheme != "http" or not host or "%" in host
                or not ipaddress.ip_address(host).is_loopback
                or port is None or not 1 <= port <= 65535
                or proxy.username is not None or proxy.password is not None
                or proxy.path not in ("", "/") or proxy.query or proxy.fragment):
            raise ValueError
    except (ValueError, TypeError):
        raise ValueError("Tailscale requires a literal loopback HTTP proxy URL with an explicit port") from None
    return host, port


class Device:
    def __init__(self, url, token_file, ca_file, *, pin_certificate=False, cancelled=None,
                 tailscale_proxy=None):
        self.proxy = parse_tailscale_proxy(tailscale_proxy)
        u = urlsplit(url)
        if u.scheme != "https" or not u.hostname or u.username or u.password or u.path not in ("", "/") or u.query or u.fragment:
            raise ValueError("Device URL must be an HTTPS origin without credentials or path")
        self.cancelled = cancelled
        self.host, self.port = u.hostname, u.port or 443
        self.context = ssl.create_default_context(cafile=str(ca_file))
        if pin_certificate:
            # Explicit cafile loads only the device trust anchor, never OS roots.
            # CERT_REQUIRED stays enabled when its network address changes.
            self.context.check_hostname = False
        self._video_conn = None
        self._control_conn = None
        self._control_used_at = 0.0
        self.token = Path(token_file).read_text(encoding="ascii").strip()
        if len(self.token) != 64 or any(c not in "0123456789abcdef" for c in self.token):
            raise ValueError("Token file must contain a private 32-byte lowercase hex token")

    def _connection(self):
        host, port = self.proxy or (self.host, self.port)
        connection = http.client.HTTPSConnection(host, port, timeout=3, context=self.context)
        if self.proxy is not None:
            # CONNECT carries no bearer. TLS authenticates the device (including
            # its hostname unless explicitly pinned), inside the local tunnel.
            connection.set_tunnel(self.host, self.port)
        return connection

    def prepare_video(self):
        if self._video_conn is None:
            self._video_conn = self._connection()
        if self._video_conn.sock is None:
            try:
                self._video_conn.connect()
            except OSError:
                self.close_video()
                raise

    def close_video(self):
        if self._video_conn is not None:
            self._video_conn.close()
            self._video_conn = None

    def close_control(self):
        if self._control_conn is not None:
            self._control_conn.close()
            self._control_conn = None

    def request(self, method, path, body=b""):
        route = path.partition("?")[0]
        self.last_request_timings = []

        def attempt():
            start = time.monotonic()
            try:
                return self._request_once(method, path, body)
            finally:
                self.last_request_timings.append(round((time.monotonic() - start) * 1000, 2))
        try:
            return attempt()
        except (OSError, http.client.HTTPException):
            # Firmware deduplicates these POSTs by session/seq and identical
            # payload. Reconnect once, without allocating another sequence.
            retryable = ((method == "POST" and route in ("/command", "/sequence"))
                         or (method == "GET" and route in ("/status", "/sequence", "/frames")))
            cancelled = getattr(self, "cancelled", None)
            if (not retryable or method == "POST" and cancelled is not None and cancelled.is_set()):
                raise
            self.close_control()
            return attempt()

    def video_metadata(self):
        """One read-only metadata sample on the video TLS socket; no retry."""
        return self._request_once("GET", "/frames", b"", use_video=True)[0]

    def _request_once(self, method, path, body, *, use_video=False):
        route = path.partition("?")[0]
        video = method == "GET" and (route == "/frame" or use_video and route == "/frames")
        control = not video and ((method == "POST" and route in ("/connect", "/command", "/release", "/sequence"))
                                 or (method == "GET" and route in ("/status", "/sequence", "/frames")))
        if video:
            self.prepare_video()
        # The S3 has two TLS slots. Status shares control instead of evicting
        # either persistent socket through a third connection. Keep idle control
        # connections; a failed input write has one identical deduplicated resend.
        if control and path == "/connect":
            self.close_control()
        if control and self._control_conn is None:
            self._control_conn = self._connection()
        conn = self._video_conn if video else self._control_conn if control else self._connection()
        keep_alive_error = False
        try:
            if control:
                if conn.sock is None:
                    conn.connect()
                _configure_control_socket(conn.sock)
            conn.request(method, path, body, {"Authorization": "Bearer " + self.token,
                                             "Content-Type": "application/octet-stream" if route == "/sequence" and method == "POST" else "application/json"})
            response = conn.getresponse()
            if response.status != 200:
                if response.status == 503 and (video or control):
                    drained = response.read(MAX_FRAME + 1)
                    if len(drained) <= MAX_FRAME and not getattr(response, "will_close", False):
                        keep_alive_error = True
                raise ValueError(f"Device rejected request (HTTP {response.status}); check status and reconnect, never replay uncertain input")
            headers = {k.lower(): v for k, v in response.getheaders()}
            data = response.read(MAX_FRAME + 1)
            if len(data) > MAX_FRAME:
                raise ValueError("Device response exceeds frame limit")
            if route == "/frame":
                if headers.get("content-type") != "image/jpeg":
                    raise ValueError("Device did not return JPEG")
                # A bounded HTTPResponse.read() can return a short body at EOF
                # without raising IncompleteRead. Classify it before JPEG checks.
                declared = headers.get("content-length")
                if declared is not None:
                    expected = int(declared)
                    if not 0 <= expected <= MAX_FRAME:
                        raise ValueError("Invalid frame content length")
                    if len(data) < expected:
                        raise http.client.IncompleteRead(b"", expected - len(data))
                return None, headers, data
            result = json.loads(data)
            if not isinstance(result, dict):
                raise ValueError("Device JSON response must be an object")
            if control:
                self._control_used_at = time.monotonic()
            return result, headers, data
        except Exception:
            if not keep_alive_error:
                if video:
                    self.close_video()
                if control:
                    self.close_control()
            raise
        finally:
            if not video and not control:
                conn.close()


def integer(args, name, lo, hi, default=None):
    value = args.get(name, default)
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f"{name} must be an integer from {lo} to {hi}")
    return value


def coordinate(args, name):
    value = args.get(name)
    if type(value) not in (int, float) or not 0 <= value <= 1 or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number from 0 to 1")
    return round(value * 32767)


def _valid_id(value):
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)


def _absolute_evidence(response):
    evidence = {"revision": 1, "capture": False, "promicro": False,
                "ready": False, "reason": "invalid_capability"}
    if "absolute_pointer" not in response:
        evidence["reason"] = "legacy_capture"
        return evidence
    value = response["absolute_pointer"]
    if not isinstance(value, dict):
        return evidence
    evidence.update(capture=value.get("capture") is True, promicro=value.get("promicro") is True)
    if type(value.get("revision")) is not int:
        return evidence
    if value["revision"] != 1:
        evidence["reason"] = "unsupported_revision"
        return evidence
    if any(type(value.get(key)) is not bool for key in ("capture", "promicro", "ready")):
        return evidence
    reason = value.get("reason")
    if not isinstance(reason, str) or reason not in {
        "ready", "reconnect_required", "legacy_promicro", "unsupported_revision",
        "invalid_capability", "uart_usb_unconfirmed",
    }:
        return evidence
    if value["ready"] != (reason == "ready") or (value["ready"] and not (value["capture"] and value["promicro"])):
        return evidence
    if reason == "legacy_promicro" and value["promicro"]:
        return evidence
    evidence.update(ready=value["ready"], reason=reason)
    return evidence


class Bridge:
    def __init__(self, device):
        self.device = device
        self.session = None
        self.control_boot = None
        self.absolute_pointer = {"revision": 1, "capture": False, "promicro": False,
                                 "ready": False, "reason": "reconnect_required"}
        self.seq = 0
        self.features = {}
        self.link_report_ms = 18
        self.held = {}
        self.buttons = 0
        self.history = {}
        self.last_frame = 0
        self.frame_boot = ""
        self.last_input = 0.0
        self.lock = threading.Lock()
        self.cancelled = threading.Event()
        if isinstance(device, Device):
            device.cancelled = self.cancelled

    def connect(self):
        with self.lock:
            self._disconnect("reconnect_required")
            self.absolute_pointer.update(capture=False, promicro=False)
            try:
                result, _, _ = self.device.request("POST", "/connect", b"{}")
                session = result.get("session")
                if not _valid_id(session):
                    raise ValueError("Invalid device session")
                watchdog = result["watchdog_ms"]
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                self._disconnect("uart_usb_unconfirmed")
                raise
            self.session, self.seq = session, 0
            self._transport_info(result)
            boot = result.get("boot_id")
            self.control_boot = boot if _valid_id(boot) else None
            self.absolute_pointer = _absolute_evidence(result)
            if self.absolute_pointer["ready"] and self.control_boot is None:
                self.absolute_pointer.update(ready=False, reason="invalid_capability")
            self.last_input = time.monotonic()
            return {"connected": True, "session": session, "watchdog_ms": watchdog,
                    "boot_id": self.control_boot, "absolute_pointer": self.absolute_pointer.copy(),
                    "note": "Connection releases all input. Held keys/buttons expire after 1500 ms without new input."}

    def _transport_info(self, response):
        self.features = dict(response.get("features") or {})
        baud = response.get("uart_baud", 38400)
        if type(baud) not in (int, float) or not math.isfinite(baud) or baud <= 0:
            baud = 38400
        self.link_report_ms = (18 if baud == 38400 else 4 if baud == 250000
                               else max(1, min(40, round(28 * 20000 / baud + 2))))

    def _disconnect(self, reason):
        self.session = None
        self.control_boot = None
        self.held.clear()
        self.buttons = 0
        self.features = {}
        self.link_report_ms = 18
        self.absolute_pointer.update(ready=False, reason=reason)

    def _status_locked(self):
        try:
            status, _, _ = self.device.request("GET", "/status")
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            self._disconnect("uart_usb_unconfirmed")
            raise
        if status.get("control_connected") is False or (
            self.control_boot is not None and (
                status.get("control_connected") is not True or status.get("boot_id") != self.control_boot
            )
        ):
            self._disconnect("reconnect_required")
        evidence = _absolute_evidence(status)
        # A positive status may confirm existing OPEN evidence, never grant it.
        if evidence["ready"] and not (self.session and self.control_boot and self.absolute_pointer["ready"]):
            reason = self.absolute_pointer["reason"]
            evidence.update(ready=False, reason=reason if reason != "ready" else "reconnect_required")
        self.absolute_pointer = evidence
        self._transport_info(status)
        return {"device": status, "control_connected": self.session is not None,
                "absolute_pointer": evidence.copy(),
                "capabilities": {"absolute_mouse": evidence["ready"], "relative_mouse": True,
                                 "text_layouts": ["us", "fr"], "image": "image/jpeg"},
                "request_history": len(self.history)}

    def status(self):
        with self.lock:
            return self._status_locked()

    def _require_absolute(self):
        # Caller holds lock and has validated the entire new action already.
        if self.absolute_pointer["ready"]:
            self._status_locked()
        if not self.absolute_pointer["ready"]:
            raise ValueError(f"Absolute pointer unavailable: {self.absolute_pointer['reason']}; explicitly connect")

    def frame_meta(self):
        with self.lock:
            if not self.features.get("frame_meta"):
                return None
            return self.device.request("GET", "/frames")[0]

    def _read_frame(self, min_input_age_ms=None, timings=None):
        path = f"/frame?after={self.last_frame}&boot={self.frame_boot}"
        if min_input_age_ms is not None and self.features.get("frame_meta"):
            path += f"&min_input_age_ms={min_input_age_ms}"
        # A peer can close the socket before or during download. Reconnect once
        # for the same read-only query, retaining its watermark and input barrier.
        for attempt in range(2):
            start = None
            try:
                if isinstance(self.device, Device):
                    self.device.prepare_video()
                start = time.monotonic()
                _, headers, data = self.device.request("GET", path)
            except (ConnectionError, http.client.IncompleteRead, ssl.SSLEOFError, ssl.SSLZeroReturnError):
                if attempt:
                    raise
                continue
            finally:
                if timings is not None and start is not None:
                    timings.extend(self.device.last_request_timings if isinstance(self.device, Device)
                                   else [round((time.monotonic() - start) * 1000, 2)])
            return headers, data, (time.monotonic() - start) * 1000

    def screenshot(self, *, raw=False, min_input_age_ms=None):
        """Validated JPEG; an explicit input barrier opts into the engine fast path.

        Legacy callers already perform their own discard. With an explicit
        barrier, old firmware needs two frames unless input is >=1500ms old.
        """
        if min_input_age_ms is not None and (type(min_input_age_ms) is not int or not 0 <= min_input_age_ms <= 2000):
            raise ValueError("min_input_age_ms must be an integer from 0 to 2000")
        with self.lock:
            timings = []
            if (min_input_age_ms is not None and not self.features.get("frame_meta")
                    and (not self.last_input or time.monotonic() - self.last_input < 1.5)):
                self._frame_locked(True, None, timings, attempt="barrier")
            result = self._frame_locked(raw, min_input_age_ms, timings)
            result.update(request_count=len(timings), round_trips_ms=timings)
            return result

    def discard_frame(self):
        """Advance the frame watermark without returning image data or an observation."""
        with self.lock:
            self._frame_locked(True, None, [], discard=True)

    def _frame_locked(self, raw, min_input_age_ms, timings, *, discard=False, attempt="fetch"):
        headers, data, round_trip_ms = self._read_frame(min_input_age_ms, timings)
        try:
            header_age = float(headers["x-frame-age-ms"])
            frame = int(headers["x-frame-id"])
        except (KeyError, TypeError, ValueError):
            raise FrameError("frame_invalid", "Malformed frame headers") from None
        age = header_age + round_trip_ms
        if not math.isfinite(age) or age < 0:
            raise FrameError("frame_invalid", "Invalid frame age")
        if not discard and age > 750:
            raise FrameError("frame_stale", "Video is stale; no screenshot returned", {
                "stage": "download", "attempt": attempt, "header_age_ms": header_age,
                "round_trip_ms": round(round_trip_ms, 2), "age_upper_bound_ms": round(age, 2),
                "limit_ms": 750, "bytes": len(data)})
        boot = headers.get("x-boot-id", "")
        if not isinstance(boot, str) or (boot and not _valid_id(boot)):
            raise FrameError("frame_invalid", "Invalid frame generation identifier")
        watermark = self.last_frame if boot == self.frame_boot else 0
        if frame <= watermark:
            raise FrameError("frame_reused", "No new frame available; do not treat cached video as fresh")
        if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9") or len(data) > MAX_FRAME:
            raise FrameError("frame_invalid", "Invalid JPEG envelope")
        metadata = {}
        if "x-frame-crc" in headers:
            crc_raw = headers["x-frame-crc"]
            if not isinstance(crc_raw, str):
                raise FrameError("frame_invalid", "Invalid frame CRC metadata")
            crc = crc_raw.lower()
            if len(crc) != 8 or any(c not in "0123456789abcdef" for c in crc):
                raise FrameError("frame_invalid", "Invalid frame CRC metadata")
            metadata["crc"] = crc
        if "x-frame-stable" in headers:
            try:
                stable = int(headers["x-frame-stable"])
            except (TypeError, ValueError):
                raise FrameError("frame_invalid", "Invalid stable frame count") from None
            if stable < 1:
                raise FrameError("frame_invalid", "Invalid stable frame count")
            metadata["stable"] = stable
        self.frame_boot, self.last_frame = boot, frame
        if discard:
            return None
        return {"type": "image", "mimeType": "image/jpeg",
                "data": data if raw else base64.b64encode(data).decode("ascii"),
                "boot_id": boot, "frame_id": frame, "age_upper_bound_ms": round(age, 2),
                "age_basis": "S3 completed-frame callback age plus frame GET round trip over established TLS",
                **metadata}

    def _keyboard(self, held):
        mods, keys = 0, []
        for m, kk in held.values():
            mods |= m
            keys.extend(k for k in kk if k not in keys)
        if len(keys) > 6:
            raise ValueError("At most six non-modifier keys may be held")
        return bytes([mods, 0] + keys + [0] * (6 - len(keys)))

    def _plan(self, name, a):
        allowed = {"move": {"dx", "dy"}, "move_absolute": {"x", "y"}, "scroll": {"amount"},
                   "click_absolute": {"x", "y", "button"},
                   "drag_absolute": {"x1", "y1", "x2", "y2", "button"},
                   "button": {"button", "down"}, "click": {"button"},
                   "drag": {"button", "dx", "dy"}, "key": {"key"},
                   "key_down": {"key"}, "key_up": {"key"},
                   "type_text": {"text", "layout"}, "release_all": set()}
        if name not in allowed or not isinstance(a, dict) or set(a) - allowed[name]:
            raise ValueError("Unknown action or arguments")
        held, buttons = self.held.copy(), self.buttons
        kb = self._keyboard(held)
        def report(k=kb, b=buttons, dx=0, dy=0, wheel=0, delay=0):
            return _Step("relative", k + struct.pack("Bbbb", b, dx, dy, wheel), delay)
        if name in ("move_absolute", "click_absolute"):
            position = struct.pack(">HH8x", coordinate(a, "x"), coordinate(a, "y"))
            if name == "move_absolute":
                return [_Step("absolute", position)], held, buttons
        if name == "drag_absolute":
            position = struct.pack(">HH8x", coordinate(a, "x1"), coordinate(a, "y1"))
            destination = struct.pack(">HH8x", coordinate(a, "x2"), coordinate(a, "y2"))
        if name == "release_all":
            return [_Step("relative", bytes(12))], {}, 0
        if name in ("key", "key_down", "key_up"):
            key = a.get("key")
            if not isinstance(key, str) or not 1 <= len(key) <= 128:
                raise ValueError("key must be a physical key name or combination")
            combo = parse_combo(key)
            if name == "key_up":
                held.pop(key, None)
                if "timeline" in held:
                    mods, keys = combo
                    old_mods, old_keys = held["timeline"]
                    remaining = (old_mods & ~mods, [k for k in old_keys if k not in keys])
                    if remaining[0] or remaining[1]:
                        held["timeline"] = remaining
                    else:
                        held.pop("timeline")
            else:
                held[key] = combo
            changed = self._keyboard(held)
            if name == "key":
                return [report(changed, delay=0.025), report()], self.held.copy(), buttons
            return [report(changed)], held, buttons
        if name == "type_text":
            text, layout = a.get("text"), a.get("layout")
            if not isinstance(text, str) or not 1 <= len(text) <= 256 or layout not in ("us", "fr"):
                raise ValueError("text must be 1..256 characters with explicit target layout us or fr")
            if held or buttons:
                raise ValueError("Release held keys/buttons before typing text")
            steps, skipped, _ = text_to_steps(text, layout, "fast")
            if skipped:
                raise ValueError("Text contains characters unsupported by the selected layout; nothing was sent")
            return [report(bytes([m, 0] + keys + [0]*(6-len(keys))), delay=ms/1000) for m, keys, ms in steps], held, buttons
        if name in ("move", "drag"):
            dx, dy = integer(a, "dx", -127, 127), integer(a, "dy", -127, 127)
            if name == "move":
                return [report(dx=dx, dy=dy)], held, buttons
        if name == "scroll":
            return [report(wheel=integer(a, "amount", -127, 127))], held, buttons
        button = a.get("button", "left")
        bit = {"left": 1, "right": 2, "middle": 4}.get(button) if isinstance(button, str) else None
        if bit is None:
            raise ValueError("button must be left, right or middle")
        if name == "button":
            if type(a.get("down")) is not bool:
                raise ValueError("down must be boolean")
            buttons = buttons | bit if a["down"] else buttons & ~bit
            return [report(b=buttons)], held, buttons
        if buttons & bit:
            raise ValueError("Requested button is already held")
        steps = [report(b=buttons | bit, delay=0.025)]
        if name in ("click_absolute", "drag_absolute"):
            steps.insert(0, _Step("absolute", position))
        if name == "drag_absolute":
            steps.append(_Step("absolute", destination))
        if name == "drag":
            steps.append(report(b=buttons | bit, dx=dx, dy=dy, delay=0.025))
        steps.append(report())
        return steps, held, buttons

    def _expire_holds(self, now):
        # Expire conservatively before the endpoint's 1500 ms watchdog.
        if now-self.last_input >= 1.3 and (self.held or self.buttons):
            self.held.clear()
            self.buttons = 0
            return True
        return False

    def action(self, name, args, request_id, *, deadline=None):
        with self.lock:
            if deadline is not None and (type(deadline) not in (int, float) or not math.isfinite(deadline)):
                raise ValueError("Invalid action deadline")
            if not isinstance(request_id, str) or not 1 <= len(request_id) <= 80:
                raise ValueError("Provide a unique request_id (1..80 characters); reuse only to retrieve its original result")
            digest = hashlib.sha256(json.dumps([name, args], sort_keys=True, allow_nan=False).encode()).digest()
            if request_id in self.history:
                previous, result = self.history[request_id]
                if previous != digest:
                    raise ValueError("request_id collision: payload differs")
                return result
            if name == "release_all":
                self._plan(name, args)
                result = {"request_id": request_id, "outcome": "unknown"}
                try:
                    ack, _, _ = self.device.request("POST", "/release", b"{}")
                    if ack.get("ok") is True:
                        result["outcome"] = "acknowledged"
                    else:
                        self._disconnect("uart_usb_unconfirmed")
                except (OSError, ValueError, KeyError, http.client.HTTPException):
                    self._disconnect("uart_usb_unconfirmed")
                self.held.clear()
                self.buttons = 0
                result["note"] = "Neutral release only. Unknown delivery relies on the endpoint watchdog; inspect status."
                if len(self.history) < 4096:
                    self.history[request_id] = digest, result
                return result
            if len(self.history) >= 4096:
                raise ValueError("Session history full; restart MCP and reconnect. Never replay old input IDs after restart")
            if name != "release_all" and self.cancelled.is_set():
                raise ValueError("MCP connection closed or action cancelled; restart the client session")
            self._expire_holds(time.monotonic())
            steps, held, buttons = self._plan(name, args)  # validate ALL before any input
            absolute_action = name in ("move_absolute", "click_absolute", "drag_absolute")
            if absolute_action:
                self._require_absolute()
            if self.session is None:
                raise ValueError("Control disconnected; inspect status then explicitly connect")
            start, done = time.monotonic(), 0
            end = min(start + 30, deadline) if deadline is not None else start + 30
            result = {"outcome": "unknown", "request_id": request_id, "reports_acknowledged": 0}
            self.history[request_id] = digest, result
            try:
                for index in range(len(steps)):
                    now = time.monotonic()
                    if self.cancelled.is_set() or now >= end:
                        raise ValueError("Action cancelled or exceeded 30-second deadline")
                    if (((name == "drag_absolute" and index >= 2)
                         or (name == "drag" and index >= 1))
                            and now - self.last_input >= 1.3):
                        raise ValueError("Drag hold continuity unconfirmed")
                    if (absolute_action or len(steps) > 1) and self._expire_holds(now):
                        if name in ("drag", "drag_absolute") and index > 0:
                            raise ValueError("Drag hold continuity unconfirmed")
                        steps, held, buttons = self._plan(name, args)
                    op, report, delay = steps[index]
                    self.seq += 1
                    command = {"session": self.session, "seq": self.seq, "report": report.hex()}
                    if op == "absolute":
                        command["op"] = op
                    payload = json.dumps(command, separators=(",", ":")).encode()
                    sent_at = time.monotonic()
                    ack, _, _ = self.device.request("POST", "/command", payload)
                    if (ack.get("ok") is not True or type(ack.get("seq")) is not int or ack["seq"] != self.seq
                            or (op == "absolute" and ack.get("op") != op)):
                        raise ValueError("Unconfirmed HID delivery")
                    done += 1
                    now = time.monotonic()
                    if (((name == "drag_absolute" and index in (1, 2))
                         or (name == "drag" and index in (0, 1)))
                            and now - sent_at >= 1.3):
                        raise ValueError("Drag hold continuity unconfirmed")
                    if (absolute_action or len(steps) > 1) and self._expire_holds(now):
                        if name in ("drag", "drag_absolute") and index > 0:
                            raise ValueError("Drag hold continuity unconfirmed")
                        # Slow status/ACK/delay may outlast held input. Rebuild
                        # only what remains: the step index never moves backward.
                        steps, held, buttons = self._plan(name, args)
                    self.last_input = now
                    if self.cancelled.is_set() or self.last_input >= end:
                        raise ValueError("Action cancelled or exceeded 30-second deadline")
                    if delay:
                        self.cancelled.wait(delay)
                        if self.cancelled.is_set():
                            raise ValueError("Action cancelled or exceeded 30-second deadline")
                self.held, self.buttons = held, buttons
                result.update(outcome="acknowledged", reports_acknowledged=done,
                              latency_ms=round((time.monotonic()-start)*1000, 2),
                              note="USB submission acknowledged; target application behavior is unverified")
            except (OSError, ValueError, KeyError, http.client.HTTPException):
                self._disconnect("uart_usb_unconfirmed")
                # Cleanup may run after the input deadline or cancellation. It
                # sends only neutral input, never an uncertain action again.
                released = False
                try:
                    ack, _, _ = self.device.request("POST", "/release", b"{}")
                    released = ack.get("ok") is True
                except (OSError, ValueError, KeyError, http.client.HTTPException):
                    pass  # endpoint watchdog remains the fallback
                result.update(reports_acknowledged=done, physical_release_confirmed=released,
                              note="Partial/unknown outcome. No retry. Neutral release attempted; if unconfirmed, rely on the hardware watchdog. Inspect status and reconnect explicitly")
            return result

    def run_steps(self, steps, request_id, *, deadline=None, keyboard=None, buttons=None):
        """Execute a precompiled timeline. Only Device may resend identical wire bytes.

        Optional keyboard/buttons are the compiler's final state; absent values
        are derived from the last relative report (absolute reports preserve it).
        """
        with self.lock:
            if deadline is not None and (type(deadline) not in (int, float) or not math.isfinite(deadline)):
                raise ValueError("Invalid action deadline")
            if not isinstance(request_id, str) or not 1 <= len(request_id) <= 80:
                raise ValueError("Provide a unique request_id (1..80 characters)")
            steps = tuple(steps)
            final_keyboard, final_buttons = self._keyboard(self.held), self.buttons
            held = holds_input(final_keyboard + bytes([final_buttons, 0, 0, 0]))
            wire = []
            for step in steps:
                op = {"relative": OP_REPORT, "absolute": OP_ABSOLUTE}.get(step.op)
                if (op is None or not isinstance(step.report, bytes) or type(step.delay_ms) is not int
                        or not 0 <= step.delay_ms <= 10000
                        or not (valid_report(step.report) if op == OP_REPORT else valid_absolute(step.report))):
                    raise ValueError("Invalid timeline step")
                if op == OP_REPORT:
                    final_keyboard, final_buttons = step.report[:8], step.report[8]
                    held = holds_input(step.report)
                wire.append(WireStep(op, step.report, step.delay_ms))
            digest = hashlib.sha256(json.dumps(["timeline", [(s.op, s.report.hex(), s.delay_ms) for s in wire]],
                                               separators=(",", ":")).encode()).digest()
            if request_id in self.history:
                previous, result = self.history[request_id]
                if previous != digest:
                    raise ValueError("request_id collision: payload differs")
                return result
            if ((keyboard is not None and keyboard != final_keyboard)
                    or (buttons is not None and buttons != final_buttons)):
                raise ValueError("Compiler final state differs from timeline")
            held = holds_input(self._keyboard(self.held) + bytes([self.buttons, 0, 0, 0]))
            for step in wire:
                if step.op == OP_REPORT:
                    held = holds_input(step.report)
                if held and step.delay_ms > MAX_HOLD_GAP_MS:
                    raise ValueError("hold_gap")
            if len(self.history) >= 4096:
                raise ValueError("Session history full; restart MCP and reconnect")
            if self.cancelled.is_set() or self.session is None:
                raise ValueError("Control disconnected or cancelled; explicitly connect")
            transport = "sequence" if self.features.get("sequence") else "per_report"
            # ACK N+1 proves both USB reports of N left the double-bank
            # endpoint. Drain a neutral timeline with one cheap sequence step.
            # Legacy /command would require a separate HTTPS round trip.
            barrier = bool(wire) and transport == "sequence" and not holds_input(
                final_keyboard + bytes([final_buttons, 0, 0, 0]))
            if barrier:
                wire.append(WireStep(OP_REPORT, bytes(12), 0))
            absolute = any(step.op == OP_ABSOLUTE for step in wire)
            capability_ms = None
            if absolute:
                if transport == "per_report":
                    sent = time.monotonic()
                    self._require_absolute()
                    capability_ms = round((time.monotonic() - sent) * 1000, 2)
                elif not self.absolute_pointer["ready"]:
                    # v3 /sequence checks readiness atomically on-device; skip an extra
                    # /status when already ready (preserving 1-request T2), but fail
                    # closed before dispatch when locally unready.
                    self._require_absolute()
            # Bound chunks by nominal duration as well as the normative count.
            chunks, chunk, duration = [], [], 0
            chunk_state = self._keyboard(self.held) + bytes([self.buttons, 0, 0, 0])
            for step in wire:
                cost = step.delay_ms + NOMINAL_REPORT_MS
                while chunk and (len(chunk) >= MAX_STEPS or duration + cost > 8000):
                    # One long neutral delay may itself exceed the nominal chunk
                    # target. Keep its single carried hold-delay with it rather
                    # than repeatedly moving that delay into another tiny chunk.
                    if len(chunk) == 1 and cost > 8000 and chunk[0].op == OP_REPORT and holds_input(chunk[0].report):
                        break
                    cut = len(chunk)
                    for index in range(len(chunk) - 1, (3 * len(chunk) + 3) // 4 - 1, -1):
                        if chunk[index].op == OP_REPORT and not holds_input(chunk[index].report):
                            cut = index + 1
                            break
                    prefix, chunk = chunk[:cut], chunk[cut:]
                    for previous in prefix:
                        if previous.op == OP_REPORT:
                            chunk_state = previous.report
                    if holds_input(chunk_state) and prefix[-1].delay_ms:
                        last = prefix[-1]
                        prefix[-1] = WireStep(last.op, last.report, 0)
                        # Refresh held state before waiting in the next chunk.
                        # Never repeat relative movement or wheel events.
                        chunk.insert(0, WireStep(OP_REPORT, chunk_state[:9] + bytes(3), last.delay_ms))
                    chunks.append(prefix)
                    duration = nominal_ms(chunk)
                chunk.append(step)
                duration += cost
            if chunk:
                chunks.append(chunk)
            start = time.monotonic()
            end = deadline if deadline is not None else start + max(30, nominal_ms(wire) / 1000 + 5)
            result = {"outcome": "unknown", "request_id": request_id, "reports_acknowledged": 0,
                      "reports_total": sum(map(len, chunks)) if transport == "sequence" else len(wire),
                      "transport": transport, "delivery_barrier": False,
                      "delivery_barrier_reports": int(barrier),
                      "request_count": int(capability_ms is not None),
                      "round_trips_ms": [capability_ms] if capability_ms is not None else []}
            self.history[request_id] = digest, result
            done, current, active_seq, active_base, active_count = 0, None, None, 0, 0
            active_crc = None

            def request(method, path, payload=b""):
                sent = time.monotonic()
                try:
                    return self.device.request(method, path, payload)[0]
                finally:
                    timings = (self.device.last_request_timings if isinstance(self.device, Device)
                               else [round((time.monotonic() - sent) * 1000, 2)])
                    result["request_count"] += len(timings)
                    result["round_trips_ms"].extend(timings)

            def check_stop():
                if self.cancelled.is_set() or time.monotonic() >= end:
                    raise ValueError("Timeline cancelled or deadline exceeded")

            def delay(seconds):
                if seconds > 0:
                    self.cancelled.wait(min(seconds, max(0, end - time.monotonic())))
                check_stop()

            def completed(ack, count):
                if (not isinstance(ack, dict) or ack.get("crc") != active_crc
                        or type(ack.get("seq")) is not int or ack["seq"] != active_seq
                        or type(ack.get("count")) is not int or ack["count"] != count
                        or type(ack.get("completed")) is not int or not 0 <= ack["completed"] <= count
                        or ack.get("state") not in ("running", "done", "failed", "cancelled")
                        or (ack["state"] == "done" and ack["completed"] != count)):
                    raise ValueError("Unconfirmed sequence delivery")
                return ack["completed"]

            try:
                initially_held = holds_input(self._keyboard(self.held) + bytes([self.buttons, 0, 0, 0]))
                if transport == "per_report":
                    for step in wire:
                        check_stop()
                        if initially_held and time.monotonic() - self.last_input >= 1.3:
                            raise ValueError("Held input continuity unconfirmed")
                        self.seq += 1
                        command = {"session": self.session, "seq": self.seq, "report": step.report.hex()}
                        if step.op == OP_ABSOLUTE:
                            command["op"] = "absolute"
                        sent = time.monotonic()
                        ack = request("POST", "/command", json.dumps(command, separators=(",", ":")).encode())
                        if (ack.get("ok") is not True or type(ack.get("seq")) is not int or ack["seq"] != self.seq
                                or (step.op == OP_ABSOLUTE and ack.get("op") != "absolute")):
                            raise ValueError("Unconfirmed HID delivery")
                        done += 1
                        result["reports_acknowledged"] = done
                        if step.op == OP_REPORT:
                            initially_held = holds_input(step.report)
                        if initially_held and time.monotonic() - sent >= 1.3:
                            raise ValueError("Held input continuity unconfirmed")
                        self.last_input = time.monotonic()
                        delay(step.delay_ms / 1000)
                    chunks = []
                for chunk in chunks:
                    check_stop()
                    if initially_held and time.monotonic() - self.last_input >= 1.3:
                        raise ValueError("Held input continuity unconfirmed")
                    next_seq = self.seq + 1
                    payload = encode_sequence(self.session, next_seq, chunk, initially_held=initially_held)
                    self.seq = next_seq
                    active_seq, current = next_seq, None
                    active_base, active_count = done, len(chunk)
                    active_crc = payload[-4:].hex()
                    current = request("POST", "/sequence?wait_ms=250", payload)
                    count = completed(current, len(chunk))
                    result["reports_acknowledged"] = done + count
                    while current["state"] == "running":
                        check_stop()
                        elapsed = current.get("elapsed_ms", 0)
                        if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0:
                            raise ValueError("Invalid sequence progress timing")
                        # Device progress separates acknowledged report time from
                        # scripted delays. Nominal wire-validation time is not a
                        # transport-speed estimate, especially on fast UART.
                        spent_delays = sum(s.delay_ms for s in chunk[:count])
                        report_ms = max(0, elapsed - spent_delays) / count if count else 0
                        remaining = report_ms * (len(chunk) - count) + sum(s.delay_ms for s in chunk[count:])
                        wait = max(0, remaining / 1000 - .25)
                        if not count and not wait:
                            wait = .01  # No usable progress yet; avoid a tight loop.
                        # A long-poll can consume 250ms; leave at most 750ms
                        # locally so requests renew the device's 2500ms lease.
                        delay(min(wait, .75))
                        current = request("GET", f"/sequence?seq={active_seq}&wait_ms=250")
                        count = completed(current, len(chunk))
                        result["reports_acknowledged"] = done + count
                    if current["state"] != "done":
                        raise ValueError("Sequence stopped before completion")
                    done += len(chunk)
                    active_seq = None
                    input_age_ms = current.get("input_age_ms", 0)
                    if type(input_age_ms) not in (int, float) or not math.isfinite(input_age_ms) or input_age_ms < 0:
                        raise ValueError("Invalid sequence input age")
                    self.last_input = time.monotonic() - input_age_ms / 1000
                    for step in chunk:
                        if step.op == OP_REPORT:
                            initially_held = holds_input(step.report)
                self.held = {"timeline": (final_keyboard[0], list(filter(None, final_keyboard[2:])))} if any(final_keyboard) else {}
                self.buttons = final_buttons
                self._expire_holds(time.monotonic())
                result["outcome"] = "acknowledged"
                result["delivery_barrier"] = barrier
            except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                released = False
                try:
                    released = request("POST", "/release", b"{}").get("ok") is True
                except (OSError, ValueError, KeyError, http.client.HTTPException):
                    pass
                if active_seq is not None:
                    try:
                        final = request("GET", f"/sequence?seq={active_seq}&wait_ms=0")
                        result["reports_acknowledged"] = active_base + completed(final, active_count)
                    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                        pass
                self._disconnect("uart_usb_unconfirmed")
                result["physical_release_confirmed"] = released
            result["latency_ms"] = round((time.monotonic() - start) * 1000, 2)
            return result

    def close(self):
        # A neutral report is safe to send even after an uncertain command or
        # exhausted request history. It never replays keys, clicks or movement.
        with self.lock:
            if isinstance(self.device, Device):
                self.device.close_video()
            if self.session or self.history:
                try:
                    self.device.request("POST", "/release", b"{}")
                except (OSError, ValueError, KeyError, http.client.HTTPException):
                    pass  # endpoint watchdog remains the fallback
            if isinstance(self.device, Device):
                self.device.close_control()
            self._disconnect("reconnect_required")
