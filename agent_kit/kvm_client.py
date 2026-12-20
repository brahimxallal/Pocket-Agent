"""Small stdlib client for the LocalKVM Agent REST API (``/api/agent/v1``).

Every action call waits for ESP32 acknowledgement (or failure). An acknowledgement confirms
input delivery to the firmware; it does not verify the target application outcome. Failures raise :class:`LocalKVMError`.

    from agent_kit import LocalKVMClient
    kvm = LocalKVMClient()                      # http://127.0.0.1:8766, token from agent-token
    shot = kvm.screenshot(max_width=1280)       # Screenshot(data, mime, image_w, ...)
    kvm.click(50, 50, space="percent")          # centre of the remote screen
    kvm.type_text("hello")
    kvm.key("ctrl+s")

Only the Python standard library is used (Python 3.8+). Proxies are never used: the token and the
screen images go straight to the local server. No Origin header is ever sent.
"""

from __future__ import annotations

import base64
import http.client
import ipaddress
import math
import json
import os
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

__all__ = [
    "DEFAULT_URL",
    "DEFAULT_TOKEN_FILE",
    "LocalKVMClient",
    "LocalKVMError",
    "Screenshot",
]

DEFAULT_URL = "http://127.0.0.1:8766"
API_PREFIX = "/api/agent/v1"
ENV_URL = "LOCALKVM_AGENT_URL"
ENV_TOKEN = "LOCALKVM_AGENT_TOKEN"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_TOKEN_FILE = os.path.join(REPO_ROOT, "agent-token")
USER_AGENT = "localkvm-agent-kit/3.0.0"

JsonDict = Dict[str, Any]
Keys = Union[str, Sequence[str]]

_STATUS_CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    409: "conflict",
    421: "bad_host",
    502: "failed",
    503: "offline",
    504: "timeout",
}

# What an agent (LLM) should do next for each error code.
_HINTS = {
    "paused": "The human operator paused the agent (or took over). Stop and report; resume when the user asks to continue, then observe again.",
    "killed": "The emergency stop is latched (the ESP32 needs a physical reset). Stop completely.",
    "hid_off": "Keyboard/mouse are off in LocalKVM (command map not verified). Ask the operator.",
    "offline": "Check device power and the configured network route. Follow the active controller's recovery instructions.",
    "no_screen": "No fresh picture: check the capture source and connection for the active backend.",
    "unreachable": "LocalKVM Agent is not running. Ask the operator to start LocalKVM.bat.",
    "unauthorized": "The agent token is wrong. Ask the operator to check the agent-token file.",
    "no_token": "Ask the operator for the agent token (agent-token file).",
    "disabled": "The agent API is turned off in LocalKVM Agent's config. Ask the operator.",
    "bad_request": "Fix the arguments and try again.",
    "timeout": "Outcome may be unknown. Inspect the ticket/request status and screen; do not replay automatically.",
    "failed": "Inspect ticket/request status and stop if the outcome is unknown; do not replay automatically.",
}


class LocalKVMError(Exception):
    """An error from the agent API (tech_doc §2) or from reaching it.

    ``code`` is the API's error code (``paused``, ``killed``, ``hid_off``, ``offline``,
    ``no_screen``, ``timeout``, ``failed``, ``bad_request``, ``unauthorized``…) or, for errors on
    this side of the connection, ``unreachable``, ``timeout``, ``no_token`` or ``bad_response``.
    ``status_code`` is the HTTP status (0 when no HTTP response was received). ``body`` is the
    decoded JSON error/result body (``{}`` when there was none).
    """

    def __init__(
        self,
        code: str,
        message: str = "",
        status_code: int = 0,
        body: Optional[Mapping[str, Any]] = None,
    ) -> None:
        super().__init__("{}: {}".format(code, message) if message else code)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.body: JsonDict = dict(body or {})

    @property
    def ticket(self) -> Optional[int]:
        """Ticket id of the failed/pending action batch, when the server returned one."""
        value = self.body.get("ticket")
        return value if isinstance(value, int) else None

    @property
    def hint(self) -> str:
        """What an agent should do next ("" when there is no specific advice)."""
        return _HINTS.get(self.code, "")

    def describe(self) -> str:
        """One line for an LLM: code, message and what to do next."""
        text = "LocalKVM error {}: {}".format(self.code, self.message or self.code)
        context = ["{}={}".format(key, json.dumps(self.body[key], separators=(",", ":")))
                   for key in ("ticket", "status", "outcome_known", "retryable", "request_id")
                   if key in self.body]
        if context:
            text += " (" + ", ".join(context) + ")"
        return text + (" " + self.hint if self.hint else "")


