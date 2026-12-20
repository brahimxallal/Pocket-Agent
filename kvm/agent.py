"""Agent service: the brain behind /api/agent/v1 (see docs/plan/tech_doc.md).

- The agent token: a long random secret in the file "agent-token" next to config.json. It opens
  the agent endpoints only (never settings, the command map or quit).
- Actions (click, type, key combos, drag, scroll...) are compiled into ordinary link items with a
  Ticket, so every request returns only after the ESP32 acknowledged it, with a per-action result.
- FrameBroker: screenshots come from the LocalKVM page that owns the capture card. The server asks
  that page over its WebSocket and the page answers with one binary message.
- Human override: pause/resume, release, emergency stop, and auto-pause when the operator uses the
  keyboard or mouse while an agent is active.
"""

from __future__ import annotations

import hmac
import hashlib
import itertools
import json
import logging
import math
import os
import re
import secrets
import struct
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import APP_NAME, __version__
from .config import LAYOUTS, SPEEDS, Config
from .keys import KeyNameError, combo_name, parse_combo, parse_keys, text_to_steps
from .link import AgentRefused, Item, Link, Ticket
from .observations import Observations
from .ws import WSClosed

log = logging.getLogger("localkvm")

TOKEN_FILE = "agent-token"
MAX_ACTIONS = 200
DEFAULT_TIMEOUT_MS = 30_000
MAX_TIMEOUT_MS = 120_000
TICKET_TTL_S = 600.0
MAX_TICKETS = 4096
FRAME_TIMEOUT_S = 3.0
FRAME_REUSE_S = 0.15
FRAME_HEADER = struct.Struct(">IHHHHB3x")  # id, img_w, img_h, full_w, full_h, format
FRAME_FORMATS = {1: ("jpeg", "image/jpeg", b"\xff\xd8\xff"), 2: ("png", "image/png", b"\x89PNG")}
SPACES = ("px", "norm", "norm1000", "percent", "screenshot")
BUTTONS = {"left": 1, "right": 2, "middle": 4, "back": 8, "forward": 16}
ACTION_TYPES = ("move", "click", "double_click", "mouse_down", "mouse_up", "drag", "scroll", "type",
                "key", "key_down", "key_up", "release_all", "wait")
HTTP_STATUS = {"bad_request": 400, "unauthorized": 401, "bad_origin": 403, "disabled": 403,
               "not_found": 404, "paused": 409, "killed": 409, "hid_off": 409, "offline": 503,
               "no_screen": 503, "timeout": 504, "failed": 502, "cancelled": 409,
               "stale_control": 409, "stale_observation": 409,
               "conflict": 409, "busy": 503}
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{32,128}$")


class AgentError(Exception):
    """A request that cannot be served; becomes {"ok": false, "code", "error"} with an HTTP status."""

    def __init__(self, code: str, message: str, http: Optional[int] = None,
                 extra: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http = http or HTTP_STATUS.get(code, 400)
        self.extra = extra or {}

    def body(self) -> Dict[str, Any]:
        out = {"ok": False, "code": self.code, "error": self.message}
        out.update(self.extra)
        return out


# ---- token ------------------------------------------------------------------------------------
def token_path(config_path: Path) -> Path:
    return Path(config_path).with_name(TOKEN_FILE)


def _restrict_token_file_windows(path: Path) -> None:
    """Apply an owner-only DACL (no inheritance) to a newly created token file on Windows."""
    import ctypes
    from ctypes import wintypes as w

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    advapi.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    advapi.OpenProcessToken.restype = w.BOOL
    advapi.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD, ctypes.POINTER(w.DWORD)]
    advapi.GetTokenInformation.restype = w.BOOL
    advapi.ConvertSidToStringSidW.argtypes = [w.LPVOID, ctypes.POINTER(w.LPWSTR)]
    advapi.ConvertSidToStringSidW.restype = w.BOOL
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
        w.LPCWSTR, w.DWORD, ctypes.POINTER(w.LPVOID), ctypes.POINTER(w.DWORD)
    ]
    advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = w.BOOL
    advapi.SetFileSecurityW.argtypes = [w.LPCWSTR, w.DWORD, w.LPVOID]
    advapi.SetFileSecurityW.restype = w.BOOL
    kernel.GetCurrentProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.LocalFree.argtypes = [w.LPVOID]
    kernel.LocalFree.restype = w.LPVOID

    proc_token, sid_text, descriptor = w.HANDLE(), w.LPWSTR(), w.LPVOID()
    try:
        if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(proc_token)):
            raise OSError(ctypes.get_last_error(), "OpenProcessToken failed")
        needed = w.DWORD()
        advapi.GetTokenInformation(proc_token, 1, None, 0, ctypes.byref(needed))
        user = ctypes.create_string_buffer(needed.value)
        if not advapi.GetTokenInformation(proc_token, 1, user, len(user), ctypes.byref(needed)):
            raise OSError(ctypes.get_last_error(), "GetTokenInformation failed")
        sid = ctypes.cast(user, ctypes.POINTER(w.LPVOID))[0]
        if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(sid_text)):
            raise OSError(ctypes.get_last_error(), "ConvertSidToStringSidW failed")
        sddl = f"D:P(A;;FA;;;{sid_text.value})"
        if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None):
            raise OSError(ctypes.get_last_error(), "ConvertStringSecurityDescriptorToSecurityDescriptorW failed")
        if not advapi.SetFileSecurityW(str(path), 4, descriptor):
            raise OSError(ctypes.get_last_error(), "SetFileSecurityW failed")
    finally:
        for ptr in (sid_text, descriptor):
            if ptr:
                kernel.LocalFree(ctypes.cast(ptr, w.LPVOID))
        if proc_token:
            kernel.CloseHandle(proc_token)


def load_or_create_token(path: Path) -> str:
    """The agent token from its file, created (random, 43 characters) when missing or invalid."""
    path = Path(path)
    try:
        token = path.read_text(encoding="utf-8").strip()
        if _TOKEN_RE.match(token):
            return token
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(8)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(tmp, flags, 0o600)
    try:
        try:
            if os.name == "nt":
                _restrict_token_file_windows(tmp)
            elif hasattr(os, "fchmod"):
                os.fchmod(fd, 0o600)
            payload = (token + "\n").encode("utf-8")
            view = memoryview(payload)
            written = 0
            while written < len(payload):
                written += os.write(fd, view[written:])
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    log.info("Created a new agent token in %s", path)
    return token


