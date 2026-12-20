"""Small stdio MCP adapter. No listening port or inference dependencies."""
import argparse
import http.client
import json
import math
import queue
import sys
import threading
from pathlib import Path

# Absolute script invocation works regardless of the MCP client's working directory.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from wireless_kvm.bridge import Bridge, Device

VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MODERN = "2026-07-28"
META = "io.modelcontextprotocol/"
INFO = {"name": "localkvm-wireless", "version": "0.1.0"}
INSTRUCTIONS = "Physical KVM: status, explicitly connect, observe when authorized, then act. Relative movement uses HID counts; normalized absolute tools require negotiated support from both peers. Never replay uncertain input, including after process restart. Held inputs expire at 1500 ms. No cloud data route is authorized by running this server."


def field(kind, description, **extra):
    return {"type": kind, "description": description, **extra}


RID = field("string", "Unique action ID. Reuse the exact ID and payload only to retrieve its retained outcome; never repeat uncertain input under a new ID.", minLength=1, maxLength=80)
KEY = field("string", "Physical key/combo (for example ctrl+shift+Escape or KeyA). Use type_text for target-layout characters.", minLength=1, maxLength=128)
BUTTON = field("string", "Mouse button", enum=["left", "right", "middle"])
DX = field("integer", "Relative HID delta, not screen pixels or an absolute coordinate", minimum=-127, maximum=127)
COORDINATE = field("number", "Normalized absolute HID coordinate; target OS/display mapping requires verification", minimum=0, maximum=1)
ABSOLUTE_TOOLS = {"move_absolute", "click_absolute"}


def tool(name, description, properties=None, required=(), action=False):
    props = dict(properties or {})
    if action:
        props["request_id"] = RID
        required = tuple(required) + ("request_id",)
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": props, "required": list(required), "additionalProperties": False},
            "annotations": {"readOnlyHint": name in ("status", "screenshot"), "openWorldHint": False}}


TOOLS = [
    tool("status", "Read device connectivity, capture formats, frame age, UART counters and capabilities. Does not capture the target screen or send HID input."),
    tool("connect", "Explicitly acquire a new control session and release all keys/buttons. Use initially or after uncertain delivery/reboot; never replay the uncertain action."),
    tool("screenshot", "Return a newly received compressed JPEG and an age upper bound. Reports stale/unavailable video as an error. This returns private screen data to the MCP client; use only on an authorized data route."),
    tool("key", "Press and release a physical key combination; preserves other owned keys. ACK means USB submission, not application success.", {"key": KEY}, ("key",), True),
    tool("key_down", "Hold a physical key/combo. Holds expire after 1500 ms without fresh input; use key for ordinary shortcuts.", {"key": KEY}, ("key",), True),
    tool("key_up", "Release the exact key/combo string used for key_down, retaining other owned modifiers.", {"key": KEY}, ("key",), True),
    tool("type_text", "Type text using the explicitly selected TARGET keyboard layout. Validates the entire string before input; unsupported characters fail without partial typing. Release other keys first.",
         {"text": field("string", "Text to type, at most 256 characters", minLength=1, maxLength=256), "layout": field("string", "Target OS keyboard layout", enum=["us", "fr"])}, ("text", "layout"), True),
    tool("move", "Move the mouse relatively. Deltas are HID counts affected by target pointer settings, not screen pixels.", {"dx": DX, "dy": DX}, ("dx", "dy"), True),
    tool("button", "Press or release a mouse button. Held buttons expire after the control timeout.", {"button": BUTTON, "down": field("boolean", "True to press; false to release")}, ("button", "down"), True),
    tool("click", "Click at the current pointer location. Does not accept coordinates; inspect the target after delivery.", {"button": BUTTON}, (), True),
    tool("drag", "Press a button, move by relative HID deltas, and release. Does not target absolute screen coordinates.", {"button": BUTTON, "dx": DX, "dy": DX}, ("dx", "dy"), True),
    tool("scroll", "Scroll at the current pointer position. Positive values scroll up; negative values scroll down.", {"amount": field("integer", "Wheel ticks", minimum=-127, maximum=127)}, ("amount",), True),
    tool("release_all", "Release all keys and mouse buttons. On an unavailable link, reports uncertainty; the endpoint watchdog is the fallback.", {}, (), True),
    tool("move_absolute", "Move to a normalized absolute point, preserving held input. Requires both peers' negotiated support. ACK means USB submission, not application success.",
         {"x": COORDINATE, "y": COORDINATE}, ("x", "y"), True),
    tool("click_absolute", "Move to a normalized point, then press and release the selected button (default left), acknowledging each step. Rejects an already held button; stops without retry on uncertainty.",
         {"x": COORDINATE, "y": COORDINATE, "button": BUTTON}, ("x", "y"), True),
]


