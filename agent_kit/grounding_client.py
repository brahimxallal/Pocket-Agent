"""Local VLM point proposals only: no capture, input, logging, or retries.

The caller supplies an unannotated PNG and its original screenshot dimensions.
GroundingClient strips metadata with the bounded Pillow decoder; Qwen and Holo2
keep their dimensions and Holo1.5 uses the reviewed factor-28 bicubic smart-resize
(area 3,136 through 1,003,520). These are evaluation defaults, not inferred server settings.
The server must not resize, crop or pad the sent image further. The low-level
ground_element/build_request functions accept already prepared images. A crop is
the whole supplied screenshot; offsets belong to Screenshot.to_norm.

Qwen and integer Holo2 coordinates span [0, 1000] on each axis; Holo1.5 coordinates
span [0, image_size) and may be fractional. Scale by original_size / coordinate_space_size,
round to nearest pixel (ties up), then bound the rounded result to [0, original_size - 1].
Invalid model coordinates are rejected BEFORE rounding, never repaired by clamping.

Prompt and scaling adapted from trycua/cua a90b916; see grounding-NOTICE.md (MIT).
"""
import base64
import errno
import http.client
import io
import json
import math
import re
import select
import socket
import ssl
import struct
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional, Tuple
from urllib.parse import urlsplit, urlunsplit
from urllib.request import Request


_MAX_RESPONSE_BYTES = 65536
_HOLO2_CLICK_SCHEMA = {
    "properties": {
        "x": {"description": "The x coordinate, normalized between 0 and 1000.",
              "maximum": 1000, "minimum": 0, "title": "X", "type": "integer"},
        "y": {"description": "The y coordinate, normalized between 0 and 1000.",
              "maximum": 1000, "minimum": 0, "title": "Y", "type": "integer"},
    },
    "required": ["x", "y"], "title": "ClickCoordinates", "type": "object",
}

ERROR_MESSAGES = {
    "grounding_disabled": "Local grounding is disabled; OCR is available.",
    "grounding_configuration_error": "Check local grounding settings; OCR is available.",
    "grounding_unavailable": "Local grounding is unavailable; OCR is available.",
    "grounding_timeout": "Local grounding timed out; OCR is available.",
    "grounding_invalid_response": "Local grounding returned no valid single point; OCR is available.",
    "grounding_capacity_exceeded": "All mark IDs are occupied by OCR; no grounding was requested.",
    "grounding_observation_expired": "Observation expired; observe again before requesting approval.",
}


class GroundingError(ValueError):
    """Static, content-free errors suitable for the partial-success response."""

    def __init__(self, code):
        super().__init__(ERROR_MESSAGES[code])
        self.code = code


class GroundingCancelled(Exception):
    """Control invalidation is not an OCR-preserving model failure."""


class _Budget:
    def __init__(self, timeout, clock, deadline, cancelled):
        self.clock = clock
        self.deadline = clock() + timeout
        if deadline is not None:
            try:
                valid_deadline = type(deadline) in (int, float) and math.isfinite(deadline)
            except OverflowError:
                valid_deadline = False
            if not valid_deadline:
                raise GroundingError("grounding_configuration_error")
            self.deadline = min(self.deadline, deadline)
        self.cancelled = cancelled

    def remaining(self):
        if self.cancelled is not None and self.cancelled():
            raise GroundingCancelled("grounding interrupted")
        remaining = self.deadline - self.clock()
        if remaining <= 0:
            raise GroundingError("grounding_timeout")
        return remaining

    def wait(self, sock, *, writing=False):
        while True:
            remaining = self.remaining()
            ready = select.select([] if writing else [sock], [sock] if writing else [],
                                  [sock], min(.05, remaining))
            self.remaining()
            if any(ready):
                return

    def io(self, sock, operation, *, writing=False):
        while True:
            self.remaining()
            try:
                result = operation()
            except ssl.SSLWantReadError:
                self.wait(sock)
            except ssl.SSLWantWriteError:
                self.wait(sock, writing=True)
            except BlockingIOError:
                self.wait(sock, writing=writing)
            else:
                self.remaining()
                return result