# ---- frames -----------------------------------------------------------------------------------
@dataclass
class Frame:
    data: bytes
    mime: str
    image_w: int
    image_h: int
    screen_w: int
    screen_h: int
    at: float = field(default_factory=time.monotonic)
    generation: str = ""
    roi: Optional[Tuple[int, int, int, int]] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class _Conn:
    id: int
    ws: Any
    role: str = "viewer"
    caps: Tuple[str, ...] = ()
    video: Dict[str, Any] = field(default_factory=dict)
    video_at: float = 0.0


class _Pending:
    def __init__(self, req_id: int, conn_id: int, key: Tuple[Any, ...]) -> None:
        self.id = req_id
        self.conn_id = conn_id
        self.key = key
        self.event = threading.Event()
        self.frame: Optional[Frame] = None
        self.error = ""
        self.metadata: Dict[str, Any] = {}
        self.generation = ""
        self.waiters = 0


class FrameBroker:
    """Asks a connected LocalKVM page for the current picture of the target PC."""

    def __init__(self, source_changed: Optional[Callable[[], Any]] = None) -> None:
        self._lock = threading.Lock()
        self._conns: Dict[int, _Conn] = {}
        self._ids = itertools.count(1)
        self._req_ids = itertools.count(1)
        self._pending: Dict[int, _Pending] = {}
        self._inflight: Dict[Tuple[Any, ...], _Pending] = {}
        self._cache: Dict[Tuple[Any, ...], Frame] = {}
        self._cache_ids: Dict[Tuple[Any, ...], int] = {}
        self.last_frame_at = 0.0
        self._generation = secrets.token_urlsafe(12)
        self._source_identity: Any = None
        self._source_changed = source_changed

    def _sync_source_locked(self) -> None:
        source = self._source_locked()
        identity = None if source is None else (source.id, source.video.get("w"),
                                                source.video.get("h"), source.video.get("source_track_id"))
        if identity != self._source_identity:
            self._source_identity = identity
            self._generation = secrets.token_urlsafe(12)
            self._cache.clear()
            self._cache_ids.clear()
            if self._source_changed is not None:
                self._source_changed()

    def generation(self) -> str:
        with self._lock:
            self._sync_source_locked()
            return self._generation

    # connections
    def register(self, ws: Any) -> int:
        with self._lock:
            conn_id = next(self._ids)
            self._conns[conn_id] = _Conn(conn_id, ws)
            return conn_id

    def hello(self, conn_id: int, role: Any, caps: Any) -> None:
        with self._lock:
            conn = self._conns.get(conn_id)
            if conn is None:
                return
            conn.role = role if role in ("viewer", "console") else "viewer"
            if isinstance(caps, list):
                conn.caps = tuple(c for c in caps if isinstance(c, str) and len(c) <= 32)[:8]

    def video(self, conn_id: int, msg: Dict[str, Any]) -> None:
        def _dim(value: Any) -> int:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                return 0
            return max(0, min(int(value), 16384))
        info = {"ok": bool(msg.get("ok")), "w": _dim(msg.get("w")), "h": _dim(msg.get("h")),
                "label": str(msg.get("label") or "")[:200], "visible": bool(msg.get("visible", True)),
                "source_track_id": str(msg.get("source_track_id") or "")[:128]}
        with self._lock:
            conn = self._conns.get(conn_id)
            if conn is not None:
                conn.video = info
                conn.video_at = time.monotonic()
                self._sync_source_locked()

    def remove(self, conn_id: int) -> None:
        with self._lock:
            self._conns.pop(conn_id, None)
            self._sync_source_locked()
            orphans = [p for p in self._pending.values() if p.conn_id == conn_id]
        for pending in orphans:
            self._settle(pending, error="the picture window closed")

    def _source_locked(self) -> Optional[_Conn]:
        ready = [c for c in self._conns.values()
                 if "frames" in c.caps and c.video.get("ok") and c.video.get("w") and c.video.get("h")]
        if not ready:
            return None
        ready.sort(key=lambda c: (bool(c.video.get("visible")), c.video_at), reverse=True)
        return ready[0]

    def screen(self) -> Dict[str, Any]:
        with self._lock:
            conn = self._source_locked()
            last = self.last_frame_at
        if conn is None:
            return {"available": False, "width": None, "height": None, "label": "", "age_s": None}
        return {"available": True, "width": conn.video["w"], "height": conn.video["h"],
                "label": conn.video.get("label", ""),
                "age_s": round(time.monotonic() - last, 2) if last else None}

    def size(self) -> Optional[Tuple[int, int]]:
        info = self.screen()
        if info["available"]:
            return int(info["width"]), int(info["height"])
        return None

    # requests
    def grab(self, fmt: str = "jpeg", quality: float = 0.85, max_width: int = 0, grid: bool = False,
             timeout: float = FRAME_TIMEOUT_S, fresh: bool = False,
             roi: Optional[Dict[str, int]] = None, control_epoch: str = "") -> Frame:
        crop = tuple(roi[k] for k in ("x", "y", "width", "height")) if roi else None
        key = (fmt, round(quality, 2), int(max_width), bool(grid), crop, control_epoch)
        send = False
        ws: Any = None
        with self._lock:
            self._sync_source_locked()
            cached = self._cache.get(key)
            if not fresh and cached is not None and time.monotonic() - cached.at <= FRAME_REUSE_S:
                return cached
            pending = None if fresh else self._inflight.get(key)
            if pending is None:
                conn = self._source_locked()
                if conn is None:
                    raise AgentError("no_screen", "No picture: no LocalKVM Agent window is showing the "
                                                  "capture card. Open the LocalKVM Agent window, or start "
                                                  "the capture on the /agent console page.")
                if roi and "frame_meta_v1" not in conn.caps:
                    raise AgentError("bad_request", "The capture page must be reloaded before region capture is available.")
                pending = _Pending(next(self._req_ids), conn.id, key)
                pending.generation = self._generation
                self._pending[pending.id] = pending
                self._inflight[key] = pending
                ws, send = conn.ws, True
            pending.waiters += 1
        timed_out = False
        try:
            if send:
                request = {"t": "frame_req", "id": pending.id, "format": fmt, "quality": key[1],
                           "max_width": key[2], "grid": key[3]}
                if roi:
                    request["roi"] = roi
                try:
                    ws.send_text(json.dumps(request, separators=(",", ":")))
                except (WSClosed, OSError):
                    self._settle(pending, error="the picture window closed")
                except Exception:
                    self._settle(pending, error="failed to request a picture")
                    raise
            timed_out = not pending.event.wait(timeout)
        finally:
            with self._lock:
                pending.waiters -= 1
                if timed_out and not pending.event.is_set() and pending.waiters <= 0:
                    self._settle_locked(pending, error="the picture window did not answer in time")
        if pending.event.is_set():
            if pending.frame is None:
                raise AgentError("no_screen", f"No picture: {pending.error or 'unknown error'}.")
            return pending.frame
        raise AgentError("no_screen", "No picture: the picture window did not answer in time.")

    def deliver_metadata(self, conn_id: int, msg: Dict[str, Any]) -> None:
        req_id = msg.get("id")
        with self._lock:
            pending = self._pending.get(req_id) if type(req_id) is int else None
            if pending is None or pending.conn_id != conn_id:
                return
            meta = {}
            for name in ("source_age_ms", "capture_ms", "encode_ms", "source_seq"):
                value = msg.get(name)
                meta[name] = value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else None
            meta["freshness"] = msg.get("freshness") if msg.get("freshness") in ("fresh", "stale", "unknown") else "unknown"
            meta["source_mode"] = msg.get("source_mode") if msg.get("source_mode") in ("image_capture", "video", "track_processor") else "unknown"
            basis = msg.get("source_age_basis")
            meta["source_age_basis"] = basis if basis in ("capture_time", "track_timeline", "video_presentation") else "unknown"
            meta["source_track_id"] = str(msg.get("source_track_id") or "")[:128]
            meta["roi"] = msg.get("roi")
            pending.metadata = meta

    def deliver_binary(self, conn_id: int, data: bytes) -> None:
        if len(data) <= FRAME_HEADER.size:
            return
        req_id, img_w, img_h, full_w, full_h, fmt = FRAME_HEADER.unpack_from(data)
        with self._lock:
            pending = self._pending.get(req_id)
        if pending is None or pending.conn_id != conn_id:
            return  # late, unknown or from another window
        body = data[FRAME_HEADER.size:]
        spec = FRAME_FORMATS.get(fmt)
        if spec is None or not body.startswith(spec[2]) or not (img_w and img_h and full_w and full_h):
            self._settle(pending, error="the picture window sent an unreadable image")
            return
        crop = pending.key[4]
        reported = pending.metadata.get("roi")
        expected = crop or (0, 0, full_w, full_h)
        if crop and (not isinstance(reported, dict) or tuple(reported.get(k) for k in ("x", "y", "width", "height")) != crop):
            self._settle(pending, error="capture returned different region geometry")
            return
        meta = dict(pending.metadata)
        meta.pop("roi", None)
        frame = Frame(bytes(body), spec[1], img_w, img_h, full_w, full_h,
                      generation=pending.generation, roi=expected, metadata=meta)
        with self._lock:
            self._sync_source_locked()
            source = self._conns.get(conn_id)
            changed = pending.generation != self._generation
            if source and pending.metadata.get("source_track_id"):
                changed = changed or source.video.get("source_track_id", "") != pending.metadata["source_track_id"]
            if changed:
                self._settle_locked(pending, error="capture source changed during screenshot; request a new image")
                return
            self._settle_locked(pending, frame=frame)

    def deliver_error(self, conn_id: int, msg: Dict[str, Any]) -> None:
        req_id = msg.get("id")
        with self._lock:
            pending = self._pending.get(req_id) if isinstance(req_id, int) else None
        if pending is not None and pending.conn_id == conn_id:
            self._settle(pending, error=str(msg.get("error") or "capture failed")[:200])

    def _settle(self, pending: _Pending, frame: Optional[Frame] = None, error: str = "") -> None:
        with self._lock:
            self._settle_locked(pending, frame=frame, error=error)

    def _settle_locked(self, pending: _Pending, frame: Optional[Frame] = None, error: str = "") -> None:
        if pending.event.is_set():
            return
        self._pending.pop(pending.id, None)
        if self._inflight.get(pending.key) is pending:
            del self._inflight[pending.key]
        if frame is not None and pending.generation == self._generation:
            existing = self._cache.get(pending.key)
            existing_id = self._cache_ids.get(pending.key, 0)
            is_older = False
            if existing is not None:
                if pending.id < existing_id or frame.at < existing.at:
                    is_older = True
                else:
                    old_seq = existing.metadata.get("source_seq")
                    new_seq = frame.metadata.get("source_seq")
                    if old_seq is not None and new_seq is not None and new_seq < old_seq:
                        is_older = True
            if not is_older:
                self._cache.pop(pending.key, None)
                self._cache[pending.key] = frame
                self._cache_ids[pending.key] = pending.id
                while len(self._cache) > 16:
                    evicted = next(iter(self._cache))
                    self._cache.pop(evicted, None)
                    self._cache_ids.pop(evicted, None)
            if frame.at > self.last_frame_at:
                self.last_frame_at = frame.at
        pending.frame, pending.error = frame, error
        pending.event.set()


