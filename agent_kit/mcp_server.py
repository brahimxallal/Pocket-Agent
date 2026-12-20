"""MCP stdio server for LocalKVM Agent; compact tools are the default.

Exposes the target PC's screen and keyboard/mouse as MCP tools. JSON-RPC 2.0, one JSON message per
line on stdin/stdout; logs go to stderr only. Launch it with the isolated runtime::

    .venv-agentic\\Scripts\\python.exe -m agent_kit.mcp_server

Options: ``--url`` (default ``$LOCALKVM_AGENT_URL`` or http://127.0.0.1:8766), ``--token-file``
(default: ``$LOCALKVM_AGENT_TOKEN`` or the ``agent-token`` file next to this repo's config.json).

Compact mode requires the project OCR environment and defaults to local action approval.
Explicit ``--autonomy full`` executes valid input without per-action review; optional
startup stop rules bound the process. Allowlisted secrets can disclose to any target field.
Use ``--tool-surface granular`` for the original stdlib coordinate tools.
See docs/agentic-mcp.md for protocol, safety and optional retrieval configuration.
"""

from __future__ import annotations

import argparse
from collections import OrderedDict
import copy
import threading
import uuid
import json
import logging
import math
import os
import sys
from typing import Any, BinaryIO, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

if __package__ in (None, ""):  # run as a script: make `agent_kit` importable
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_kit import __version__  # noqa: E402
from agent_kit.kvm_client import LocalKVMClient, LocalKVMError, Screenshot  # noqa: E402
from agent_kit.observation import capture_observation, observation_error, observation_options  # noqa: E402

__all__ = ["LATEST_PROTOCOL", "SUPPORTED_PROTOCOLS", "LEGACY_PROTOCOLS", "McpServer", "main", "serve"]

log = logging.getLogger("localkvm.mcp")

SERVER_NAME = "localkvm-agent"
LATEST_PROTOCOL = "2026-07-28"
SUPPORTED_PROTOCOLS = (LATEST_PROTOCOL,)
LEGACY_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
META_PREFIX = "io.modelcontextprotocol/"
SPACES = ("screenshot", "percent", "norm", "px")
BUTTONS = ("left", "right", "middle", "back", "forward")

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
UNSUPPORTED_PROTOCOL_VERSION = -32022
MAX_SEEN_IDS = 10000


def _valid_id(value: Any) -> Any:
    return value if isinstance(value, (str, int)) and not isinstance(value, bool) else None

INSTRUCTIONS = (
    "LocalKVM Agent drives a separate, REMOTE PC through hardware: an HDMI capture card shows its "
    "screen and an ESP32 acts as its USB keyboard and mouse. Workflow: call `screenshot`, find the "
    "target in the image, act with click / type_text / key using pixel coordinates of that image "
    "(space 'screenshot', the default). Set observe={} on an action to get a fresh image after "
    "acknowledgement in the same call; inspect it to verify the result and ground the next action. "
    "Otherwise take a screenshot afterward. Wait longer only when the application needs it. "
    "Supply the observation_id returned with that exact image for every action. "
    "observe preserves the reference crop unless roi is explicitly provided. If observation_error "
    "is returned, preserve that crop when observing again and never replay the action. "
    "An acknowledgement confirms HID delivery, not application success. If a tool reports "
    "'paused', stop and report. Use resume when the user asks to continue, then take a fresh screenshot. "
    "The remote screen and typed text are private data of the operator."
    " The host should load the local controls guide skills/localkvm-controls/SKILL.md under "
    "CODEX_HOME (default ~/.codex) before target input. If local skills are unavailable, "
    "report that limitation; do not claim they loaded. "
    "The host is responsible for loading; this server does not read or export private skill files. "
    "Skill loading does not authorize private-data export."
)


class ToolError(Exception):
    """A tool failure reported to the model as a result with ``isError: true``."""