@dataclass(frozen=True)
class GroundingConfig:
    endpoint_url: Optional[str] = field(default=None, repr=False)
    model: Optional[str] = field(default=None, repr=False)
    model_family: str = "qwen3-vl"
    timeout: float = 20.0
    endpoint: Optional[str] = field(default=None, init=False)
    error_code: Optional[str] = field(default=None, init=False)

    def __post_init__(self):
        try:
            _validate_family(self.model_family)
            if type(self.timeout) not in (int, float) or not 0 < self.timeout <= 30:
                raise ValueError()
            if self.endpoint_url is None and self.model is None:
                if self.model_family != "qwen3-vl" or self.timeout != 20:
                    raise ValueError()
                object.__setattr__(self, "error_code", "grounding_disabled")
                return
            endpoint = _loopback_endpoint(self.endpoint_url)
            if not isinstance(self.model, str) or not self.model.strip():
                raise ValueError()
            parts = urlsplit(endpoint)
            host = "[::1]" if parts.hostname == "::1" else "127.0.0.1"
            port = parts.port or (443 if parts.scheme == "https" else 80)
            object.__setattr__(self, "endpoint_url", endpoint)
            object.__setattr__(self, "endpoint", f"{host}:{port}")
        except (ValueError, TypeError, OverflowError):
            object.__setattr__(self, "error_code", "grounding_configuration_error")

    @property
    def enabled(self):
        return self.error_code is None


class GroundingClient:
    """Operator configuration and trusted injectable I/O; construction sends nothing."""

    def __init__(self, config=None, *, transport=None):
        self.config = config if config is not None else GroundingConfig()
        self.transport = transport

    def ground(self, *, image_png, target, original_width, original_height, timeout=None,
               clock=time.monotonic, deadline=None, cancelled=None):
        if self.config.error_code:
            raise GroundingError(self.config.error_code)
        from .kvm_client import Screenshot
        from .perception import PerceptionError, prepare_grounding_png

        if timeout is None:
            timeout = self.config.timeout
        else:
            try:
                valid_timeout = type(timeout) in (int, float) and math.isfinite(timeout) and timeout > 0
            except OverflowError:
                valid_timeout = False
            if not valid_timeout:
                raise GroundingError("grounding_configuration_error")
            timeout = min(timeout, self.config.timeout)
        budget = _Budget(timeout, clock, deadline, cancelled)
        budget.remaining()
        size = (holo_image_size(original_width, original_height)
                if self.config.model_family == "holo1.5" else None)
        # This is an in-memory image description, never a capture or client call.
        source = Screenshot(image_png, "image/png", original_width, original_height,
                            original_width, original_height, 0, observation_id="grounding-source")
        try:
            image_png = prepare_grounding_png(source, size=size)
        except PerceptionError:
            raise GroundingError("grounding_invalid_response") from None
        budget.remaining()
        return ground_element(endpoint_url=self.config.endpoint_url, model=self.config.model,
            model_family=self.config.model_family, timeout=timeout,
            image_png=image_png, target=target, original_width=original_width,
            original_height=original_height, transport=self.transport, clock=clock,
            deadline=budget.deadline, cancelled=cancelled)


def holo_image_size(width: int, height: int) -> Tuple[int, int]:
    """Pure bounded Holo evaluation geometry; no allocation, cropping or padding."""
    from .perception import MAX_IMAGE_DIMENSION, MAX_IMAGE_PIXELS

    if (any(type(v) is not int or not 1 <= v <= MAX_IMAGE_DIMENSION for v in (width, height))
            or width * height > MAX_IMAGE_PIXELS):
        raise GroundingError("grounding_invalid_response")
    factor, minimum, maximum = 28, 3136, 1003520
    sent = tuple(max(factor, math.floor(v / factor + .5) * factor) for v in (width, height))
    if sent[0] * sent[1] > maximum:
        scale = math.sqrt(maximum / (width * height))
        sent = tuple(math.floor(v * scale / factor) * factor for v in (width, height))
    elif sent[0] * sent[1] < minimum:
        scale = math.sqrt(minimum / (width * height))
        sent = tuple(math.ceil(v * scale / factor) * factor for v in (width, height))
    if (any(not factor <= v <= MAX_IMAGE_DIMENSION for v in sent)
            or not minimum <= sent[0] * sent[1] <= maximum):
        raise GroundingError("grounding_invalid_response")
    return sent


@dataclass(frozen=True)
class GroundingPoint:
    """An unapproved point in original pixels, with both frame geometries."""

    x: int
    y: int
    model_family: str
    original_width: int
    original_height: int
    image_width: int
    image_height: int