# ---- action helpers ---------------------------------------------------------------------------
def _number(raw: Dict[str, Any], key: str, lo: float, hi: float, default: Optional[float] = None) -> float:
    value = raw.get(key, default)
    if value is None:
        raise AgentError("bad_request", f"{key} is required")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise AgentError("bad_request", f"{key} must be a number")
    if not lo <= value <= hi:
        raise AgentError("bad_request", f"{key} must be between {lo:g} and {hi:g}")
    return float(value)


def _choice(raw: Dict[str, Any], key: str, choices: Tuple[str, ...], default: str) -> str:
    value = raw.get(key, default)
    if value not in choices:
        raise AgentError("bad_request", f"{key} must be one of: {', '.join(choices)}")
    return value


def _mouse(x: float, y: float, buttons: int, hold_ms: int = 0, *, coalesce_click: bool = True) -> Item:
    return Item("mouse_abs", {"x": x, "y": y, "buttons": buttons,
                              "coalesce_click": coalesce_click}, hold_ms=hold_ms)


def _kb(mods: int, keys: List[int], hold_ms: int = 0) -> Item:
    return Item("key_report", {"mods": mods & 0xFF, "keys": list(keys)[:6]}, hold_ms=hold_ms)


def _merge_keys(held: List[int], extra: List[int]) -> List[int]:
    out = list(held)
    for usage in extra:
        if usage not in out:
            out.append(usage)
    if len(out) > 6:
        raise AgentError("bad_request", "at most 6 keys (besides modifiers) can be down at once")
    return out