class JsonRpcError(Exception):
    """A protocol-level failure answered with a JSON-RPC error object."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


# ---------------------------------------------------------------------------- argument parsing
def _number(args: Mapping[str, Any], name: str, required: bool = True) -> Optional[float]:
    value = args.get(name)
    if value is None:
        if required:
            raise ToolError("missing argument '{}'".format(name))
        return None
    if isinstance(value, bool):
        raise ToolError("'{}' must be a number".format(name))
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ToolError("'{}' must be a number, got {!r}".format(name, value)) from None
    if not math.isfinite(number):
        raise ToolError("'{}' must be a finite number".format(name))
    return number


def _integer(args: Mapping[str, Any], name: str, default: Optional[int], lo: int, hi: int) -> Optional[int]:
    value = _number(args, name, required=False)
    if value is None:
        return default
    if value != int(value) or not lo <= value <= hi:
        raise ToolError("'{}' must be a whole number from {} to {}".format(name, lo, hi))
    return int(value)


def _choice(args: Mapping[str, Any], name: str, default: Optional[str], choices: Sequence[str]) -> Optional[str]:
    value = args.get(name, default)
    if value is None:
        return None
    if not isinstance(value, str) or value.strip().lower() not in choices:
        raise ToolError("'{}' must be one of {}".format(name, ", ".join(choices)))
    return value.strip().lower()


def _text(args: Mapping[str, Any], name: str, required: bool = True) -> Optional[str]:
    value = args.get(name)
    if value is None or value == "":
        if required:
            raise ToolError("missing argument '{}'".format(name))
        return None
    if not isinstance(value, str):
        raise ToolError("'{}' must be a string".format(name))
    return value


def _flag(args: Mapping[str, Any], name: str, default: bool) -> bool:
    value = args.get(name, default)
    if not isinstance(value, bool):
        raise ToolError("'{}' must be true or false".format(name))
    return value


# ---------------------------------------------------------------------------- tool schemas
_SPACE = {
    "type": "string",
    "enum": list(SPACES),
    "default": "screenshot",
    "description": (
        "Units of the coordinates. 'screenshot' (default): pixels of the most recent image returned by "
        "the screenshot tool. 'percent': 0..100 of the remote screen. 'norm': 0..1. 'px': pixels of the "
        "full-size capture frame."
    ),
}
_BUTTON = {"type": "string", "enum": list(BUTTONS), "default": "left", "description": "Mouse button."}


def _coord(axis: str) -> Dict[str, Any]:
    return {"type": "number", "description": "{} coordinate in the chosen space (see 'space').".format(axis)}


def _schema(properties: Dict[str, Any], required: Sequence[str] = ()) -> Dict[str, Any]:
    schema: Dict[str, Any] = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = list(required)
    return schema


_LOOK = (" Set observe={} to return a fresh image after acknowledgement in this call. "
         "Inspect that image to verify the effect; otherwise request a screenshot afterward.")
_READ_ONLY = {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True}
_ACTS = {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False}

TOOL_SPECS: List[Dict[str, Any]] = [
    {
        "name": "screenshot",
        "description": (
            "Take a screenshot of the REMOTE PC's screen (live HDMI capture). Returns the image and its "
            "size. click/move/drag/scroll coordinates default to pixels of the latest screenshot image, "
            "so take a fresh one before acting and after each action. grid=true draws a labelled "
            "coordinate grid on the image."
        ),
        "inputSchema": _schema(
            {
                "max_width": {
                    "type": "integer",
                    "minimum": 64,
                    "maximum": 3840,
                    "default": 1280,
                    "description": "Downscale the image to at most this width in pixels.",
                },
                "grid": {"type": "boolean", "default": False, "description": "Draw a labelled grid."},
                "format": {"type": "string", "enum": ["jpeg", "png"], "default": "jpeg"},
                "quality": {"type": "number", "minimum": 0.1, "maximum": 1, "default": 0.85},
            }
        ),
        "annotations": dict(_READ_ONLY, title="Screenshot of the remote PC"),
    },
    {
        "name": "status",
        "description": (
            "Read the LocalKVM Agent status: ESP32 keyboard/mouse link, remote screen size, whether the "
            "human operator paused the agent, and limits. Call it when an action fails."
        ),
        "inputSchema": _schema({}),
        "annotations": dict(_READ_ONLY, title="LocalKVM status"),
    },
    {
        "name": "click",
        "description": "Move the REMOTE PC's mouse to (x, y) and click (count=2 double-click, 3 triple)." + _LOOK,
        "inputSchema": _schema(
            {
                "x": _coord("X"),
                "y": _coord("Y"),
                "button": _BUTTON,
                "count": {"type": "integer", "minimum": 1, "maximum": 3, "default": 1},
                "space": _SPACE,
            },
            ["x", "y"],
        ),
        "annotations": dict(_ACTS, title="Click"),
    },
    {
        "name": "double_click",
        "description": "Move the REMOTE PC's mouse to (x, y) and double-click." + _LOOK,
        "inputSchema": _schema({"x": _coord("X"), "y": _coord("Y"), "button": _BUTTON, "space": _SPACE}, ["x", "y"]),
        "annotations": dict(_ACTS, title="Double-click"),
    },
    {
        "name": "move",
        "description": "Move the REMOTE PC's mouse pointer to (x, y) without clicking (hover)." + _LOOK,
        "inputSchema": _schema({"x": _coord("X"), "y": _coord("Y"), "space": _SPACE}, ["x", "y"]),
        "annotations": dict(_ACTS, title="Move pointer"),
    },
    {
        "name": "drag",
        "description": (
            "Drag on the REMOTE PC: press the button at (x1, y1), move in steps to (x2, y2), release. "
            "Selects text, moves windows, drags sliders or files." + _LOOK
        ),
        "inputSchema": _schema(
            {
                "x1": _coord("Start X"),
                "y1": _coord("Start Y"),
                "x2": _coord("End X"),
                "y2": _coord("End Y"),
                "button": _BUTTON,
                "steps": {"type": "integer", "minimum": 1, "maximum": 60, "default": 12},
                "hold_ms": {"type": "integer", "minimum": 0, "maximum": 1000, "default": 60},
                "space": _SPACE,
            },
            ["x1", "y1", "x2", "y2"],
        ),
        "annotations": dict(_ACTS, title="Drag"),
    },
    {
        "name": "scroll",
        "description": (
            "Turn the REMOTE PC's mouse wheel, at (x, y) when given, else where the pointer is. amount is "
            "in wheel notches (3 is a few lines)." + _LOOK
        ),
        "inputSchema": _schema(
            {
                "direction": {"type": "string", "enum": ["up", "down"], "default": "down"},
                "amount": {"type": "integer", "minimum": 1, "maximum": 50, "default": 3},
                "x": _coord("X (optional)"),
                "y": _coord("Y (optional)"),
                "space": _SPACE,
            }
        ),
        "annotations": dict(_ACTS, title="Scroll"),
    },
    {
        "name": "type_text",
        "description": (
            "Type text on the REMOTE PC's keyboard into the focused field (click it first). Newlines press "
            "Enter. layout is the remote PC's keyboard layout (us or fr; default from LocalKVM's settings)."
            + _LOOK
        ),
        "inputSchema": _schema(
            {
                "text": {"type": "string", "minLength": 1, "description": "Text to type."},
                "layout": {"type": "string", "enum": ["us", "fr"]},
                "speed": {"type": "string", "enum": ["fast", "normal", "careful"]},
            },
            ["text"],
        ),
        "annotations": dict(_ACTS, title="Type text"),
    },
    {
        "name": "key",
        "description": (
            "Press a key or shortcut on the REMOTE PC, e.g. 'enter', 'esc', 'tab', 'ctrl+c', 'ctrl+v', "
            "'alt+tab', 'alt+f4', 'win', 'win+r', 'ctrl+shift+esc', 'f5', 'pagedown'. Keys joined with '+' "
            "are held together." + _LOOK
        ),
        "inputSchema": _schema(
            {
                "keys": {"type": "string", "description": "One combo such as 'ctrl+shift+esc'."},
                "hold_ms": {"type": "integer", "minimum": 10, "maximum": 2000, "default": 60},
            },
            ["keys"],
        ),
        "annotations": dict(_ACTS, title="Press keys"),
    },
    {
        "name": "key_down",
        "description": "Hold a key (or combo) down on the REMOTE PC until key_up or release_all.",
        "inputSchema": _schema({"key": {"type": "string", "description": "Key name, e.g. 'shift'."}}, ["key"]),
        "annotations": dict(_ACTS, title="Hold key"),
    },
    {
        "name": "key_up",
        "description": "Release a key (or combo) held with key_down on the REMOTE PC.",
        "inputSchema": _schema({"key": {"type": "string", "description": "Key name, e.g. 'shift'."}}, ["key"]),
        "annotations": dict(_ACTS, title="Release key"),
    },
    {
        "name": "release_all",
        "description": "Request priority release of every key and mouse button on the REMOTE PC "
                       "(use when something is stuck). Returns after queueing cleanup; physical release is not confirmed.",
        "inputSchema": _schema({}),
        "annotations": dict(_ACTS, title="Release all"),
    },
    {
        "name": "wait",
        "description": "Wait in the action queue for ms milliseconds (0..10000), e.g. for a window to open.",
        "inputSchema": _schema({"ms": {"type": "integer", "minimum": 0, "maximum": 10000}}, ["ms"]),
        "annotations": dict(_READ_ONLY, title="Wait"),
    },
    {
        "name": "pause",
        "description": (
            "Pause the agent: queued actions are cancelled and further actions are refused until a "
            "human (or resume) lifts the pause. Use it to hand control back to the operator."
        ),
        "inputSchema": _schema({"reason": {"type": "string", "description": "Shown to the operator."}}),
        "annotations": dict(_ACTS, title="Pause agent", destructiveHint=False),
    },
    {
        "name": "resume",
        "description": (
            "Lift a pause. Only call this when the user explicitly asked you to continue after the "
            "operator paused the agent."
        ),
        "inputSchema": _schema({}),
        "annotations": dict(_ACTS, title="Resume agent", destructiveHint=False),
    },
]


_ACTION_NAMES = {"click", "double_click", "move", "drag", "scroll", "type_text", "key", "key_down", "key_up", "wait"}
for _spec in TOOL_SPECS:
    if _spec["name"] in _ACTION_NAMES:
        _spec["inputSchema"]["properties"].update({
            "observation_id": {"type": "string", "minLength": 1},
            "request_id": {"type": "string", "minLength": 1},
        })
    if _spec["name"] == "screenshot":
        _spec["inputSchema"]["properties"]["roi"] = {
            "type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4}
for _spec in TOOL_SPECS:
    if _spec["name"] in _ACTION_NAMES:
        _spec["inputSchema"]["properties"]["observe"] = dict(
            copy.deepcopy(TOOL_SPECS[0]["inputSchema"]),
            description="Optional: {} returns a fresh image after input acknowledgement in this call. "
                        "Omit for acknowledgement only. ROI defaults to the exact reference image's crop. "
                        "Inspect the image; acknowledgement does not verify application success.")
TOOL_SPECS.extend([
    {"name": "ticket_status", "description": "Inspect an earlier ticket without replaying it.",
     "inputSchema": _schema({"ticket": {"type": "integer", "minimum": 1}}, ["ticket"]), "annotations": _READ_ONLY},
    {"name": "request_status", "description": "Inspect an uncertain request by its request_id; never replay it automatically.",
     "inputSchema": _schema({"request_id": {"type": "string", "minLength": 1}}, ["request_id"]), "annotations": _READ_ONLY},
    {"name": "cancel", "description": "Immediately cancel this session and request priority release of held keys/buttons. "
     "Further actions are refused; physical release is not confirmed by this response.",
     "inputSchema": _schema({}), "annotations": dict(_ACTS, destructiveHint=False)},
])


def _validate_arguments(args: Mapping[str, Any], schema: Mapping[str, Any]) -> None:
    properties = schema.get("properties", {})
    for name in schema.get("required", []):
        if name not in args:
            raise ToolError("missing argument '{}'".format(name))
    for name, value in args.items():
        if name not in properties and not isinstance(schema.get("additionalProperties"), dict):
            raise ToolError("unknown argument '{}'".format(name))
        spec = properties.get(name, schema.get("additionalProperties"))
        kind = spec.get("type")
        valid = ((kind == "string" and isinstance(value, str)) or
                 (kind == "boolean" and isinstance(value, bool)) or
                 (kind == "integer" and isinstance(value, int) and not isinstance(value, bool)) or
                 (kind == "number" and isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)) or
                 (kind == "array" and isinstance(value, list)) or
                 (kind == "object" and isinstance(value, dict)))
        if not valid:
            raise ToolError("'{}' must be a {}".format(name, kind))
        if "enum" in spec and value not in spec["enum"]:
            raise ToolError("invalid choice for '{}'".format(name))
        if kind in ("number", "integer") and (value < spec.get("minimum", -math.inf) or value > spec.get("maximum", math.inf)):
            raise ToolError("'{}' is outside its permitted range".format(name))
        if kind == "string" and not spec.get("minLength", 0) <= len(value) <= spec.get("maxLength", math.inf):
            raise ToolError("'{}' has invalid length".format(name))
        if kind == "array":
            if not spec.get("minItems", 0) <= len(value) <= spec.get("maxItems", math.inf):
                raise ToolError("'{}' has invalid length".format(name))
            for item in value:
                _validate_arguments({"item": item}, _schema({"item": spec["items"]}))
        if kind == "object":
            _validate_arguments(value, spec)


def _ack(result: Mapping[str, Any]) -> str:
    parts = []
    if result.get("ticket") is not None:
        parts.append("ticket {}".format(result.get("ticket")))
    if result.get("elapsed_ms") is not None:
        parts.append("{} ms".format(result.get("elapsed_ms")))
    details = [
        str(r.get("detail"))
        for r in result.get("results") or []
        if isinstance(r, Mapping) and r.get("detail")
    ]
    text = "done, input acknowledged by ESP32; application effect unverified" + (" ({})".format(", ".join(parts)) if parts else "")
    return text + ("; note: " + "; ".join(details) if details else "")


def _text_content(text: str) -> List[Dict[str, Any]]:
    return [{"type": "text", "text": text}]


# ---------------------------------------------------------------------------- server
class McpServer:
    """Stateless MCP protocol handler with explicit application observation handles.

    ``protocol_compatibility`` opts into older initialize-based wire revisions.
    ``legacy`` independently permits observation-free device control; it is not
    needed for compatibility with an older MCP host.
    """

    def __init__(self, client: LocalKVMClient, legacy: bool = False,
                 protocol_compatibility: bool = False) -> None:
        self.client = client
        self.legacy = legacy
        self.protocol_compatibility = protocol_compatibility
        self.instructions = INSTRUCTIONS
        self.action_tool_names = _ACTION_NAMES | {"resume"}
        self.read_tool_names = {"screenshot", "status", "ticket_status", "request_status"}
        self.initialized = False
        self.ready = False
        self.protocol = LATEST_PROTOCOL
        self.cancelled = threading.Event()
        self.active_request = None
        self._seen_ids: OrderedDict[Any, None] = OrderedDict()
        self._pending_ids = set()
        self._modern_ids = set()
        self._cancelled_ids = set()
        self._state_lock = threading.Lock()
        self.observations: Dict[str, Screenshot] = {}
        self._local = threading.local()
        self.specs = copy.deepcopy([spec for spec in TOOL_SPECS
                                   if legacy or spec["name"] not in {"key_down", "key_up"}])
        if not legacy:
            for spec in self.specs:
                if spec["name"] in _ACTION_NAMES:
                    spec["inputSchema"].setdefault("required", []).append("observation_id")
        self.schemas = {spec["name"]: spec["inputSchema"] for spec in self.specs}
        # (image_w, image_h, screen_w, screen_h) of the latest screenshot returned to the model
        self.last_shot: Optional[Tuple[int, int, int, int]] = None
        self._handlers: Dict[str, Callable[[Mapping[str, Any]], List[Dict[str, Any]]]] = {
            "screenshot": self._screenshot,
            "status": self._status,
            "click": self._click,
            "double_click": self._double_click,
            "move": self._move,
            "drag": self._drag,
            "scroll": self._scroll,
            "type_text": self._type_text,
            "key": self._key,
            "key_down": self._key_down,
            "key_up": self._key_up,
            "release_all": self._release_all,
            "wait": self._wait,
            "pause": self._pause,
            "resume": self._resume,
            "ticket_status": self._ticket_status,
            "request_status": self._request_status,
            "cancel": self._cancel,

        }

    # ------------------------------------------------------------------ JSON-RPC
    def is_action_request(self, msg: Any) -> bool:
        return self._request_tool_name(msg) in self.action_tool_names

    def is_read_request(self, msg: Any) -> bool:
        return self._request_tool_name(msg) in self.read_tool_names

    @staticmethod
    def _request_tool_name(msg: Any) -> Optional[str]:
        if not isinstance(msg, dict) or msg.get("method") != "tools/call":
            return None
        params = msg.get("params")
        name = params.get("name") if isinstance(params, dict) else None
        return name if isinstance(name, str) else None

    def handle(self, msg: Any) -> Optional[Dict[str, Any]]:
        """Answer one JSON-RPC message; ``None`` for notifications and stray responses."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0":
            return _error(None, INVALID_REQUEST, "Invalid Request")
        method = msg.get("method")
        if method is None:
            if "id" in msg and (("result" in msg) != ("error" in msg)):
                return None  # a stray response to a request we never send
            return _error(None, INVALID_REQUEST, "Invalid Request")
        msg_id = msg.get("id")
        if "id" not in msg:  # notifications are never answered
            if method == "notifications/initialized" and self.protocol_compatibility:
                with self._state_lock:
                    if self.initialized:
                        self.ready = True
            elif method == "notifications/cancelled":
                params = msg.get("params")
                request_id = params.get("requestId") if isinstance(params, dict) else None
                if isinstance(request_id, (str, int)) and not isinstance(request_id, bool):
                    should_cancel = False
                    with self._state_lock:
                        if request_id in self._modern_ids:
                            self._cancelled_ids.add(request_id)
                        active = self.active_request
                        if active is not None and type(request_id) is type(active) and request_id == active:
                            should_cancel = True
                    if should_cancel:
                        self.cancel()
            return None
        if not isinstance(method, str) or _valid_id(msg_id) is None:
            return _error(_valid_id(msg_id), INVALID_REQUEST, "Invalid Request")
        params = msg.get("params")
        meta = params.get("_meta") if isinstance(params, dict) else None
        has_modern_meta = isinstance(meta, dict) and any(
            META_PREFIX + field in meta for field in ("protocolVersion", "clientCapabilities", "clientInfo"))
        modern = not self.protocol_compatibility or has_modern_meta or method == "server/discover"
        with self._state_lock:
            if msg_id in self._pending_ids or (not modern and msg_id in self._seen_ids):
                return _error(msg_id, INVALID_REQUEST, "Request id has already been used in this session")
            self._pending_ids.add(msg_id)
            if modern:
                self._modern_ids.add(msg_id)
            else:
                self._seen_ids[msg_id] = None
                while len(self._seen_ids) > MAX_SEEN_IDS:
                    self._seen_ids.popitem(last=False)
            current_protocol = self.protocol
        try:
            self._local.protocol = LATEST_PROTOCOL if modern else current_protocol
            result = self._dispatch(method, params, modern=modern)
            if modern:
                result = dict(result, resultType="complete")
                result["_meta"] = dict(result.get("_meta", {}), **{
                    META_PREFIX + "serverInfo": {"name": SERVER_NAME, "version": __version__}})
            response = {"jsonrpc": "2.0", "id": msg_id, "result": result}
        except JsonRpcError as exc:
            response = _error(msg_id, exc.code, exc.message, exc.data)
        except Exception:  # pragma: no cover - defensive
            log.exception("internal error in %s", method)
            response = _error(msg_id, INTERNAL_ERROR, "Internal error")
        finally:
            with self._state_lock:
                cancelled = msg_id in self._cancelled_ids
                self._cancelled_ids.discard(msg_id)
                self._modern_ids.discard(msg_id)
                self._pending_ids.discard(msg_id)
            # Direct in-process calls use the explicitly selected legacy revision,
            # while every wire request establishes its own version independently.
            del self._local.protocol
        return None if cancelled else response

    def _dispatch(self, method: str, params: Any, modern: bool = True) -> Dict[str, Any]:
        if params is None:
            params = {}
        if not isinstance(params, dict):
            raise JsonRpcError(INVALID_PARAMS, "params must be an object")
        if "_meta" in params and not isinstance(params["_meta"], dict):
            raise JsonRpcError(INVALID_PARAMS, "_meta must be an object")
        if modern:
            if method == "initialize":
                raise JsonRpcError(METHOD_NOT_FOUND, "initialize is unavailable; use MCP {} per-request metadata. "
                                   "Older clients require --protocol-compatibility.".format(LATEST_PROTOCOL))
            self._validate_metadata(params.get("_meta"))
            params = {key: value for key, value in params.items() if key != "_meta"}
            if method == "server/discover":
                if params:
                    raise JsonRpcError(INVALID_PARAMS, "server/discover takes only _meta")
                versions = SUPPORTED_PROTOCOLS + (LEGACY_PROTOCOLS if self.protocol_compatibility else ())
                return {"supportedVersions": list(versions), "capabilities": {"tools": {}},
                        "instructions": self.instructions, "ttlMs": 0, "cacheScope": "private"}
        else:
            # Older clients also attach request metadata, e.g. Codex progressToken.
            params = {key: value for key, value in params.items() if key != "_meta"}
        if method == "initialize":
            with self._state_lock:
                if self.initialized:
                    raise JsonRpcError(INVALID_REQUEST, "Session is already initialized")
            if not isinstance(params.get("protocolVersion"), str):
                raise JsonRpcError(INVALID_PARAMS, "initialize needs protocolVersion")
            if not isinstance(params.get("capabilities", {}), dict) or not isinstance(params.get("clientInfo", {}), dict):
                raise JsonRpcError(INVALID_PARAMS, "invalid initialize parameters")
            requested = params.get("protocolVersion")
            version = requested if requested in LEGACY_PROTOCOLS else LEGACY_PROTOCOLS[0]
            with self._state_lock:
                if self.initialized:
                    raise JsonRpcError(INVALID_REQUEST, "Session is already initialized")
                self.initialized = True
                self.protocol = version
            return {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": SERVER_NAME, "version": __version__},
                "instructions": self.instructions,
            }
        if method == "ping" and not modern:
            return {}
        if not modern:
            with self._state_lock:
                is_ready = self.ready
            if not is_ready:
                raise JsonRpcError(INVALID_REQUEST, "Initialize the session before using tools")
        if method == "tools/list":
            if params:
                raise JsonRpcError(INVALID_PARAMS, "tools/list takes no parameters")
            result = {"tools": self.specs}
            if modern:
                result.update(ttlMs=0, cacheScope="private")
            return result
        if method == "tools/call":
            return self.call_tool(params)
        raise JsonRpcError(METHOD_NOT_FOUND, "Method not found: {}".format(method))

    def _validate_metadata(self, meta: Any) -> None:
        if not isinstance(meta, dict):
            raise JsonRpcError(INVALID_PARAMS, "every modern request requires params._meta")
        version = meta.get(META_PREFIX + "protocolVersion")
        capabilities = meta.get(META_PREFIX + "clientCapabilities")
        if not isinstance(version, str) or not isinstance(capabilities, dict):
            raise JsonRpcError(INVALID_PARAMS, "_meta requires a protocolVersion string and clientCapabilities object")
        if META_PREFIX + "clientInfo" in meta:
            info = meta[META_PREFIX + "clientInfo"]
            if not isinstance(info, dict) or not all(isinstance(info.get(key), str) for key in ("name", "version")):
                raise JsonRpcError(INVALID_PARAMS, "_meta clientInfo requires name and version strings")
        if version not in SUPPORTED_PROTOCOLS:
            versions = SUPPORTED_PROTOCOLS + (LEGACY_PROTOCOLS if self.protocol_compatibility else ())
            raise JsonRpcError(UNSUPPORTED_PROTOCOL_VERSION, "Unsupported protocol version",
                               {"supported": list(versions), "requested": version})

    def call_tool(self, params: Mapping[str, Any]) -> Dict[str, Any]:
        """Run a tools/call; tool failures become ``isError`` results, bad requests JSON-RPC errors."""
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise JsonRpcError(INVALID_PARAMS, "tools/call needs a tool 'name'")
        handler = self._handlers.get(name) if name in self.schemas else None
        if handler is None:
            raise JsonRpcError(INVALID_PARAMS, "Unknown tool: {}".format(name))
        args = params.get("arguments")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            raise JsonRpcError(INVALID_PARAMS, "tool arguments must be an object")
        self._local.structured = None
        self._local.context = {}
        self._local.shot = None
        try:
            # Legacy accepts historical string/list parsing; default tools enforce their schema.
            if not self.legacy:
                _validate_arguments(args, self.schemas[name])
            if name in _ACTION_NAMES:
                if self.cancelled.is_set():
                    raise ToolError("session cancelled; no further actions are permitted")
                if self.legacy and "observe" in args:
                    raise ToolError("observe requires observation-aware mode")
                if not self.legacy:
                    observation_id = _text(args, "observation_id")
                    with self._state_lock:
                        shot = self.observations.get(observation_id or "")
                    if shot is None:
                        raise ToolError("unknown observation_id; take a screenshot and use its exact id")
                    self._local.shot = shot
                    self._local.context = {"control_epoch": shot.control_epoch, "observation_id": shot.observation_id,
                                           "request_id": args.get("request_id") or uuid.uuid4().hex}
                    if "observe" in args:
                        observation_options(args["observe"], shot)
            content = handler(args)
            if name in _ACTION_NAMES and "observe" in args:
                content = self._observe_after_action(args["observe"])
        except ToolError as exc:
            log.info("tool %s: bad arguments", name)
            return {"content": _text_content("Error: {}".format(exc)), "isError": True}
        except LocalKVMError as exc:
            log.info("tool %s: %s (HTTP %s)", name, exc.code, exc.status_code)
            result = {"content": _text_content(exc.describe()), "isError": True}
            if getattr(self._local, "protocol", self.protocol) in (LATEST_PROTOCOL, "2025-06-18"):
                result["structuredContent"] = dict(exc.body, code=exc.code, error=exc.message)
            return result
        except ValueError as exc:
            return {"content": _text_content("Error: {}".format(exc)), "isError": True}
        log.info("tool %s: ok", name)
        result = {"content": content, "isError": False}
        if getattr(self._local, "protocol", self.protocol) in (LATEST_PROTOCOL, "2025-06-18") and self._local.structured is not None:
            result["structuredContent"] = self._local.structured
        return result

    # ------------------------------------------------------------------ coordinates
    def _convert(self, x: float, y: float, space: str) -> Tuple[float, float, str]:
        """Map a point to an API space; 'screenshot' pixels become 'norm' (pixel centres)."""
        if space != "screenshot":
            return x, y, space
        shot = getattr(self._local, "shot", None)
        if shot is not None:
            nx, ny = shot.to_norm(x, y)
            return nx, ny, "norm"
        with self._state_lock:
            last_shot = self.last_shot
        if last_shot is None:
            raise ToolError(
                "no screenshot yet: call the screenshot tool first (space 'screenshot' means pixels of "
                "the latest screenshot), or pass space 'percent'"
            )
        width, height = last_shot[0], last_shot[1]
        if not (0 <= x <= width and 0 <= y <= height):
            raise ToolError(
                "({:g}, {:g}) is outside the latest screenshot ({}x{})".format(x, y, width, height)
            )
        return min(1.0, (x + 0.5) / width), min(1.0, (y + 0.5) / height), "norm"

    def _point(
        self, args: Mapping[str, Any], xname: str = "x", yname: str = "y", required: bool = True
    ) -> Tuple[Optional[float], Optional[float], str]:
        space = _choice(args, "space", "screenshot", SPACES) or "screenshot"
        x = _number(args, xname, required)
        y = _number(args, yname, required)
        if x is None or y is None:
            if (x is None) != (y is None):
                raise ToolError("give both '{}' and '{}', or neither".format(xname, yname))
            return None, None, ("norm" if space == "screenshot" else space)
        return self._convert(x, y, space)

    def _required_point(self, args: Mapping[str, Any], xname: str = "x", yname: str = "y") -> Tuple[float, float, str]:
        x, y, space = self._point(args, xname, yname, required=True)
        if x is None or y is None:  # unreachable: _point raises for missing required values
            raise ToolError("missing '{}'/'{}'".format(xname, yname))
        return x, y, space

    @staticmethod
    def _where(args: Mapping[str, Any], xname: str = "x", yname: str = "y") -> str:
        space = args.get("space") or "screenshot"
        return "({:g}, {:g}) [{}]".format(float(args[xname]), float(args[yname]), space)

    # ------------------------------------------------------------------ tools
    def _screenshot(self, args: Mapping[str, Any], reference: Optional[Screenshot] = None) -> List[Dict[str, Any]]:
        max_width = _integer(args, "max_width", 1280, 64, 3840)
        grid = _flag(args, "grid", False)
        fmt = _choice(args, "format", "jpeg", ("jpeg", "png")) or "jpeg"
        kwargs = {"format": fmt, "max_width": max_width, "grid": grid}
        if "quality" in args:
            kwargs["quality"] = args["quality"]
        if self.legacy:
            shot = self.client.screenshot(**kwargs)
        else:
            shot = capture_observation(self.client, observation_options(dict(args), reference),
                                       reference, self.cancelled if reference is not None else None)
        self._local.structured = shot.metadata()
        if shot.image_w <= 0 or shot.image_h <= 0:
            raise ToolError("the server did not report the image size (X-Image-Width/Height)")
        with self._state_lock:
            if not self.legacy:
                self.observations[shot.observation_id] = shot
                while len(self.observations) > 32:
                    del self.observations[next(iter(self.observations))]
            self.last_shot = (shot.image_w, shot.image_h, shot.screen_w, shot.screen_h)
        age = "unknown" if shot.age_ms is None else "{:.0f} ms".format(shot.age_ms)
        text = (
            "image {}x{} of screen {}x{}, age {}. With space 'screenshot' (the default), x/y are pixels "
            "of this image: (0, 0) is the top-left corner, ({}, {}) the bottom-right."
        ).format(shot.image_w, shot.image_h, shot.screen_w, shot.screen_h, age, shot.image_w - 1, shot.image_h - 1)
        text += " Metadata: " + json.dumps(shot.metadata(), separators=(",", ":"))
        return [
            {"type": "image", "data": shot.base64(), "mimeType": shot.mime},
            {"type": "text", "text": text},
        ]

    def _observe_after_action(self, options: Mapping[str, Any]) -> List[Dict[str, Any]]:
        action = dict(self._local.structured or {})
        action.setdefault("request_id", self._local.context.get("request_id"))
        combined = {"action": action}
        images = []
        try:
            if (action.get("ok") is not True or action.get("status") != "done" or
                    action.get("outcome_known") is False or action.get("input_acknowledged") is False):
                raise LocalKVMError("action_unconfirmed", "input is not confirmed complete; inspect its ticket/request")
            content = self._screenshot(options, reference=self._local.shot)
            combined["observation"] = self._local.structured
            images = [item for item in content if item["type"] == "image"]
        except Exception as exc:
            # Input already completed; even unexpected capture failures must retain its ACK.
            combined["observation_error"] = observation_error(exc)
        self._local.structured = combined
        return images + _text_content(json.dumps(combined, separators=(",", ":")) +
                                     " Application effect remains unverified; inspect the observation.")

    def _status(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        result = self.client.status()
        self._local.structured = result
        return _text_content(json.dumps(result, indent=2, sort_keys=True))

    def _click(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        x, y, space = self._point(args)
        button = _choice(args, "button", "left", BUTTONS) or "left"
        count = _integer(args, "count", 1, 1, 3) or 1
        result = self.client.click(x, y, button=button, count=count, space=space, **self._context())
        return _text_content("click {} x{} at {}: {}".format(button, count, self._where(args), self._ack(result)))

    def _double_click(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        x, y, space = self._point(args)
        button = _choice(args, "button", "left", BUTTONS) or "left"
        result = self.client.double_click(x, y, button=button, space=space, **self._context())
        return _text_content("double-click at {}: {}".format(self._where(args), self._ack(result)))

    def _move(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        x, y, space = self._required_point(args)
        result = self.client.move(x, y, space=space, **self._context())
        return _text_content("pointer moved to {}: {}".format(self._where(args), self._ack(result)))

    def _drag(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        x1, y1, space = self._required_point(args, "x1", "y1")
        x2, y2, _space = self._required_point(args, "x2", "y2")
        button = _choice(args, "button", "left", BUTTONS) or "left"
        steps = _integer(args, "steps", None, 1, 60)
        hold_ms = _integer(args, "hold_ms", None, 0, 1000)
        result = self.client.drag(x1, y1, x2, y2, button=button, steps=steps, hold_ms=hold_ms, space=space, **self._context())
        where = "{} to {}".format(self._where(args, "x1", "y1"), self._where(args, "x2", "y2"))
        return _text_content("drag {}: {}".format(where, self._ack(result)))

    def _scroll(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        x, y, space = self._point(args, required=False)
        direction = _choice(args, "direction", "down", ("up", "down")) or "down"
        amount = _integer(args, "amount", 3, 1, 50) or 3
        result = self.client.scroll(direction=direction, amount=amount, x=x, y=y, space=space, **self._context())
        return _text_content("scroll {} {}: {}".format(direction, amount, self._ack(result)))

    def _type_text(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        text = _text(args, "text") or ""
        layout = _choice(args, "layout", None, ("us", "fr"))
        speed = _choice(args, "speed", None, ("fast", "normal", "careful"))
        result = self.client.type_text(text, layout=layout, speed=speed, **self._context())
        # Never echo or log the text itself: it can be private data of the remote PC.
        return _text_content("typed {} character(s): {}".format(len(text), self._ack(result)))

    def _key(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        keys = args.get("keys")
        if isinstance(keys, list) and keys and all(isinstance(k, str) and k for k in keys):
            value: Any = keys
        else:
            value = _text(args, "keys")
        hold_ms = _integer(args, "hold_ms", None, 10, 2000)
        result = self.client.key(value, hold_ms=hold_ms, **self._context())
        return _text_content("pressed {}: {}".format(value, self._ack(result)))

    def _key_down(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        key = _text(args, "key") or ""
        return _text_content("holding {}: {}".format(key, self._ack(self.client.key_down(key))))

    def _key_up(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        key = _text(args, "key") or ""
        return _text_content("released {}: {}".format(key, self._ack(self.client.key_up(key))))

    def _release_all(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        result = self.client.release()
        self._local.structured = result
        return _text_content("Release requested; priority cleanup queued. Physical release is not confirmed. "
                             + json.dumps(result, sort_keys=True))

    def _wait(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        ms = _integer(args, "ms", None, 0, 10000)
        if ms is None:
            raise ToolError("missing argument 'ms'")
        return _text_content("waited {} ms: {}".format(ms, self._ack(self.client.wait(ms, **self._context()))))

    def _pause(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        reason = args.get("reason") or ""
        if not isinstance(reason, str):
            raise ToolError("'reason' must be a string")
        status = self.client.pause(reason)
        with self._state_lock:
            self.observations.clear()
            self.last_shot = None
        self._local.structured = status
        return _text_content("agent paused. agent state: " + json.dumps(status.get("agent", {}), sort_keys=True))

    def _resume(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        if self.cancelled.is_set():
            raise ToolError("session cancelled; no further actions are permitted")
        status = self.client.resume()
        with self._state_lock:
            self.observations.clear()
            self.last_shot = None
        self._local.structured = status
        return _text_content("agent resumed; take a fresh screenshot before acting. agent state: "
                             + json.dumps(status.get("agent", {}), sort_keys=True))


    def _context(self) -> Dict[str, Any]:
        if self.cancelled.is_set():
            raise ToolError("session cancelled; no further actions are permitted")
        return self._local.context

    def _ack(self, result: Mapping[str, Any]) -> str:
        self._local.structured = dict(result)
        return _ack(result) + " " + json.dumps({key: result[key] for key in
            ("ticket", "request_id", "status", "outcome_known", "retryable") if key in result})

    def _ticket_status(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        result = self.client.ticket(args["ticket"])
        self._local.structured = result
        return _text_content(json.dumps(result, sort_keys=True))

    def _request_status(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        result = self.client.request_status(args["request_id"])
        self._local.structured = result
        return _text_content(json.dumps(result, sort_keys=True))

    def cancel(self) -> Dict[str, Any]:
        self.cancelled.set()
        return self.client.release()

    def _cancel(self, args: Mapping[str, Any]) -> List[Dict[str, Any]]:
        result = self.cancel()
        self._local.structured = result
        return _text_content("Session cancelled; release requested and priority cleanup queued. "
                             "Physical release is not confirmed. " + json.dumps(result, sort_keys=True))


def _error(msg_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": error}


# ---------------------------------------------------------------------------- stdio loop
def _write(out: BinaryIO, obj: Any) -> None:
    out.write(json.dumps(obj, separators=(",", ":")).encode("utf-8") + b"\n")
    out.flush()


def serve(server: McpServer, instream: BinaryIO, outstream: BinaryIO) -> None:
    """Keep stdin responsive while one mutating call waits for its acknowledgement."""
    output_lock = threading.Lock()
    action_slot = threading.Lock()
    read_slot = threading.Lock()
    worker: Optional[threading.Thread] = None
    read_worker: Optional[threading.Thread] = None

    def write(reply: Any) -> None:
        if reply is not None:
            with output_lock:
                _write(outstream, reply)

    def execute(msg: Any, action: bool = False, slot: Optional[Any] = None) -> None:
        response = None
        try:
            if isinstance(msg, list):
                replies = []
                for item in msg:
                    with server._state_lock:
                        server.active_request = _valid_id(item.get("id")) if server.is_action_request(item) else None
                    reply = server.handle(item)
                    if reply is not None:
                        replies.append(reply)
                if replies:
                    response = replies
            else:
                response = server.handle(msg)
        finally:
            if slot is None:
                write(response)
            else:
                with output_lock:
                    if action:
                        with server._state_lock:
                            server.active_request = None
                    # Retire completed work before its response is visible. Thread liveness
                    # includes publication/teardown and can reject a sequential follow-up.
                    # Hold stdout while releasing the slot so pending writers stay bounded.
                    slot.release()
                    if response is not None:
                        _write(outstream, response)

    try:
        while True:
            raw = instream.readline()
            if not raw:
                break
            if not raw.strip():
                continue
            try:
                msg = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                write(_error(None, PARSE_ERROR, "Parse error"))
                continue
            if isinstance(msg, list):
                if not msg or len(msg) > 10:
                    write(_error(None, INVALID_REQUEST, "JSON-RPC batches require 1..10 messages"))
                    continue
                with server._state_lock:
                    version = server.protocol
                    initialized = server.initialized
                if not initialized and isinstance(msg[0], dict):
                    first_params = msg[0].get("params", {})
                    if msg[0].get("method") == "initialize" and isinstance(first_params, dict):
                        version = first_params.get("protocolVersion")
                if (not server.protocol_compatibility or version not in ("2024-11-05", "2025-03-26")
                        or any(isinstance(item, dict) and isinstance(item.get("params"), dict)
                               and isinstance(item["params"].get("_meta"), dict)
                               and META_PREFIX + "protocolVersion" in item["params"]["_meta"]
                               for item in msg)):
                    write(_error(None, INVALID_REQUEST, "This protocol version does not support JSON-RPC batches"))
                    continue
                if not action_slot.acquire(blocking=False):
                    replies = [_error(_valid_id(item.get("id")), INVALID_REQUEST, "Another action is still executing")
                               for item in msg if isinstance(item, dict) and "id" in item]
                    if replies:
                        write(replies)
                    continue
                worker = threading.Thread(target=execute, args=(msg, True, action_slot), daemon=True)
                worker.start()
                continue
            if server.is_action_request(msg) and isinstance(msg, dict) and "id" in msg:
                if not action_slot.acquire(blocking=False):
                    write(_error(_valid_id(msg.get("id")), INVALID_REQUEST, "Another action is still executing; inspect its request/ticket"))
                else:
                    with server._state_lock:
                        server.active_request = _valid_id(msg.get("id"))
                    worker = threading.Thread(target=execute, args=(msg, True, action_slot), daemon=True)
                    worker.start()
            elif server.is_read_request(msg) and isinstance(msg, dict) and "id" in msg:
                # A capture or HTTP status read can wait as long as an action. Keep both off stdin,
                # but never create an unbounded number of backend readers.
                if not read_slot.acquire(blocking=False):
                    write(_error(_valid_id(msg.get("id")), INVALID_REQUEST, "Another read is still executing"))
                else:
                    read_worker = threading.Thread(target=execute, args=(msg, False, read_slot), daemon=True)
                    read_worker.start()
            else:
                execute(msg)
    finally:
        try:
            server.cancel()
        except LocalKVMError:
            log.warning("release on disconnect failed; operator must inspect the link")
        finally:
            if worker is not None:
                worker.join(timeout=1.0)
            if read_worker is not None:
                read_worker.join(timeout=1.0)


class _EngineArgument(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        namespace._engine_options_used = True


class _JevArgument(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        namespace._jev_options_used = True


def add_arguments(parser):
    """The common stdio, HTTP and provider server startup catalogue."""
    parser.add_argument("--backend", choices=["rest", "wireless"], default="rest",
                        help="REST/browser capture (default) or direct wireless S3/Pro Micro")
    parser.add_argument("--url", help="LocalKVM Agent address (default $LOCALKVM_AGENT_URL or http://127.0.0.1:8766)")
    parser.add_argument("--token-file", help="file holding the agent token (default: the repo's agent-token)")
    parser.add_argument("--ca-file", help="Wireless only: trusted device certificate file; TLS verification stays enabled")
    parser.add_argument("--keyboard-layout", choices=["us", "fr"], help="Wireless only: explicit target keyboard layout")
    parser.add_argument("--legacy", action="store_true", help="Compatibility mode for servers without observation metadata")
    parser.add_argument("--protocol-compatibility", action="store_true",
                        help="Explicitly allow older MCP clients using the initialize handshake")
    parser.add_argument("--tool-surface", choices=["compact", "granular"], default="compact",
                        help="compact: marked observations, reviewed input by default or explicit full autonomy; granular: coordinate tools")
    parser.add_argument("--autonomy", choices=["off", "full"], default="off",
                        help="Compact input review mode; full executes without per-action human review")
    parser.add_argument("--autonomy-stop-on-loop", action="store_true", help="Pause full mode on repeated no progress")
    parser.add_argument("--autonomy-max-actions", type=int, help="Positive whole-process full-mode admission limit")
    parser.add_argument("--autonomy-max-seconds", type=float, help="Positive finite seconds since first full admission")
    parser.add_argument("--approval-db", help="Local operator approval database (default .tools/agentic-approvals.sqlite3)")
    parser.add_argument("--corpus-root", help="Dedicated operator-selected local retrieval corpus; never the project root")
    parser.add_argument("--typing-secret-dir", help="Optional private POSIX credential directory; requires named --typing-secret grants")
    parser.add_argument("--typing-secret", action="append", default=[], metavar="NAME",
                        help="Allow a named secret reference in compact typing; repeat as needed (default: none)")
    parser.add_argument("--grounding-endpoint", help="Optional loopback /v1/chat/completions URL for compact find")
    parser.add_argument("--grounding-model", help="Explicit local grounding model name; no default")
    parser.add_argument("--grounding-family", default="qwen3-vl", help="qwen3-vl, holo2, or evaluation-only holo1.5")
    parser.add_argument("--grounding-timeout", default="20", help="Total grounding seconds in (0,30]; default 20")
    parser.add_argument("--ragflow-url", help="Optional literal loopback RAGFlow origin, e.g. http://127.0.0.1:9380")
    parser.add_argument("--ragflow-dataset", action="append", default=[], help="Explicit RAGFlow dataset ID; repeat as needed")
    parser.add_argument("--ragflow-local-route-confirmed", action="store_true",
                        help="Operator attestation: downstream embeddings, logging and telemetry are verified local")
    parser.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    from pathlib import Path
    parser.set_defaults(_engine_options_used=False)
    parser.add_argument("--engine", action="store_true", help="Enable checkpointed scripts on compact wireless")
    parser.add_argument("--profile", choices=["robotic", "normal", "human"], default="normal", action=_EngineArgument)
    parser.add_argument("--profile-lock", action="store_true", help="Forbid script profile changes")
    parser.add_argument("--target-os", choices=["windows", "linux", "macos", "android", "ios", "unknown"],
                        default="unknown", action=_EngineArgument)
    parser.add_argument("--workflow-dir", default=str(Path(__file__).resolve().parents[1] / "workflows"), action=_EngineArgument)
    parser.add_argument("--workflow-save-dir", action=_EngineArgument)
    parser.add_argument("--engine-raw-points", action="store_true")
    parser.set_defaults(_jev_options_used=False)
    parser.add_argument("--jev-key-file")
    parser.add_argument("--jev-send-screens", action="store_true")
    parser.add_argument("--jev-url", default="https://api.typesafe.ai/v1/systemone", action=_JevArgument)
    parser.add_argument("--jev-timeout-ms", type=int, default=2500, action=_JevArgument)
    parser.add_argument("--jev-tap-threshold", type=float, default=.55, action=_JevArgument)
    parser.add_argument("--pin-certificate", action="store_true", help="Wireless: trust the pinned device certificate across IP changes")
    parser.add_argument("--tailscale-proxy", metavar="HTTP_URL",
                        help="Wireless: explicit loopback HTTP CONNECT proxy for userspace Tailscale")


def _validate_server_options(opts):
    from urllib.parse import urlsplit
    import math
    if bool(opts.jev_key_file) != opts.jev_send_screens:
        raise ValueError("--jev-key-file requires --jev-send-screens, and --jev-send-screens requires --jev-key-file")
    if type(opts.jev_timeout_ms) is not int or not 500 <= opts.jev_timeout_ms <= 10000:
        raise ValueError("--jev-timeout-ms must be from 500 to 10000")
    if not math.isfinite(opts.jev_tap_threshold) or not .50 <= opts.jev_tap_threshold <= .90:
        raise ValueError("--jev-tap-threshold must be from 0.50 to 0.90")
    try:
        endpoint = urlsplit(opts.jev_url)
        valid_url = (endpoint.scheme == "https" and bool(endpoint.hostname)
                     and not endpoint.username and not endpoint.password and not endpoint.fragment)
        endpoint.port
    except ValueError:
        valid_url = False
    if not valid_url:
        raise ValueError("--jev-url must be an HTTPS endpoint without credentials or a fragment")
    if (opts.jev_key_file or opts.jev_send_screens or opts._jev_options_used) and (
            not opts.engine or opts.backend != "wireless" or opts.tool_surface != "compact"):
        raise ValueError("--jev options require --engine, --backend wireless and --tool-surface compact")
    engine_options = opts.engine or opts._engine_options_used or opts.profile_lock or opts.engine_raw_points
    if engine_options and (not opts.engine or opts.backend != "wireless" or opts.tool_surface != "compact"):
        raise ValueError("engine options require --engine, --backend wireless and --tool-surface compact")
    if opts.pin_certificate and opts.backend != "wireless":
        raise ValueError("--pin-certificate requires --backend wireless")
    if opts.tailscale_proxy is not None:
        if opts.backend != "wireless":
            raise ValueError("--tailscale-proxy requires --backend wireless")
        from wireless_kvm.bridge import parse_tailscale_proxy
        parse_tailscale_proxy(opts.tailscale_proxy)
    if opts.backend == "wireless":
        if not all((opts.url, opts.token_file, opts.ca_file, opts.keyboard_layout)):
            raise ValueError("--backend wireless requires --url, --token-file, --ca-file and --keyboard-layout")
        if opts.tool_surface != "compact" or opts.legacy:
            raise ValueError("--backend wireless requires the compact tool surface without --legacy")
    elif opts.ca_file or opts.keyboard_layout:
        raise ValueError("--ca-file and --keyboard-layout require --backend wireless")
    if opts.legacy and opts.tool_surface != "granular":
        raise ValueError("--legacy requires --tool-surface granular")
    if (opts.ragflow_dataset or opts.ragflow_local_route_confirmed) and not opts.ragflow_url:
        raise ValueError("RAGFlow options require --ragflow-url")

    from agent_kit.typing_secrets import SecretError, validate_secret_names
    try:
        typing_names = validate_secret_names(opts.typing_secret)
    except SecretError as exc:
        raise ValueError(str(exc))
    if opts.typing_secret and opts.tool_surface != "compact":
        raise ValueError("--typing-secret requires --tool-surface compact")
    if opts.typing_secret_dir is not None and not typing_names:
        raise ValueError("--typing-secret-dir requires --typing-secret")
    from agent_kit.agentic_server import _validate_autonomy_options
    try:
        _validate_autonomy_options(opts.autonomy, opts.autonomy_stop_on_loop,
                                   opts.autonomy_max_actions, opts.autonomy_max_seconds)
    except ValueError as exc:
        raise ValueError(str(exc))
    if opts.autonomy == "full" and opts.tool_surface != "compact":
        raise ValueError("--autonomy full requires --tool-surface compact")
    return typing_names


def _make_jev(*, key_file, url, timeout_ms):
    """Import the optional client only after operator startup validation."""
    try:
        from agent_kit.jev import JevClient
        return JevClient(key_file, url=url, timeout_ms=timeout_ms)
    except Exception:
        raise ValueError("--jev-key-file client initialization failed") from None


def build_server(opts):
    """Validate before file access; construct the same lazy server for every host."""
    typing_names = _validate_server_options(opts)
    typing_options = {}
    if typing_names:
        if opts.typing_secret_dir is not None:
            from agent_kit.file_secrets import FileCredentialResolver
            resolver = FileCredentialResolver(opts.typing_secret_dir)
        else:
            from agent_kit.typing_secrets import WindowsCredentialResolver
            resolver = WindowsCredentialResolver()
        typing_options = {"typing_secret_names": typing_names, "secret_resolver": resolver}

    client = None
    try:
        if opts.backend == "wireless":
            from agent_kit.wireless_client import WirelessAgentClient
            wireless_options = {}
            if opts.engine:
                wireless_options["profile"] = opts.profile
            if opts.pin_certificate:
                wireless_options["pin_certificate"] = True
            if opts.tailscale_proxy is not None:
                wireless_options["tailscale_proxy"] = opts.tailscale_proxy
            client = WirelessAgentClient.from_device(opts.url, opts.token_file, opts.ca_file,
                                                     layout=opts.keyboard_layout, **wireless_options)
        else:
            client = LocalKVMClient(base_url=opts.url, token_file=opts.token_file)
        if opts.tool_surface == "compact":
            from pathlib import Path
            from agent_kit.action_safety import ApprovalStore
            from agent_kit.agentic_server import AgenticMcpServer
            from agent_kit.grounding_client import GroundingClient, GroundingConfig
            from importlib import import_module
            from agent_kit.retrieval import RAGFlowBackend, RetrievalService
            # On Windows, first importing NumPy from an observation worker can
            # deadlock while the main thread blocks in stdin.readline(). Load
            # this native library before serving. Keep OCR/model loading lazy;
            # no capture, network request, or inference happens here.
            try:
                import_module("numpy")
            except ImportError:
                # Missing optional dependencies must not disable status/control.
                pass
            default_db = "wireless-agent-approvals.sqlite3" if opts.backend == "wireless" else "agentic-approvals.sqlite3"
            approval_db = Path(opts.approval_db) if opts.approval_db else Path(__file__).resolve().parent.parent / ".tools" / default_db
            ragflow = None
            if opts.ragflow_url:
                ragflow = RAGFlowBackend(opts.ragflow_url, opts.ragflow_dataset,
                    os.environ.get("RAGFLOW_API_KEY", ""), local_route_confirmed=opts.ragflow_local_route_confirmed)
            try:
                grounding_timeout = float(opts.grounding_timeout)
            except ValueError:
                grounding_timeout = None  # Invalid grounding must not prevent ordinary OCR.
            grounding = GroundingClient(GroundingConfig(endpoint_url=opts.grounding_endpoint,
                model=opts.grounding_model, model_family=opts.grounding_family, timeout=grounding_timeout))
            engine_options = {}
            if opts.engine:
                engine_options = dict(engine=True, profile=opts.profile, profile_lock=opts.profile_lock,
                    target_os=opts.target_os, workflow_dir=opts.workflow_dir,
                    workflow_save_dir=opts.workflow_save_dir, engine_raw_points=opts.engine_raw_points)
            from agent_kit.jev_types import Thresholds
            jev = (_make_jev(key_file=opts.jev_key_file, url=opts.jev_url,
                             timeout_ms=opts.jev_timeout_ms) if opts.jev_key_file else None)
            server = AgenticMcpServer(client, jev=jev,
                jev_thresholds=Thresholds(tap=opts.jev_tap_threshold),
                approvals=ApprovalStore(approval_db), grounding=grounding,
                retrieval=RetrievalService(Path(opts.corpus_root) if opts.corpus_root else None, ragflow),
                protocol_compatibility=opts.protocol_compatibility, autonomy=opts.autonomy,
                autonomy_stop_on_loop=opts.autonomy_stop_on_loop, autonomy_max_actions=opts.autonomy_max_actions,
                autonomy_max_seconds=opts.autonomy_max_seconds, **typing_options, **engine_options)
        else:
            server = McpServer(client, legacy=opts.legacy, protocol_compatibility=opts.protocol_compatibility)
        server.client = client
        return server
    except BaseException:
        if client is not None:
            close = getattr(client, "close", None)
            if close:
                close()
        raise


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="MCP stdio server for LocalKVM Agent.")
    add_arguments(parser)
    opts = parser.parse_args(argv)
    try:
        typing_names = _validate_server_options(opts)
    except ValueError as exc:
        parser.error(str(exc))
    from agent_kit.agentic_server import AUTONOMY_SECRET_WARNING
    sys.stderr.write(f"LocalKVM autonomy: mode={opts.autonomy}; "
        f"no_progress_repeat={str(opts.autonomy_stop_on_loop).lower()}; "
        f"max_actions={opts.autonomy_max_actions if opts.autonomy_max_actions is not None else 'disabled'}; "
        f"max_seconds={opts.autonomy_max_seconds if opts.autonomy_max_seconds is not None else 'disabled'}\n")
    if opts.autonomy == "full" and typing_names:
        sys.stderr.write(f"LocalKVM autonomy warning ({len(typing_names)} allowlisted names): "
                         f"{AUTONOMY_SECRET_WARNING}\n")
    logging.basicConfig(
        stream=sys.stderr, level=opts.log_level, format="%(asctime)s localkvm-mcp %(levelname)s %(message)s"
    )
    out = sys.stdout.buffer
    sys.stdout = sys.stderr
    try:
        server = build_server(opts)
    except (ValueError, OSError) as exc:
        if opts.backend == "wireless":
            log.error("Wireless startup failed; check URL, local certificate/token paths and dependencies")
        else:
            log.error("%s", exc)
        return 2
    client = server.client
    log.info("serving MCP on stdio for %s", client.base_url)
    try:
        serve(server, sys.stdin.buffer, out)
    except KeyboardInterrupt:
        pass
    finally:
        if opts.backend == "wireless":
            client.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