def _validate_family(model_family: str) -> None:
    if model_family not in ("qwen3-vl", "holo1.5", "holo2"):
        raise ValueError("unsupported model family")


def _validate_size(width: int, height: int) -> None:
    if any(type(value) is not int or not 1 <= value <= 2**31 - 1 for value in (width, height)):
        raise ValueError("image dimensions must be positive PNG-sized integers")


def _png_size(image_png: bytes) -> Tuple[int, int]:
    # Read only the header; decoding/validating all pixel data is the caller's job.
    if (not isinstance(image_png, bytes) or len(image_png) < 33 or
            image_png[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"):
        raise ValueError("image must be PNG bytes with an IHDR header")
    width, height = struct.unpack("!II", image_png[16:24])
    _validate_size(width, height)
    return width, height


def build_request(*, model: str, model_family: str, image_png: bytes,
                  target: str) -> Dict[str, Any]:
    """Pure request builder; image bytes stay embedded, never loaded from a URL."""
    _validate_family(model_family)
    if not isinstance(model, str) or not model.strip():
        raise ValueError("model must be a nonempty local model name")
    if not isinstance(target, str) or not 1 <= len(target) <= 200 or not target.strip():
        raise ValueError("target must be a nonempty description")
    width, height = _png_size(image_png)
    if model_family == "holo1.5":
        if width % 28 or height % 28:
            raise ValueError("Holo1.5 PNG width and height must be multiples of 28; smart-resize first")
        prompt = (
            "Localize an element on the GUI image according to the provided target "
            "and output a click position. Output exactly one JSON object: "
            '{"action":"click_absolute","x":<number>,"y":<number>}. '
            f"Use absolute pixels of this {width} by {height} image: "
            f"0 <= x < {width}, 0 <= y < {height}. "
        )
    elif model_family == "holo2":
        prompt = (
            "Localize an element on the GUI image according to the provided target "
            "and output a click position.\n"
            "     * You must output a valid JSON following the format: "
            f"{_HOLO2_CLICK_SCHEMA}\n     Your target is:\n" + target
        )
    else:
        prompt = (
            "Localize the described UI element in the image. Output exactly one "
            'JSON object: {"point_2d": [x, y]}. '
            "Use coordinates normalized to 0-1000 on EACH axis, with x horizontal "
            "and y vertical. "
        )
    if model_family != "holo2":
        prompt += "No other keys, points, prose, or markdown. Your target is: " + target
    encoded = base64.b64encode(image_png).decode("ascii")
    body = {
        "model": model, "temperature": 0.0, "max_tokens": 256, "stream": False,
        "messages": [{"role": "user", "content": [
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + encoded}},
            {"type": "text", "text": prompt},
        ]}],
    }
    if model_family == "holo2":
        body["chat_template_kwargs"] = {"enable_thinking": False, "thinking": False}
    return body


def _unique_object(pairs: Any) -> Dict[str, Any]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise ValueError("nonfinite JSON constant")