@dataclass
class _Held:
    """What the agent holds on purpose (key_down / mouse_down) and where its pointer is."""
    pointer: Tuple[float, float] = (0.5, 0.5)
    mods: int = 0
    keys: List[int] = field(default_factory=list)
    buttons: int = 0

    def copy(self) -> "_Held":
        return _Held(self.pointer, self.mods, list(self.keys), self.buttons)


class AgentService:
    def __init__(self, config: Config, link: Link, publish: Callable[[Dict[str, Any]], None]) -> None:
        self.config = config
        self.link = link
        self.publish = publish
        self.token = load_or_create_token(token_path(config.path))
        self.frames = FrameBroker(link.release_agent)
        self._tickets: "OrderedDict[int, Ticket]" = OrderedDict()
        self._tickets_lock = threading.Lock()
        self._compile_lock = threading.RLock()
        self._forget_lock = threading.Lock()
        self._human_lock = threading.Lock()
        self._held = _Held()
        self._held_epoch = link.control_epoch
        self._forget_held_epoch: Optional[str] = None  # callbacks only invalidate their own epoch
        self._human_buttons = 0
        self.observations = Observations(ttl=self.settings().get("observation_ttl_s", 30))
        self._observation = None  # used only while holding _compile_lock
        self._requests: Dict[str, Tuple[str, str, Ticket]] = {}
        self.last_call_at = 0.0
        link.agent_enabled = self.enabled()

    # ---- basics ------------------------------------------------------------------------
    def settings(self) -> Dict[str, Any]:
        return self.config.agent()

    def enabled(self) -> bool:
        return bool(self.settings().get("enabled", True))

    def token_ok(self, token: Optional[str]) -> bool:
        return bool(token) and hmac.compare_digest(token.encode(), self.token.encode())

    def touch(self) -> None:
        self.last_call_at = time.monotonic()

    def status(self) -> Dict[str, Any]:
        link = self.link.status()
        rtt = link.get("rtt") or {}
        settings = self.settings()
        return {
            "ok": True, "app": APP_NAME, "version": __version__,
            "agent": link.get("agent", {}),
            "link": {"state": link["state"], "text": link["text"], "hid": link["hid"],
                     "killed": link["killed"], "rtt_ms": rtt.get("avg")},
            "screen": self.frames.screen(),
            "coordinates": {"default_space": "px", "spaces": list(SPACES)},
            "typing": {"layouts": list(LAYOUTS), "default_layout": settings["typing_layout"],
                       "speeds": list(SPEEDS), "default_speed": settings["typing_speed"]},
            "limits": {"max_actions": MAX_ACTIONS, "max_text_chars": settings["max_text_chars"],
                       "max_timeout_ms": MAX_TIMEOUT_MS,
                       "observation_ttl_s": self.observations.ttl},
            "capabilities": {"observations": True, "regions": True, "request_lookup": True,
                             "input_ack_is_application_success": False},
        }

    def observe(self, fmt: str = "jpeg", quality: float = .85, max_width: int = 0,
                grid: bool = False, fresh: bool = False, roi: Optional[Dict[str, int]] = None):
        epoch = self.link.control_epoch
        if roi is not None:
            size = self.frames.size()
            fields = ("x", "y", "width", "height")
            if not size or not isinstance(roi, dict) or set(roi) != set(fields) or any(type(roi[k]) is not int for k in fields):
                raise AgentError("bad_request", "roi requires integer x,y,width,height and an available screen")
            x, y, w, h = (roi[k] for k in fields)
            if x < 0 or y < 0 or w < 1 or h < 1 or x+w > size[0] or y+h > size[1]:
                raise AgentError("bad_request", "roi is outside the capture frame")
        frame = self.frames.grab(fmt, quality, max_width, grid, fresh=fresh, roi=roi, control_epoch=epoch)
        if epoch != self.link.control_epoch or frame.generation != self.frames.generation():
            raise AgentError("stale_observation", "Control or capture changed while observing; request another screenshot.")
        observation = self.observations.add(frame, frame.generation, epoch)
        meta = {"observation_id": observation.id, "source_generation": frame.generation,
                "control_epoch": epoch, "image_width": frame.image_w, "image_height": frame.image_h,
                "screen_width": frame.screen_w, "screen_height": frame.screen_h,
                "roi": dict(zip(("x", "y", "width", "height"), observation.roi)),
                "received_age_ms": max(0, (time.monotonic()-frame.at)*1000),
                "freshness": frame.metadata.get("freshness", "unknown"),
                "source_age_ms": frame.metadata.get("source_age_ms"),
                "source_seq": frame.metadata.get("source_seq"),
                "source_mode": frame.metadata.get("source_mode", "unknown"),
                "source_age_basis": frame.metadata.get("source_age_basis", "unknown"),
                "capture_ms": frame.metadata.get("capture_ms"), "encode_ms": frame.metadata.get("encode_ms")}
        if meta["source_age_ms"] is not None:
            meta["source_age_ms"] += meta["received_age_ms"]
            if meta["source_age_ms"] >= 3000:
                meta["freshness"] = "stale"
        return frame, meta

    # ---- running actions ---------------------------------------------------------------
    def run(self, actions: Any, space: Any = "px", timeout_ms: Any = None,
            control_epoch: Any = None, observation_id: Any = None,
            request_id: Any = None) -> Tuple[int, Dict[str, Any]]:
        if not self.enabled():
            raise AgentError("disabled", "The agent API is turned off in the settings.")
        if not isinstance(actions, list) or not 1 <= len(actions) <= MAX_ACTIONS:
            raise AgentError("bad_request", f"actions must be a list of 1..{MAX_ACTIONS} objects")
        if space is None:
            space = "px"
        if space not in SPACES:
            raise AgentError("bad_request", f"space must be one of: {', '.join(SPACES)}")
        timeout = DEFAULT_TIMEOUT_MS if timeout_ms is None else _number(
            {"timeout_ms": timeout_ms}, "timeout_ms", 0, MAX_TIMEOUT_MS)
        if request_id is not None and (not isinstance(request_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", request_id)):
            raise AgentError("bad_request", "request_id must be 1..128 ASCII letters, digits, underscore, dot, colon or hyphen")
        try:
            payload = json.dumps([actions, space, observation_id], sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        except (ValueError, TypeError):
            raise AgentError("bad_request", "actions must contain finite JSON values") from None
        digest = hmac.new(self.token.encode(), payload, hashlib.sha256).hexdigest()
        self.touch()
        with self._compile_lock:
            epoch = control_epoch if control_epoch is not None else self.link.control_epoch
            if request_id is not None and request_id in self._requests:
                old_digest, old_epoch, ticket = self._requests[request_id]
                if old_digest != digest or old_epoch != epoch:
                    raise AgentError("conflict", "request_id was already used for a different payload or control epoch")
                return self._result(ticket)
            if epoch != self.link.control_epoch:
                raise AgentError("stale_control", "Control changed; observe again before planning new input.")
            self._observation = None
            if observation_id is not None or space == "screenshot":
                try:
                    self._observation = self.observations.get(observation_id, self.frames.generation(), epoch)
                except ValueError as exc:
                    raise AgentError("stale_observation", str(exc)) from None
            self._prune_tickets()
            with self._tickets_lock:
                if len(self._tickets) >= MAX_TICKETS:
                    raise AgentError("busy", "Action history capacity reached; poll existing requests before retrying.")
            before = self._held.copy()
            with self._forget_lock:
                need_reset = self._forget_held_epoch == epoch or self._held_epoch != self.link.control_epoch
            if need_reset:
                self._held = _Held(pointer=self._held.pointer)
            try:
                ticket, items = self._compile(actions, space)
                if self._observation is not None:
                    try:
                        self.observations.get(observation_id, self.frames.generation(), epoch)
                    except ValueError as exc:
                        raise AgentError("stale_observation", str(exc)) from None
                    for item in items:
                        item.observation_deadline = self._observation.at + self.observations.ttl
                ticket.request_id = request_id
                ticket.compile_epoch = epoch
                ticket.callbacks.append(self._on_ticket_end)
                self.link.submit_agent(items, ticket, epoch)
                with self._forget_lock:
                    self._held_epoch = epoch
                    if self._forget_held_epoch == epoch:
                        self._forget_held_epoch = None
            except AgentRefused as exc:
                self._held = before
                raise AgentError(exc.code, str(exc)) from None
            except AgentError:
                self._held = before
                raise
            finally:
                self._observation = None
            self._remember_ticket(ticket)
            if request_id is not None:
                self._requests[request_id] = (digest, epoch, ticket)
        ticket.seal()
        ticket.event.wait(timeout / 1000.0)
        return self._result(ticket)

    def ticket(self, ticket_id: int) -> Tuple[int, Dict[str, Any]]:
        with self._compile_lock:
            self._prune_tickets()
        with self._tickets_lock:
            ticket = self._tickets.get(ticket_id)
        if ticket is None:
            raise AgentError("not_found", "Ticket unavailable; execution outcome is unknown. Do not replay.",
                             extra={"outcome_known": False, "retryable": False})
        return self._result(ticket)

    def request(self, request_id: str) -> Tuple[int, Dict[str, Any]]:
        with self._compile_lock:
            self._prune_tickets()
            record = self._requests.get(request_id)
        if record is None:
            raise AgentError("not_found", "Request unavailable; execution outcome is unknown. Do not replay.",
                             extra={"outcome_known": False, "retryable": False})
        return self._result(record[2])

    def _result(self, ticket: Ticket) -> Tuple[int, Dict[str, Any]]:
        body = ticket.as_dict()
        body.update(request_id=getattr(ticket, "request_id", None), retryable=False,
                    outcome_known=ticket.state == "done",
                    input_acknowledged=ticket.state == "done", application_verified=False)
        if ticket.state == "done":
            return 200, body
        if ticket.state == "pending":
            body["code"] = "timeout"
            body["error"] = ("still running: poll GET /api/agent/v1/tickets/"
                             f"{ticket.id} for the result")
            return HTTP_STATUS["timeout"], body
        return HTTP_STATUS.get(ticket.code, 502), body

    def _remember_ticket(self, ticket: Ticket) -> None:
        with self._tickets_lock:
            self._tickets[ticket.id] = ticket

    def _prune_tickets(self) -> None:
        now = time.monotonic()
        with self._tickets_lock:
            for key, ticket in list(self._tickets.items()):
                if ticket.finished_at is not None and now - ticket.finished_at > TICKET_TTL_S:
                    del self._tickets[key]
                    request_id = getattr(ticket, "request_id", None)
                    if request_id:
                        self._requests.pop(request_id, None)

    def _on_ticket_end(self, ticket: Ticket) -> None:
        # Runs on the link thread, maybe with the link lock held: leaf lock only, never _compile_lock.
        if ticket.state != "done":
            lock = getattr(self, "_forget_lock", None)
            if lock is not None:
                with lock:
                    if getattr(ticket, "compile_epoch", None) == self._held_epoch:
                        self._forget_held_epoch = ticket.compile_epoch
            elif getattr(ticket, "compile_epoch", None) == self._held_epoch:
                self._forget_held_epoch = ticket.compile_epoch
        done = sum(1 for r in ticket.results if r["status"] == "done")
        kinds = ", ".join(r["type"] for r in ticket.results[:4]) + ("…" if len(ticket.results) > 4 else "")
        text = (f"{kinds}: done" if ticket.state == "done"
                else f"{kinds}: {ticket.state} after {done}/{len(ticket.results)} ({ticket.error})")
        self.publish({"t": "agent_event", "kind": "action", "ticket": ticket.id,
                      "ok": ticket.state == "done", "text": text})

    # ---- compiling ---------------------------------------------------------------------
    def _point(self, raw: Dict[str, Any], space: str, xk: str = "x", yk: str = "y",
               required: bool = False) -> Optional[Tuple[float, float]]:
        if raw.get(xk) is None and raw.get(yk) is None:
            if required:
                raise AgentError("bad_request", f"{xk} and {yk} are required")
            return None
        if space == "screenshot":
            try:
                return self._observation.point(raw.get(xk), raw.get(yk))
            except (ValueError, AttributeError) as exc:
                raise AgentError("bad_request", str(exc) if isinstance(exc, ValueError) else "screenshot space requires an observation") from None
        if space == "px":
            size = self.frames.size()
            if size is None:
                raise AgentError("no_screen", "The screen size is unknown (no picture yet), so pixel "
                                              "coordinates cannot be used. Use space 'percent' or 'norm', "
                                              "or open the LocalKVM Agent window.")
            width, height = size
            x = _number(raw, xk, 0, width)
            y = _number(raw, yk, 0, height)
            return min((x + 0.5) / width, 1.0), min((y + 0.5) / height, 1.0)
        scale = {"norm": 1.0, "norm1000": 1000.0, "percent": 100.0}[space]
        tolerance = scale * 0.005
        x = _number(raw, xk, -tolerance, scale + tolerance)
        y = _number(raw, yk, -tolerance, scale + tolerance)
        return min(max(x / scale, 0.0), 1.0), min(max(y / scale, 0.0), 1.0)

    def _pair(self, raw: Dict[str, Any], key: str, space: str) -> Optional[Tuple[float, float]]:
        value = raw.get(key)
        if value is None:
            return None
        if not isinstance(value, (list, tuple)) or len(value) != 2:
            raise AgentError("bad_request", f"{key} must be [x, y]")
        return self._point({"x": value[0], "y": value[1]}, space, required=True)

    def _compile(self, actions: List[Any], space: str) -> Tuple[Ticket, List[Item]]:
        types: List[str] = []
        for i, raw in enumerate(actions):
            if not isinstance(raw, dict):
                raise AgentError("bad_request", f"action {i} must be an object")
            kind = raw.get("type")
            if kind not in ACTION_TYPES:
                raise AgentError("bad_request", f"action {i}: unknown type {kind!r} "
                                                f"(one of: {', '.join(ACTION_TYPES)})")
            types.append(kind)
        ticket = Ticket(types)
        items: List[Item] = []
        for index, raw in enumerate(actions):
            try:
                compiled, detail = self._compile_one(raw, space)
            except KeyNameError as exc:
                raise AgentError("bad_request", f"action {index} ({raw['type']}): {exc}") from None
            except AgentError as exc:
                exc.message = f"action {index} ({raw['type']}): {exc.message}"
                raise
            if detail:
                ticket.set_detail(index, detail)
            for item in compiled:
                item.index = index
                ticket.expect(index)
            items.extend(compiled)
        return ticket, items

    def _compile_one(self, raw: Dict[str, Any], space: str) -> Tuple[List[Item], str]:
        kind = raw["type"]
        held = self._held
        if kind in ("click", "double_click", "mouse_down", "mouse_up", "drag"):
            bit = BUTTONS[_choice(raw, "button", tuple(BUTTONS), "left")]
        if kind == "move":
            x, y = self._point(raw, space, required=True)  # type: ignore[misc]
            held.pointer = (x, y)
            return [_mouse(x, y, held.buttons)], ""
        if kind in ("click", "double_click"):
            x, y = self._point(raw, space) or held.pointer
            count = 2 if kind == "double_click" else int(_number(raw, "count", 1, 3, 1))
            base = held.buttons & ~bit
            items = [_mouse(x, y, base)]
            for _ in range(count):
                items += [_mouse(x, y, base | bit), _mouse(x, y, base)]
            held.pointer, held.buttons = (x, y), base
            return items, ""
        if kind in ("mouse_down", "mouse_up"):
            x, y = self._point(raw, space) or held.pointer
            held.buttons = (held.buttons | bit) if kind == "mouse_down" else (held.buttons & ~bit)
            held.pointer = (x, y)
            return [_mouse(x, y, held.buttons, coalesce_click=False)], ""
        if kind == "drag":
            start = self._pair(raw, "from", space) or self._point(raw, space, "x1", "y1", required=True)
            end = self._pair(raw, "to", space) or self._point(raw, space, "x2", "y2", required=True)
            steps = int(_number(raw, "steps", 1, 60, 12))
            hold = int(_number(raw, "hold_ms", 0, 1000, 60))
            base = held.buttons & ~bit
            (x1, y1), (x2, y2) = start, end  # type: ignore[misc]
            items = [_mouse(x1, y1, base), _mouse(x1, y1, base | bit, hold, coalesce_click=False)]
            for k in range(1, steps + 1):
                t = k / steps
                items.append(_mouse(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, base | bit, 15))
            items.append(_mouse(x2, y2, base))
            held.pointer, held.buttons = (x2, y2), base
            return items, ""
        if kind == "scroll":
            point = self._point(raw, space)
            items = []
            if point is not None:
                held.pointer = point
                items.append(_mouse(point[0], point[1], held.buttons))
            if raw.get("dy") is not None:
                dy = int(_number(raw, "dy", -50, 50))
                notches, up = abs(dy), dy < 0
            else:
                up = _choice(raw, "direction", ("up", "down"), "down") == "up"
                notches = int(_number(raw, "amount", 1, 50, 3))
            remaining = notches
            while remaining > 0:
                chunk = min(127, remaining)
                items.append(Item("wheel", {"v": chunk if up else -chunk, "h": 0, "buttons": held.buttons}))
                remaining -= chunk
            return items, ""
        if kind == "type":
            text = raw.get("text")
            limit = int(self.settings()["max_text_chars"])
            if not isinstance(text, str) or not 1 <= len(text) <= limit:
                raise AgentError("bad_request", f"text must be a string of 1..{limit} characters")
            settings = self.settings()
            layout = _choice(raw, "layout", LAYOUTS, settings["typing_layout"])
            speed = _choice(raw, "speed", SPEEDS, settings["typing_speed"])
            steps, skipped, typed = text_to_steps(text, layout, speed)
            items = [_kb(held.mods | mods, _merge_keys(held.keys, keys), hold) for mods, keys, hold in steps]
            detail = f"typed {typed} characters"
            if skipped:
                detail += f"; skipped {len(skipped)} distinct unsupported characters ({layout} layout)"
            return items, detail
        if kind == "key":
            spec = raw.get("keys", raw.get("key"))
            combos = parse_keys(spec)  # type: ignore[arg-type]
            hold = int(_number(raw, "hold_ms", 10, 2000, 60))
            items = []
            for mods, keys in combos:
                items.append(_kb(held.mods | mods, _merge_keys(held.keys, keys), hold))
                items.append(_kb(held.mods, held.keys, 30))
            return items, " then ".join(combo_name(m, k) for m, k in combos)
        if kind in ("key_down", "key_up"):
            spec = raw.get("key", raw.get("keys"))
            if not isinstance(spec, str):
                raise AgentError("bad_request", "key must be a key name or combo, e.g. 'shift'")
            mods, keys = parse_combo(spec)
            if kind == "key_down":
                held.mods |= mods
                held.keys = _merge_keys(held.keys, keys)
            else:
                held.mods &= ~mods
                held.keys = [k for k in held.keys if k not in keys]
            return [_kb(held.mods, held.keys)], combo_name(held.mods, held.keys) + " held"
        if kind == "release_all":
            self._held = _Held(pointer=held.pointer)
            return [Item("release_all")], ""
        # wait
        return [Item("noop", hold_ms=int(_number(raw, "ms", 0, 10_000)))], ""

    # ---- control -----------------------------------------------------------------------
    def _note_epoch_reset(self, epoch: Optional[str]) -> None:
        if not epoch:
            return
        with self._compile_lock:
            with self._forget_lock:
                if self._held_epoch != epoch:
                    self._forget_held_epoch = epoch
                    self._held = _Held(pointer=self._held.pointer)

    def pause(self, reason: str = "") -> None:
        paused_epoch = self.link.pause_agent(reason or "paused by the operator")
        self._note_epoch_reset(paused_epoch)
        self.publish({"t": "agent_event", "kind": "paused", "ok": True,
                      "text": f"Agent paused: {self.link.pause_reason}"})
        self.publish(self.link.status())

    def resume(self) -> None:
        resumed_epoch = self.link.resume_agent()
        self._note_epoch_reset(resumed_epoch)
        self.publish({"t": "agent_event", "kind": "resumed", "ok": True, "text": "Agent resumed"})
        self.publish(self.link.status())

    def release(self) -> None:
        released_epoch = self.link.release_agent()
        self._note_epoch_reset(released_epoch)
        self.publish({"t": "agent_event", "kind": "action", "ok": True,
                      "text": "Agent released every key and button"})

    def emergency_stop(self, confirm: Any) -> None:
        if confirm is not True:
            raise AgentError("bad_request", 'Emergency stop latches the ESP32 kill switch until someone '
                                            'resets the board. Send {"confirm": true} to do it.')
        log.warning("Emergency stop requested through the agent API.")
        stopped_epoch = self.link.submit({"op": "stop"})
        self._note_epoch_reset(stopped_epoch)
        self.publish({"t": "agent_event", "kind": "action", "ok": True,
                      "text": "Agent requested an EMERGENCY STOP"})

    def note_human(self, event: Dict[str, Any]) -> None:
        """Human input from a viewer window: pause an active agent (human takes over)."""
        op = event.get("op")
        if op in ("release", "stop"):
            with self._human_lock:
                self._human_buttons = 0
            with self._compile_lock:
                self._held = _Held(pointer=self._held.pointer)
            return
        with self._human_lock:
            buttons = event.get("buttons", self._human_buttons)
            changed_buttons = op in ("ma", "mr") and buttons != self._human_buttons
            if op in ("ma", "mr"):
                self._human_buttons = buttons
        if not (op in ("kb", "steps", "wh") or changed_buttons):
            return
        if not self.settings().get("auto_pause_on_human", True) or self.link.agent_paused:
            return
        state = self.link.agent_state()
        if not (state.get("active") or state.get("busy")):
            return
        self.pause("the operator used the keyboard or mouse")


# ---- OpenAPI ----------------------------------------------------------------------------------
def build_openapi(base_url: str) -> Dict[str, Any]:
    point = {"x": {"type": "number"}, "y": {"type": "number"}}
    button = {"type": "string", "enum": list(BUTTONS), "default": "left"}
    action = {
        "type": "object", "required": ["type"],
        "properties": {
            "type": {"type": "string", "enum": list(ACTION_TYPES)},
            **point, "button": button,
            "count": {"type": "integer", "minimum": 1, "maximum": 3},
            "from": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2,
                     "description": "drag start [x, y] (alternative to x1/y1)"},
            "to": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2,
                   "description": "drag end [x, y] (alternative to x2/y2)"},
            "x1": {"type": "number"}, "y1": {"type": "number"}, "x2": {"type": "number"},
            "y2": {"type": "number"}, "steps": {"type": "integer", "minimum": 1, "maximum": 60},
            "hold_ms": {"type": "integer"}, "direction": {"type": "string", "enum": ["up", "down"]},
            "amount": {"type": "integer", "minimum": 1, "maximum": 50},
            "dy": {"type": "integer", "description": "scroll notches, positive = down"},
            "text": {"type": "string"}, "layout": {"type": "string", "enum": list(LAYOUTS)},
            "speed": {"type": "string", "enum": list(SPEEDS)},
            "keys": {"description": "combo like 'ctrl+c', or a list of combos",
                     "oneOf": [{"type": "string"}, {"type": "array", "items": {"type": "string"}}]},
            "key": {"type": "string"}, "ms": {"type": "integer", "minimum": 0, "maximum": 10000},
        },
    }
    result = {"type": "object", "properties": {
        "ok": {"type": "boolean"}, "ticket": {"type": "integer"},
        "status": {"type": "string", "enum": ["done", "failed", "cancelled", "pending"]},
        "elapsed_ms": {"type": "integer"}, "results": {"type": "array", "items": {"type": "object"}},
        "error": {"type": "string"}, "code": {"type": "string"},
        "request_id": {"type": ["string", "null"]}, "outcome_known": {"type": "boolean"},
        "retryable": {"type": "boolean"}, "input_acknowledged": {"type": "boolean"},
        "application_verified": {"type": "boolean", "const": False}}}
    body = {"type": "object", "properties": {
        "actions": {"type": "array", "items": action, "maxItems": MAX_ACTIONS},
        "space": {"type": "string", "enum": list(SPACES), "default": "px"},
        "control_epoch": {"type": "string", "description": "Optional current agent.control_epoch; stale supplied values are rejected"},
        "observation_id": {"type": "string", "description": "Identity of the observed image; required for screenshot coordinate space"},
        "request_id": {"type": "string", "pattern": "^[A-Za-z0-9_.:-]{1,128}$", "description": "Stable duplicate-suppression identifier within the server instance"},
        "timeout_ms": {"type": "integer", "maximum": MAX_TIMEOUT_MS}}, "required": ["actions"]}

    def post(summary: str, schema: Dict[str, Any]) -> Dict[str, Any]:
        return {"post": {"summary": summary, "requestBody": {"required": True, "content": {
            "application/json": {"schema": schema}}}, "responses": {"200": {
                "description": "done", "content": {"application/json": {"schema": result}}}}}}

    paths: Dict[str, Any] = {
        "/status": {"get": {"summary": "Link, agent and screen status",
                            "responses": {"200": {"description": "status"}}}},
        "/screenshot": {"get": {"summary": "Current picture of the remote PC", "parameters": [
            {"name": "format", "in": "query", "schema": {"type": "string", "enum": ["jpeg", "png"]}},
            {"name": "quality", "in": "query", "schema": {"type": "number", "minimum": 0.1, "maximum": 1}},
            {"name": "max_width", "in": "query",
             "schema": {"type": "integer", "minimum": 0, "maximum": 3840},
             "description": "0 for native width, or 64..3840 pixels"},
            {"name": "grid", "in": "query", "schema": {"type": "integer", "enum": [0, 1]}},
            {"name": "fresh", "in": "query", "schema": {"type": "integer", "enum": [0, 1]}, "description": "Do not reuse cache or an earlier in-flight capture"},
            {"name": "roi", "in": "query", "schema": {"type": "string"}, "description": "x,y,width,height in full-source pixels; crop before encoding"}],
            "responses": {"200": {"description": "image", "content": {"image/jpeg": {}, "image/png": {}}}}}},
        "/actions": post("Run a list of actions and wait for the ESP32 to acknowledge them", body),
        "/tickets/{id}": {"get": {"summary": "Result of an earlier request", "parameters": [
            {"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}],
            "responses": {"200": {"description": "result"}}}},
        "/requests/{request_id}": {"get": {"summary": "Look up an action after a lost response; absence never authorizes replay",
            "parameters": [{"name": "request_id", "in": "path", "required": True, "schema": {"type": "string"}}],
            "responses": {"200": {"description": "input acknowledged"}, "504": {"description": "still pending"},
                          "404": {"description": "unknown outcome"}}}},
        "/pause": post("Pause the agent (human override)", {
            "type": "object",
            "properties": {"reason": {"type": "string", "maxLength": 200,
                                      "description": "Optional reason shown in status and logs"}}}),
        "/resume": post("Resume the agent", {"type": "object"}),
        "/release": post("Drop queued agent actions and release every key and button", {"type": "object"}),
        "/emergency_stop": post("Latch the ESP32 kill switch (needs a physical reset)", {
            "type": "object", "properties": {"confirm": {"type": "boolean"}}, "required": ["confirm"]}),
    }
    for kind in ACTION_TYPES:
        single = {"type": "object", "properties": {
            **{k: v for k, v in action["properties"].items() if k != "type"},
            **{k: v for k, v in body["properties"].items() if k != "actions"}}}
        paths[f"/{kind}"] = post(f"Run one '{kind}' action (same fields as in /actions)", single)
    error_schema = {"type": "object", "properties": {
        "ok": {"type": "boolean", "const": False}, "code": {"type": "string"},
        "error": {"type": "string"}}, "required": ["ok", "code", "error"]}
    errors = {
        "400": "Invalid request", "401": "Missing or invalid token", "403": "Disabled or bad origin",
        "404": "Unknown endpoint or history; never implies input was not delivered",
        "409": "Paused, killed, HID off, cancelled, stale control/observation or conflict",
        "502": "Input failed; a partial outcome may be unknown", "503": "Offline, no screen or capacity busy",
        "504": "Input still pending; inspect ticket/request status without replaying",
    }
    for entry in paths.values():
        for operation in entry.values():
            for code, description in errors.items():
                response = operation["responses"].setdefault(code, {"description": description})
                response["content"] = {"application/json": {"schema": {
                    "anyOf": [error_schema, result]} if code in ("404", "409", "502", "504") else error_schema}}
                if code == "503":
                    response["headers"] = {"Retry-After": {"description": "Present for capacity rejection only",
                                                           "schema": {"type": "string"}}}
    image_headers = {}
    for name in ("X-Observation-Id", "X-Control-Epoch", "X-Source-Generation", "X-Frame-Freshness", "X-Source-Mode",
                 "X-Source-Age-Basis"):
        image_headers[name] = {"schema": {"type": "string"}}
    for name in ("X-Image-Width", "X-Image-Height", "X-Screen-Width", "X-Screen-Height",
                 "X-Crop-X", "X-Crop-Y", "X-Crop-Width", "X-Crop-Height", "X-Source-Seq"):
        image_headers[name] = {"schema": {"type": "integer"}}
    for name in ("X-Frame-Age-Ms", "X-Source-Age-Ms", "X-Capture-Ms", "X-Encode-Ms"):
        image_headers[name] = {"schema": {"type": "number"}}
    image_headers["X-Frame-Age-Ms"]["description"] = "Relay receipt age, not physical capture age"
    image_headers["X-Source-Age-Ms"]["description"] = "Source age using X-Source-Age-Basis; track_timeline is a lower bound, not physical HDMI age; omitted when unknown"
    image_headers["X-Source-Age-Basis"]["description"] = "capture_time, track_timeline, video_presentation, or unknown"
    paths["/screenshot"]["get"]["responses"]["200"]["headers"] = image_headers
    for name in ("pause", "resume", "release", "emergency_stop"):
        paths[f"/{name}"]["post"]["responses"]["200"] = {"description": "Current status",
            "content": {"application/json": {"schema": {"type": "object"}}}}
    return {
        "openapi": "3.1.0",
        "info": {"title": "LocalKVM Agent API", "version": __version__,
                 "description": "Drive a second PC through a capture card and an ESP32 USB-HID bridge. "
                                "Coordinates are in the request's 'space': px (capture pixels), norm "
                                "(0..1), norm1000 (0..1000), percent (0..100), or screenshot "
                                "(pixels of the bound observation). HID acknowledgement is not application success."},
        "servers": [{"url": base_url.rstrip("/") + "/api/agent/v1"}],
        "components": {"securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}}},
        "security": [{"bearer": []}],
        "paths": paths,
    }