@dataclass(frozen=True)
class Screenshot:
    """One frame of the target screen.

    ``image_w``/``image_h`` are the size of this (possibly downscaled) image; ``screen_w``/
    ``screen_h`` the size of the full capture frame (the ``px`` coordinate space).
    """

    data: bytes = field(repr=False)
    mime: str
    image_w: int
    image_h: int
    screen_w: int
    screen_h: int
    age_ms: Optional[float]
    observation_id: Optional[str] = None
    control_epoch: Optional[str] = None
    source_generation: Optional[str] = None
    crop_x: int = 0
    crop_y: int = 0
    crop_w: Optional[int] = None
    crop_h: Optional[int] = None
    freshness: str = "unknown"
    source_age_ms: Optional[float] = None
    capture_ms: Optional[float] = None
    encode_ms: Optional[float] = None
    source_seq: Optional[int] = None
    source_mode: str = "unknown"
    source_age_basis: str = "unknown"

    @property
    def image_id(self) -> Optional[str]:
        return self.observation_id

    @property
    def roi(self) -> Tuple[int, int, int, int]:
        return self.crop_x, self.crop_y, self.crop_w or self.screen_w, self.crop_h or self.screen_h

    def metadata(self) -> JsonDict:
        return {"observation_id": self.observation_id, "image_id": self.image_id,
                "control_epoch": self.control_epoch, "source_generation": self.source_generation,
                "image_width": self.image_w, "image_height": self.image_h,
                "screen_width": self.screen_w, "screen_height": self.screen_h,
                "roi": list(self.roi), "freshness": self.freshness,
                "source_age_ms": self.source_age_ms, "age_ms": self.age_ms,
                "capture_ms": self.capture_ms, "encode_ms": self.encode_ms,
                "source_seq": self.source_seq, "source_mode": self.source_mode,
                "source_age_basis": self.source_age_basis}

    def base64(self) -> str:
        """The image as a base64 string (no newlines)."""
        return base64.b64encode(self.data).decode("ascii")

    def save(self, path: str) -> str:
        """Write the image to ``path`` and return the path."""
        with open(path, "wb") as fh:
            fh.write(self.data)
        return path

    def to_norm(self, x: float, y: float) -> Tuple[float, float]:
        """Convert a pixel of this image to the ``norm`` space (0..1), pixel centres."""
        if self.image_w <= 0 or self.image_h <= 0:
            raise ValueError("the screenshot has no image size")
        if not all(math.isfinite(v) for v in (x, y)) or not (0 <= x < self.image_w and 0 <= y < self.image_h):
            raise ValueError("point is outside the screenshot")
        if self.screen_w <= 0 or self.screen_h <= 0:
            raise ValueError("the screenshot has no screen size")
        cx, cy, cw, ch = self.roi
        return ((cx + (x + 0.5) * cw / self.image_w) / self.screen_w,
                (cy + (y + 0.5) * ch / self.image_h) / self.screen_h)


def _clean(body: Mapping[str, Any]) -> JsonDict:
    """Drop ``None`` values so the server applies its own defaults."""
    return {k: v for k, v in body.items() if v is not None}


def _point(x: Optional[float], y: Optional[float]) -> JsonDict:
    if (x is None) != (y is None):
        raise ValueError("give both x and y, or neither (the last pointer position is used)")
    return {} if x is None else {"x": x, "y": y}


def _header_int(headers: Any, name: str) -> int:
    try:
        value = float(headers.get(name, ""))
        return int(value) if math.isfinite(value) else 0
    except (TypeError, ValueError, OverflowError):
        return 0