def _load_json(text: str) -> Any:
    try:
        return json.loads(text, object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
    except (ValueError, RecursionError):
        # Do not include reply text or attach a decoder exception containing it.
        raise ValueError("invalid JSON response") from None


def parse_reply(raw_reply: str, *, model_family: str, original_width: int,
                original_height: int, image_width: int, image_height: int) -> GroundingPoint:
    """Pure strict parser; see module docstring for bounds and rounding rules."""
    _validate_family(model_family)
    _validate_size(original_width, original_height)
    _validate_size(image_width, image_height)
    if not isinstance(raw_reply, str):
        raise ValueError("reply must be text")
    text = raw_reply.strip()
    if model_family == "holo2":
        text = re.sub(r"\A<think>.*?</think>\s*", "", text, count=1, flags=re.DOTALL)
    if text.startswith("```"):
        fence = re.fullmatch(r"```(?:json)?[ \t]*\r?\n(.*?)\r?\n```", text, re.DOTALL)
        if fence is None:
            raise ValueError("reply must use exactly one bare or json code fence without prose")
        text = fence.group(1)
    point = _load_json(text)
    if model_family == "qwen3-vl":
        if isinstance(point, list) and len(point) == 1:
            point = point[0]
        if (not isinstance(point, dict) or "point_2d" not in point or
                set(point) - {"point_2d", "label"} or
                ("label" in point and not isinstance(point["label"], str))):
            raise ValueError("Qwen reply must contain one point_2d and an optional string label")
        coordinates = point["point_2d"]
        if not isinstance(coordinates, list) or len(coordinates) != 2:
            raise ValueError("point_2d must contain exactly two numbers")
        x, y = coordinates
    elif model_family == "holo2":
        if not isinstance(point, dict) or set(point) != {"x", "y"}:
            raise ValueError("Holo2 reply must contain exactly x and y")
        x, y = point["x"], point["y"]
    else:
        if not isinstance(point, dict) or set(point) != {"x", "y", "action"}:
            raise ValueError("reply must contain exactly one point with the required keys")
        if point["action"] != "click_absolute":
            raise ValueError("unexpected Holo action")
        x, y = point["x"], point["y"]
    space_width, space_height = (image_width, image_height) if model_family == "holo1.5" else (1000, 1000)
    for value, limit in ((x, space_width), (y, space_height)):
        if model_family == "holo2" and type(value) is not int:
            raise ValueError("Holo2 coordinates must be integers")
        if (type(value) not in (int, float) or not 0 <= value <= limit or
                (model_family == "holo1.5" and value == limit)):
            raise ValueError("point coordinates must be finite numbers within the model image")
    original_x = min(original_width - 1, math.floor(x / space_width * original_width + 0.5))
    original_y = min(original_height - 1, math.floor(y / space_height * original_height + 0.5))
    return GroundingPoint(original_x, original_y, model_family, original_width,
                          original_height, image_width, image_height)


def _loopback_endpoint(endpoint_url: str) -> str:
    if (not isinstance(endpoint_url, str) or not endpoint_url or
            any(ord(char) <= 32 or ord(char) >= 127 for char in endpoint_url)):
        raise ValueError("endpoint must be a loopback chat completions URL")
    try:
        parts = urlsplit(endpoint_url)
        port = parts.port
        hostname = parts.hostname
    except ValueError:
        raise ValueError("invalid endpoint URL") from None
    if (parts.scheme not in ("http", "https") or
            hostname not in ("127.0.0.1", "::1", "localhost") or
            parts.username is not None or parts.password is not None or
            parts.path != "/v1/chat/completions" or "?" in endpoint_url or "#" in endpoint_url or
            parts.netloc.endswith(":") or (port is not None and not 1 <= port <= 65535)):
        raise ValueError("endpoint must be a loopback /v1/chat/completions URL without credentials or query")
    # Pin localhost to IPv4 loopback, avoiding DNS/hosts-file redirection.
    host = "[::1]" if hostname == "::1" else "127.0.0.1"
    authority = host if port is None else f"{host}:{port}"
    return urlunsplit((parts.scheme, authority, parts.path, "", ""))


class _DeadlineReader(io.RawIOBase):
    def __init__(self, sock, budget):
        self.sock, self.budget = sock, budget

    def readable(self):
        return True

    def read(self, size=-1):
        if size < 0:
            raise ValueError("unbounded response reads are forbidden")
        chunks = []
        remaining = size
        while remaining:
            data = self.budget.io(self.sock, lambda: self.sock.recv(remaining))
            if not data:
                break
            chunks.append(data)
            remaining -= len(data)
        return b"".join(chunks)

    def readinto(self, buffer):
        data = self.budget.io(self.sock, lambda: self.sock.recv(len(buffer)))
        buffer[:len(data)] = data
        return len(data)


class _DeadlineSocket:
    """http.client adapter; the enclosing POST owns and closes the real socket."""

    def __init__(self, sock, budget):
        self.sock, self.budget = sock, budget

    def sendall(self, data):
        pending = memoryview(data)
        while pending:
            sent = self.budget.io(self.sock, lambda: self.sock.send(pending), writing=True)
            if sent == 0:
                raise OSError("connection closed")
            pending = pending[sent:]

    def makefile(self, mode):
        # Unbuffered reads prevent reading past the bounded response body. Every
        # header/body read checks the same deadline, including slow-drip replies.
        return _DeadlineReader(self.sock, self.budget)

    def close(self):
        # HTTPResponse can outlive HTTPConnection.close() (Connection: close).
        # _post's finally owns closure, including failures before response setup.
        pass


def _post(request: Request, budget: _Budget) -> bytes:
    """One direct numeric-loopback connection; no proxy, DNS, redirect or worker."""
    parts = urlsplit(request.full_url)
    host = parts.hostname
    port = parts.port or (443 if parts.scheme == "https" else 80)
    budget.remaining()
    sock = socket.socket(socket.AF_INET6 if host == "::1" else socket.AF_INET, socket.SOCK_STREAM)
    connection = None
    try:
        sock.setblocking(False)
        code = sock.connect_ex((host, port))
        if code not in (0, errno.EISCONN):
            if code not in (errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY,
                            10035, 10036, 10037):  # Winsock nonblocking connect.
                raise OSError("connection failed")
            budget.wait(sock, writing=True)
            if sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR):
                raise OSError("connection failed")
        budget.remaining()
        if parts.scheme == "https":
            context = ssl.create_default_context()
            budget.remaining()
            sock = context.wrap_socket(sock, server_hostname=host, do_handshake_on_connect=False)
            sock.setblocking(False)
            budget.io(sock, sock.do_handshake)
        connection = http.client.HTTPConnection(host, port)
        connection.sock = _DeadlineSocket(sock, budget)
        connection.request("POST", parts.path, body=request.data,
                           headers=dict(request.header_items(), Connection="close"))
        with connection.getresponse() as response:
            if response.status != 200:
                raise GroundingError("grounding_unavailable")
            body = response.read(_MAX_RESPONSE_BYTES + 1)
            budget.remaining()
            return body
    finally:
        if connection is not None:
            connection.close()
        sock.close()