def validate(args, schema):
    if not isinstance(args, dict) or set(args) - set(schema["properties"]) or set(schema["required"]) - set(args):
        raise ValueError("Missing or unknown tool arguments")
    for k, value in args.items():
        spec = schema["properties"][k]
        if spec["type"] == "number":
            if (type(value) not in (int, float) or not spec["minimum"] <= value <= spec["maximum"]
                    or not math.isfinite(value)):
                raise ValueError(f"Invalid finite number or range for {k}")
            continue
        expected = {"string": str, "integer": int, "boolean": bool}[spec["type"]]
        if type(value) is not expected:
            raise ValueError(f"Invalid type for {k}")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"Invalid choice for {k}")
        if type(value) is str and not spec.get("minLength", 0) <= len(value) <= spec.get("maxLength", 1024):
            raise ValueError(f"Invalid length for {k}")
        if type(value) is int and not spec.get("minimum", -2**31) <= value <= spec.get("maximum", 2**31):
            raise ValueError(f"Invalid range for {k}")


class Server:
    def __init__(self, bridge):
        self.bridge = bridge
        self.initialized = False

    def handle(self, message):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
        if "id" not in message:
            return None
        if type(message["id"]) not in (str, int):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request ID"}}
        reply = {"jsonrpc": "2.0", "id": message["id"]}
        method, params = message["method"], message.get("params", {})
        if not isinstance(params, dict):
            reply["error"] = {"code": -32602, "message": "params must be an object"}
            return reply
        meta = params.get("_meta")
        modern = method == "server/discover" or isinstance(meta, dict) and META+"protocolVersion" in meta
        if modern:
            if not isinstance(meta, dict) or not isinstance(meta.get(META+"protocolVersion"), str) or not isinstance(meta.get(META+"clientCapabilities"), dict):
                reply["error"] = {"code": -32602, "message": "Modern requests require protocolVersion and clientCapabilities in _meta"}
                return reply
            version = meta[META+"protocolVersion"]
            if version != MODERN:
                reply["error"] = {"code": -32022, "message": "Unsupported protocol version", "data": {"supported": [MODERN], "requested": version}}
                return reply
            info = meta.get(META+"clientInfo")
            if info is not None and (not isinstance(info, dict) or not all(isinstance(info.get(k), str) for k in ("name", "version"))):
                reply["error"] = {"code": -32602, "message": "clientInfo requires name and version strings"}
                return reply
            params = {k: v for k, v in params.items() if k != "_meta"}
        if method == "server/discover":
            reply["result"] = {"supportedVersions": [MODERN, *VERSIONS], "capabilities": {"tools": {}},
                               "instructions": INSTRUCTIONS, "ttlMs": 0, "cacheScope": "private"}
        elif method == "initialize" and modern:
            reply["error"] = {"code": -32601, "message": "Modern MCP uses per-request metadata, not initialize"}
        elif method == "initialize":
            requested = params.get("protocolVersion")
            self.initialized = True
            reply["result"] = {"protocolVersion": requested if requested in VERSIONS else VERSIONS[0],
                               "capabilities": {"tools": {}}, "serverInfo": INFO, "instructions": INSTRUCTIONS}
        elif method == "ping":
            reply["result"] = {}
        elif not self.initialized and not modern:
            reply["error"] = {"code": -32000, "message": "Initialize first"}
        elif method == "tools/list":
            reply["result"] = {"tools": [t for t in TOOLS if t["name"] not in ABSOLUTE_TOOLS or self.bridge.absolute_pointer["ready"]]}
            if modern:
                reply["result"].update(ttlMs=0, cacheScope="private")
        elif method == "tools/call":
            try:
                name, args = params.get("name"), params.get("arguments", {})
                selected = next((t for t in TOOLS if t["name"] == name), None)
                if selected is None:
                    raise ValueError("Unknown tool")
                validate(args, selected["inputSchema"])
                if name == "screenshot":
                    frame = self.bridge.screenshot()
                    image = {k: frame.pop(k) for k in ("type", "mimeType", "data")}
                    content = [image, {"type": "text", "text": json.dumps(frame)}]
                    failed = False
                else:
                    if name in ("status", "connect"):
                        result = getattr(self.bridge, name)()
                    else:
                        action_args = {k: v for k, v in args.items() if k != "request_id"}
                        result = self.bridge.action(name, action_args, args["request_id"])
                    content = [{"type": "text", "text": json.dumps(result)}]
                    failed = result.get("outcome") == "unknown"
                reply["result"] = {"content": content, "isError": failed}
            except ValueError as exc:
                reply["result"] = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
            except (OSError, KeyError, http.client.HTTPException):
                reply["result"] = {"content": [{"type": "text", "text": "Device unavailable or invalid response. Check certificate, connectivity and status; never replay uncertain input."}], "isError": True}
        else:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        if modern and "result" in reply:
            reply["result"]["resultType"] = "complete"
            reply["result"]["_meta"] = {META+"serverInfo": INFO}
        return reply