def _header_float(headers: Any, name: str) -> Optional[float]:
    try:
        value = float(headers.get(name, ""))
        return value if math.isfinite(value) else None
    except (TypeError, ValueError):
        return None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class LocalKVMClient:
    """Client for the LocalKVM Agent REST API.

    Args:
        base_url: server address; default ``$LOCALKVM_AGENT_URL`` or ``http://127.0.0.1:8766``.
        token: the agent token. When not given: ``token_file`` if given, else
            ``$LOCALKVM_AGENT_TOKEN``, else the ``agent-token`` file in the repository root.
            The token is read on the first request, so the client can be built before the app
            has created the file.
        token_file: path of a file whose first line is the agent token.
        timeout: socket timeout in seconds (raised automatically for long ``timeout_ms``).
    """

    def __init__(
        self,
        base_url: Optional[str] = None,
        token: Optional[str] = None,
        token_file: Optional[str] = None,
        timeout: float = 60.0,
    ) -> None:
        url = (base_url or os.environ.get(ENV_URL) or DEFAULT_URL).strip().rstrip("/")
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("base_url must look like http://127.0.0.1:8766")
        if parts.username is not None or parts.password is not None or parts.path or parts.query or parts.fragment:
            raise ValueError("base_url must be a loopback origin without credentials, path, query or fragment")
        hostname = parts.hostname or ""
        try:
            local = hostname.lower() == "localhost" or ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            local = False
        if not local or "%" in hostname:
            raise ValueError("base_url must use localhost or a loopback IP address")
        try:
            parts.port
        except ValueError:
            raise ValueError("base_url has an invalid port") from None
        # Resolve localhost ourselves to avoid DNS/proxy routing of the bearer token.
        if hostname.lower() == "localhost":
            url = urllib.parse.urlunsplit((parts.scheme, "127.0.0.1" + (":" + str(parts.port) if parts.port else ""), "", "", ""))
        self.base_url = url
        self.timeout = float(timeout)
        self._explicit_token = bool(token and token.strip())
        self._token: Optional[str] = token.strip() if token and token.strip() else None
        self._token_file = token_file
        # An empty ProxyHandler: never route the token or screen images through a proxy.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def __repr__(self) -> str:  # never show the token
        return "LocalKVMClient(base_url={!r})".format(self.base_url)

    @property
    def console_url(self) -> str:
        """The agent console page (``/agent``) of this server."""
        return self.base_url + "/agent"

    # ------------------------------------------------------------------ transport
    def _resolve_token(self) -> str:
        if self._token:
            return self._token
        path = self._token_file
        if not path:
            env = os.environ.get(ENV_TOKEN, "").strip()
            if env:
                self._token = env
                return env
            path = DEFAULT_TOKEN_FILE
        try:
            with open(path, "r", encoding="utf-8") as fh:
                token = fh.readline().strip()
        except OSError as exc:
            raise LocalKVMError(
                "no_token",
                "agent token file not found or unreadable ({}). Start LocalKVM Agent once, "
                "or run: py -3 LocalKVM.pyw --print-agent-token".format(exc.__class__.__name__),
            ) from None
        if not token:
            raise LocalKVMError("no_token", "agent token file is empty")
        self._token = token
        return token

    def _request(
        self,
        method: str,
        path: str,
        body: Optional[Mapping[str, Any]] = None,
        query: Optional[Mapping[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> Tuple[int, Any, bytes]:
        url = self.base_url + API_PREFIX + path
        if query:
            url += "?" + urllib.parse.urlencode(query)
        headers = {
            "Authorization": "Bearer " + self._resolve_token(),
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        }
        data = None
        if method == "POST":
            data = json.dumps(dict(body or {}), separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        wait = self.timeout if timeout is None else timeout
        try:
            with self._opener.open(req, timeout=wait) as resp:
                return resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read()
            finally:
                exc.close()
            if exc.code == 401 and not self._explicit_token:
                self._token = None  # re-read the token file/env on the next call
            raise self._error_from(exc.code, raw) from None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, (socket.timeout, TimeoutError)):
                raise self._timeout_error(wait) from None
            raise self._unreachable(exc.reason) from None
        except (socket.timeout, TimeoutError):
            raise self._timeout_error(wait) from None
        except (OSError, http.client.HTTPException) as exc:
            raise self._unreachable(exc) from None

    def _timeout_error(self, wait: float) -> LocalKVMError:
        return LocalKVMError("timeout", "no answer from {} within {:.0f} s".format(self.base_url, wait), body={"outcome_known": False, "retryable": False})

    def _unreachable(self, reason: Any) -> LocalKVMError:
        return LocalKVMError("unreachable", "LocalKVM Agent is not reachable at {} ({})".format(self.base_url, reason))

    @staticmethod
    def _error_from(status: int, raw: bytes) -> LocalKVMError:
        obj: Any = None
        try:
            obj = json.loads(raw.decode("utf-8")) if raw else None
        except (UnicodeDecodeError, ValueError):
            obj = None
        default_code = _STATUS_CODES.get(status, "http_{}".format(status))
        if isinstance(obj, dict):
            code = str(obj.get("code") or default_code)
            message = str(obj.get("error") or obj.get("message") or http.client.responses.get(status, ""))
            return LocalKVMError(code, message, status, obj)
        text = raw[:200].decode("utf-8", "replace").strip() if raw else ""
        return LocalKVMError(default_code, text or http.client.responses.get(status, ""), status)

    def _json(
        self,
        method: str,
        path: str,
        body: Optional[Mapping[str, Any]] = None,
        timeout: Optional[float] = None,
    ) -> JsonDict:
        status, _headers, raw = self._request(method, path, body=body, timeout=timeout)
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise LocalKVMError("bad_response", "the server did not return JSON", status) from None
        if not isinstance(obj, dict):
            raise LocalKVMError("bad_response", "the server did not return a JSON object", status)
        if obj.get("ok") is False:
            raise LocalKVMError(
                str(obj.get("code") or "failed"), str(obj.get("error") or "action failed"), status, obj
            )
        return obj

    def _act(
        self,
        path: str,
        body: Mapping[str, Any],
        space: Optional[str] = None,
        timeout_ms: Optional[int] = None,
        *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None,
    ) -> JsonDict:
        payload = _clean(body)
        if space is not None:
            payload["space"] = space
        wait = None
        if timeout_ms is not None:
            payload["timeout_ms"] = int(timeout_ms)
            wait = max(self.timeout, timeout_ms / 1000.0 + 5.0)
        payload.update(_clean({"control_epoch": control_epoch, "observation_id": observation_id, "request_id": request_id}))
        try:
            return self._json("POST", path, payload, timeout=wait)
        except LocalKVMError as exc:
            if request_id is not None:
                exc.body.setdefault("request_id", request_id)
            if exc.status_code == 0:
                exc.body.setdefault("outcome_known", False)
                exc.body.setdefault("retryable", False)
            raise

    # ------------------------------------------------------------------ reading
    def status(self) -> JsonDict:
        """Status object (tech_doc §4): link, screen size, agent pause state, limits."""
        return self._json("GET", "/status")

    def screenshot(
        self,
        format: str = "jpeg",
        quality: float = 0.85,
        max_width: Optional[int] = None,
        grid: bool = False,
        roi: Optional[Sequence[int]] = None,
        fresh: bool = False,
    ) -> Screenshot:
        """Grab the current target screen (relayed from the page that holds the capture card).

        ``max_width`` downscales (64..3840); ``grid`` draws a labelled coordinate grid.
        """
        if format not in ("jpeg", "png"):
            raise ValueError("format must be 'jpeg' or 'png'")
        query: JsonDict = {"format": format, "quality": quality, "grid": 1 if grid else 0}
        if max_width is not None:
            query["max_width"] = int(max_width)
        if roi is not None:
            if len(roi) != 4 or any(isinstance(v, bool) or not isinstance(v, int) for v in roi):
                raise ValueError("roi must be four integers: x, y, width, height")
            query["roi"] = ",".join(str(v) for v in roi)
        if fresh:
            query["fresh"] = 1
        _status, headers, data = self._request("GET", "/screenshot", query=query)
        mime = headers.get_content_type() if hasattr(headers, "get_content_type") else ""
        if not mime.startswith("image/"):
            mime = "image/png" if format == "png" else "image/jpeg"
        return Screenshot(
            data=data,
            mime=mime,
            image_w=_header_int(headers, "X-Image-Width"),
            image_h=_header_int(headers, "X-Image-Height"),
            screen_w=_header_int(headers, "X-Screen-Width"),
            screen_h=_header_int(headers, "X-Screen-Height"),
            age_ms=_header_float(headers, "X-Frame-Age-Ms"),
            observation_id=headers.get("X-Observation-Id") or None,
            control_epoch=headers.get("X-Control-Epoch") or None,
            source_generation=headers.get("X-Source-Generation") or None,
            crop_x=_header_int(headers, "X-Crop-X"), crop_y=_header_int(headers, "X-Crop-Y"),
            crop_w=_header_int(headers, "X-Crop-Width") or None,
            crop_h=_header_int(headers, "X-Crop-Height") or None,
            freshness=headers.get("X-Frame-Freshness", "unknown"),
            source_age_ms=_header_float(headers, "X-Source-Age-Ms"),
            capture_ms=_header_float(headers, "X-Capture-Ms"),
            encode_ms=_header_float(headers, "X-Encode-Ms"),
            source_seq=_header_int(headers, "X-Source-Seq") if headers.get("X-Source-Seq") is not None else None,
            source_mode=headers.get("X-Source-Mode", "unknown"),
            source_age_basis=headers.get("X-Source-Age-Basis", "unknown"),
        )

    def ticket(self, ticket_id: int) -> JsonDict:
        """Current state of an action ticket (e.g. one that timed out with status ``pending``)."""
        status, _headers, raw = self._request_lenient("/tickets/{}".format(int(ticket_id)))
        try:
            obj = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise LocalKVMError("bad_response", "the server did not return JSON", status) from None
        if not isinstance(obj, dict):
            raise LocalKVMError("bad_response", "the server did not return a JSON object", status)
        return obj

    def request_status(self, request_id: str) -> JsonDict:
        """Inspect a request without replaying an uncertain action."""
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("request_id must be a non-empty string")
        status, _headers, raw = self._request_lenient("/requests/" + urllib.parse.quote(request_id, safe=""))
        try:
            result = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise LocalKVMError("bad_response", "the server did not return JSON", status) from None
        if not isinstance(result, dict):
            raise LocalKVMError("bad_response", "the server did not return an object", status)
        return result

    def _request_lenient(self, path: str) -> Tuple[int, Any, bytes]:
        """GET that returns a Result body even when the ticket failed (non-2xx with a ticket)."""
        try:
            return self._request("GET", path)
        except LocalKVMError as exc:
            if "ticket" in exc.body or "request_id" in exc.body:
                return exc.status_code, None, json.dumps(exc.body).encode("utf-8")
            raise

    # ------------------------------------------------------------------ actions
    def actions(
        self,
        actions: Sequence[Mapping[str, Any]],
        space: str = "px",
        timeout_ms: Optional[int] = None,
        *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None,
    ) -> JsonDict:
        """Run a batch of actions (tech_doc §5) as one ticket; a failure stops the rest."""
        body = {"actions": [dict(a) for a in actions]}
        return self._act("/actions", body, space=space, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def click(
        self,
        x: Optional[float] = None,
        y: Optional[float] = None,
        button: str = "left",
        count: int = 1,
        space: str = "px",
        timeout_ms: Optional[int] = None,
        *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None,
    ) -> JsonDict:
        """Move to (x, y) and click ``count`` times (no x/y: click at the current position)."""
        body = dict(_point(x, y), button=button, count=count)
        return self._act("/click", body, space=space, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def double_click(
        self,
        x: Optional[float] = None,
        y: Optional[float] = None,
        button: str = "left",
        space: str = "px",
        timeout_ms: Optional[int] = None,
        *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None,
    ) -> JsonDict:
        """Move to (x, y) and double-click."""
        body = dict(_point(x, y), button=button)
        return self._act("/double_click", body, space=space, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def move(self, x: float, y: float, space: str = "px", timeout_ms: Optional[int] = None, *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None) -> JsonDict:
        """Move the pointer to (x, y) without clicking."""
        return self._act("/move", _point(x, y), space=space, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def mouse_down(
        self,
        x: Optional[float] = None,
        y: Optional[float] = None,
        button: str = "left",
        space: str = "px",
        timeout_ms: Optional[int] = None,
        *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None,
    ) -> JsonDict:
        """Press and hold a mouse button (release it with :meth:`mouse_up` or :meth:`release_all`)."""
        body = dict(_point(x, y), button=button)
        return self._act("/mouse_down", body, space=space, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def mouse_up(
        self,
        x: Optional[float] = None,
        y: Optional[float] = None,
        button: str = "left",
        space: str = "px",
        timeout_ms: Optional[int] = None,
        *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None,
    ) -> JsonDict:
        """Release a mouse button."""
        body = dict(_point(x, y), button=button)
        return self._act("/mouse_up", body, space=space, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def drag(
        self,
        x1: float,
        y1: float,
        x2: float,
        y2: float,
        button: str = "left",
        steps: Optional[int] = None,
        hold_ms: Optional[int] = None,
        space: str = "px",
        timeout_ms: Optional[int] = None,
        *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None,
    ) -> JsonDict:
        """Press at (x1, y1), move in ``steps`` steps (server default 12) and release at (x2, y2)."""
        body = {"x1": x1, "y1": y1, "x2": x2, "y2": y2, "button": button, "steps": steps, "hold_ms": hold_ms}
        return self._act("/drag", body, space=space, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def scroll(
        self,
        direction: str = "down",
        amount: int = 3,
        x: Optional[float] = None,
        y: Optional[float] = None,
        space: str = "px",
        timeout_ms: Optional[int] = None,
        *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None,
    ) -> JsonDict:
        """Turn the wheel ``amount`` notches up or down (optionally after moving to x, y)."""
        body = dict(_point(x, y), direction=direction, amount=amount)
        return self._act("/scroll", body, space=space, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def type_text(
        self,
        text: str,
        layout: Optional[str] = None,
        speed: Optional[str] = None,
        timeout_ms: Optional[int] = None,
        *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None,
    ) -> JsonDict:
        """Type ``text`` key by key with the target's layout (``us``/``fr``); speed fast|normal|careful."""
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        body = {"text": text, "layout": layout, "speed": speed}
        return self._act("/type", body, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def key(self, keys: Keys, hold_ms: Optional[int] = None, timeout_ms: Optional[int] = None, *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None) -> JsonDict:
        """Press a combo such as ``"ctrl+c"``, ``"win+r"``, ``"enter"`` (or a list of combos in turn)."""
        value: Union[str, List[str]] = keys if isinstance(keys, str) else [str(k) for k in keys]
        return self._act("/key", {"keys": value, "hold_ms": hold_ms}, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def key_down(self, key: str, timeout_ms: Optional[int] = None, *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None) -> JsonDict:
        """Hold a key or combo down until :meth:`key_up` / :meth:`release_all`."""
        return self._act("/key_down", {"key": key}, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def key_up(self, key: str, timeout_ms: Optional[int] = None, *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None) -> JsonDict:
        """Release a key or combo held with :meth:`key_down`."""
        return self._act("/key_up", {"key": key}, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def release_all(self, timeout_ms: Optional[int] = None, *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None) -> JsonDict:
        """Release every key and mouse button."""
        return self._act("/release_all", {}, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    def wait(self, ms: int, timeout_ms: Optional[int] = None, *, control_epoch: Optional[str] = None, observation_id: Optional[str] = None, request_id: Optional[str] = None) -> JsonDict:
        """Wait ``ms`` milliseconds in the action queue (0..10000)."""
        return self._act("/wait", {"ms": int(ms)}, timeout_ms=timeout_ms, control_epoch=control_epoch, observation_id=observation_id, request_id=request_id)

    # ------------------------------------------------------------------ control
    def pause(self, reason: str = "") -> JsonDict:
        """Pause the agent: queued agent actions are cancelled and new ones refused (409 paused)."""
        return self._json("POST", "/pause", {"reason": reason} if reason else {})

    def resume(self) -> JsonDict:
        """Resume after a pause."""
        return self._json("POST", "/resume", {})

    def release(self) -> JsonDict:
        """Cancel queued agent actions and queue priority key/button cleanup.

        Returns control status without waiting for the device to confirm physical release.
        """
        return self._json("POST", "/release", {})

    def emergency_stop(self, confirm: bool = False) -> JsonDict:
        """Latch the ESP32 kill switch. Needs ``confirm=True``.

        This is not a cancel: the ESP32 ignores all input until it is physically reset.
        Use :meth:`release` or :meth:`pause` to merely stop the agent.
        """
        if confirm is not True:
            raise ValueError(
                "emergency_stop latches the ESP32 kill switch until it is physically reset; "
                "call emergency_stop(confirm=True) only if that is really intended"
            )
        return self._json("POST", "/emergency_stop", {"confirm": True})