def _reply_text(response: bytes) -> str:
    if not isinstance(response, bytes) or len(response) > _MAX_RESPONSE_BYTES:
        raise ValueError("invalid or oversized completion response")
    try:
        text = response.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("completion response must be UTF-8") from None
    envelope = _load_json(text)
    choices = envelope.get("choices") if isinstance(envelope, dict) else None
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise ValueError("completion must have exactly one choice")
    choice = choices[0]
    message = choice.get("message")
    if (choice.get("finish_reason") not in (None, "stop") or not isinstance(message, dict) or
            message.get("tool_calls") or message.get("function_call") or
            not isinstance(message.get("content"), str)):
        raise ValueError("completion must contain one complete text reply")
    return message["content"]


def ground_element(*, endpoint_url: str, timeout: float = 20.0, model: str, model_family: str,
                   image_png: bytes, target: str, original_width: int, original_height: int,
                   transport: Optional[Callable[[Request, float], bytes]] = None,
                   clock=time.monotonic, deadline=None, cancelled=None) -> GroundingPoint:
    """Make ONE HTTP POST and return an unapproved point; never send HID input.

    endpoint_url is the full /v1/chat/completions URL. A finite positive timeout
    is bounded to 30 seconds and defaults to 20. localhost is pinned to 127.0.0.1.
    HTTPS certificates must match the literal address. The trusted injectable
    transport accepts (Request, remaining_seconds), returns bytes, and must itself
    honor that deadline; late results are rejected. Default I/O is synchronous,
    cancellation-aware and deadline-bounded, with no retries, proxies or redirects.
    """
    endpoint = _loopback_endpoint(endpoint_url)
    try:
        valid_timeout = type(timeout) in (int, float) and math.isfinite(timeout) and 0 < timeout <= 30
    except OverflowError:
        valid_timeout = False
    if not valid_timeout:
        raise ValueError("timeout must be a finite positive number")
    budget = _Budget(timeout, clock, deadline, cancelled)
    budget.remaining()
    _validate_size(original_width, original_height)
    body = build_request(model=model, model_family=model_family, image_png=image_png, target=target)
    image_width, image_height = _png_size(image_png)
    request = Request(endpoint, data=json.dumps(body).encode("utf-8"), method="POST",
                      headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        remaining = budget.remaining()
        response = transport(request, remaining) if transport is not None else _post(request, budget)
        budget.remaining()
    except (GroundingError, GroundingCancelled):
        raise
    except TimeoutError:
        raise GroundingError("grounding_timeout") from None
    except Exception:
        raise GroundingError("grounding_unavailable") from None
    try:
        point = parse_reply(_reply_text(response), model_family=model_family,
                           original_width=original_width, original_height=original_height,
                           image_width=image_width, image_height=image_height)
        budget.remaining()
        return point
    except GroundingError:
        raise
    except ValueError:
        raise GroundingError("grounding_invalid_response") from None