def serve(bridge, incoming, outgoing):
    server = Server(bridge)
    pending = queue.Queue(maxsize=8)
    ended = threading.Event()
    active_lock = threading.Lock()
    active = {"id": None, "cancelled": None}
    def reader():
        try:
            while True:
                line = incoming.readline(32769)
                if not line or len(line) > 32768:
                    break
                try:
                    message = json.loads(line, parse_constant=lambda _: (_ for _ in ()).throw(ValueError("Non-finite JSON")))
                    if isinstance(message, dict) and message.get("method") == "notifications/cancelled":
                        params = message.get("params", {})
                        rid = params.get("requestId") if isinstance(params, dict) else None
                        with active_lock:
                            if type(rid) in (str, int) and active["id"] is not None and rid == active["id"]:
                                active["cancelled"] = rid
                                bridge.cancelled.set()
                        continue
                    pending.put_nowait(message)
                except (ValueError, UnicodeError):
                    pending.put_nowait(None)
        except (OSError, queue.Full):
            pass
        finally:
            with active_lock:
                ended.set()
                bridge.cancelled.set()
    threading.Thread(target=reader, daemon=True).start()
    try:
        while True:
            try:
                message = pending.get(timeout=.05)
            except queue.Empty:
                if ended.is_set():
                    break
                continue
            if message is not None:
                msg_id = message.get("id") if isinstance(message, dict) else None
                with active_lock:
                    if not ended.is_set():
                        bridge.cancelled.clear()
                    active["id"] = msg_id
                    active["cancelled"] = None
                response = server.handle(message)
                with active_lock:
                    if active["cancelled"] is not None and active["cancelled"] == msg_id:
                        response = None
                    active["id"] = None
                    active["cancelled"] = None
                    if not ended.is_set():
                        bridge.cancelled.clear()
            else:
                response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Invalid JSON"}}
            if response is not None:
                outgoing.write(json.dumps(response, ensure_ascii=True) + "\n")
                outgoing.flush()
    finally:
        bridge.cancelled.set()
        bridge.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="S3 HTTPS origin, matching the certificate SAN")
    parser.add_argument("--token-file", required=True)
    parser.add_argument("--ca-file", required=True, help="Private device CA/certificate file")
    args = parser.parse_args()
    try:
        bridge = Bridge(Device(args.url, args.token_file, args.ca_file))
        serve(bridge, sys.stdin.buffer, sys.stdout)
    except (OSError, ValueError):
        print("Wireless KVM startup/transport failed; verify local paths, certificate and private token.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
