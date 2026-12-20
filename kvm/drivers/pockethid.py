"""Pocket HID ESP32-S3 firmware protocol (firmware/esp32s3_hid).

Frame (both directions):

    SYNC_0 SYNC_1 | SEQ_HI SEQ_LO | CMD | LEN | PAYLOAD[LEN] | CRC32 (big-endian)

CRC32 is IEEE 802.3 (zlib) over SYNC..PAYLOAD. Replies echo the command's SEQ, carry
CMD | 0x80 (0x7F for a stop or kill) and a status text such as OK, STOPPED, KILLED, ERR_CRC,
ERR_LEN, ERR_BUSY, ERR_KEYBOARD or DUPLICATE_SUPPRESSED.

The firmware keeps its own key and button state, so keyboard and mouse use its per-input
commands (protocol_defs.h, main.cpp):

    KEY_PRESS 0x10 / KEY_RELEASE 0x11   [usage]            one HID usage (modifiers 0xE0..0xE7)
    MOUSE_MOVE_ABS 0x20                 [x_hi x_lo y_hi y_lo]  0..32767
    MOUSE_BUTTON 0x21                   [mask action]      action 0 release, 1 press
    MOUSE_CLICK 0x22                    [x_hi x_lo y_hi y_lo btn] or [btn]
    MOUSE_SCROLL 0x23                   [i8 wheel]
    MOUSE_MOVE_REL 0x24                 [i8 dx, i8 dy]
    RELEASE_ALL 0x02, PING 0x01, EMERGENCY_STOP 0xFF

This driver diffs every report-style operation from the link against what it last sent and
emits those commands. Keyboard and mouse stay off until the map is marked verified.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import struct
import threading
import time
import zlib
from collections import OrderedDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from .base import ALL_OPS, HID_OPS, Driver, DriverError, Frame, Reply, clamp, split_relative

_WRITE_VERIFIED_LOCK = threading.Lock()

DEFAULT_SYNC = (0xAA, 0x55)
DEFAULT_STOP_ID = 0xFF  # CMD_EMERGENCY_STOP; 0x03 is the legacy STOP
MAX_PAYLOAD = 255
HEADER_LEN = 6
CRC_LEN = 4

_FAIL = re.compile(r"^(ERR|NACK|KILLED|DENIED|FAIL|REJECT|BAD|INVALID|LOCKED|BUSY|UNKNOWN)", re.I)
_DUP = re.compile(r"^DUP", re.I)

# Firmware opcodes (protocol_defs.h). The CMD_* name is looked up in the header on this PC;
# the number is the value in the flashed firmware, used when the header is not available.
FIRMWARE_CMDS: Dict[str, Tuple[str, int]] = {
    "ping": ("CMD_PING", 0x01),
    "release_all": ("CMD_RELEASE_ALL", 0x02),
    "key_press": ("CMD_KEY_PRESS", 0x10),
    "key_release": ("CMD_KEY_RELEASE", 0x11),
    "mouse_move_abs": ("CMD_MOUSE_MOVE_ABS", 0x20),
    "mouse_button": ("CMD_MOUSE_BUTTON", 0x21),
    "mouse_click": ("CMD_MOUSE_CLICK", 0x22),
    "mouse_scroll": ("CMD_MOUSE_SCROLL", 0x23),
    "mouse_move_rel": ("CMD_MOUSE_MOVE_REL", 0x24),
    "stop": ("CMD_EMERGENCY_STOP", DEFAULT_STOP_ID),
}
ABS_MAX = 32767        # MOUSE_MOVE_ABS range [0, 32767]
REFRESH_S = 0.15       # the firmware watchdog releases held inputs after 500 ms without a press
CLICK_DEFER_S = 0.15   # a lone press released sooner than this goes out as one MOUSE_CLICK
CLICK_BUTTONS = (1, 2, 4)


def crc32_ieee(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def build_frame(seq: int, cmd: int, payload: bytes = b"", sync: Tuple[int, int] = DEFAULT_SYNC) -> bytes:
    if len(payload) > MAX_PAYLOAD:
        raise DriverError(f"payload too long ({len(payload)} > {MAX_PAYLOAD})")
    head = bytes((sync[0], sync[1], (seq >> 8) & 0xFF, seq & 0xFF, cmd & 0xFF, len(payload)))
    body = head + payload
    return body + struct.pack(">I", crc32_ieee(body))


class FrameParser:
    """Finds CRC-valid frames in a byte stream or datagrams, resynchronising on garbage."""

    def __init__(self, sync: Tuple[int, int] = DEFAULT_SYNC) -> None:
        self.sync = bytes(sync)
        self.buf = bytearray()
        self.crc_errors = 0
        self.dropped_bytes = 0

    def reset(self) -> None:
        self.buf.clear()

    def feed(self, data: bytes, *, datagram: bool = False) -> List[Tuple[int, int, bytes]]:
        if datagram:
            self.buf.clear()
        self.buf += data
        out: List[Tuple[int, int, bytes]] = []
        while True:
            start = self.buf.find(self.sync)
            if start < 0:
                keep = 0 if datagram else (1 if self.buf[-1:] == self.sync[:1] else 0)
                self.dropped_bytes += len(self.buf) - keep
                del self.buf[: len(self.buf) - keep]
                return out
            if start:
                self.dropped_bytes += start
                del self.buf[:start]
            if len(self.buf) < HEADER_LEN:
                if datagram:
                    self.dropped_bytes += len(self.buf)
                    self.buf.clear()
                return out
            length = self.buf[5]
            total = HEADER_LEN + length + CRC_LEN
            if len(self.buf) < total:
                if datagram:
                    self.dropped_bytes += 1
                    del self.buf[:1]
                    continue
                return out
            body = bytes(self.buf[: HEADER_LEN + length])
            rx_crc = struct.unpack(">I", bytes(self.buf[HEADER_LEN + length: total]))[0]
            if rx_crc != crc32_ieee(body):
                self.crc_errors += 1
                del self.buf[:1]  # resync one byte further
                continue
            seq = (body[2] << 8) | body[3]
            out.append((seq, body[4], body[HEADER_LEN:]))
            del self.buf[:total]


def decode_status(payload: bytes) -> str:
    """Status text of a reply: the first upper-case status word (OK, STOPPED, ERR_CRC...),
    else the longest printable run, else hex. An empty payload means OK."""
    words = re.findall(rb"[A-Z][A-Z0-9_]{1,40}", payload)
    if words:
        return words[0].decode("ascii")
    runs = re.findall(rb"[\x20-\x7e]{2,}", payload)
    if runs:
        return max(runs, key=len).decode("ascii").strip()
    if not payload:
        return "OK"
    return payload.hex(" ").upper()


def _resolve_id(spec: Any, header_ints: Dict[str, int]) -> Optional[int]:
    if spec is None or isinstance(spec, bool):
        return None
    if isinstance(spec, int):
        return spec & 0xFF
    if isinstance(spec, str):
        text = spec.strip()
        if re.fullmatch(r"0[xX][0-9a-fA-F]{1,2}", text):
            return int(text, 16)
        if re.fullmatch(r"\d{1,3}", text):
            return int(text) & 0xFF
        if text in header_ints:
            return header_ints[text] & 0xFF
    return None


def load_map(path: Path) -> Dict[str, Any]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise DriverError(f"{path.name}: expected a JSON object")
    return raw


def _is_mod(usage: int) -> bool:
    return 0xE0 <= usage <= 0xE7


def _valid_usage(usage: int) -> bool:
    # keyboard_contract.h valid_usage()
    return 0 < usage < 0xA5 or _is_mod(usage)


class PocketHidDriver(Driver):
    """Turns report-style operations into the firmware's press/release commands.

    Held inputs are refreshed at least every REFRESH_S, because the firmware's stuck-key
    watchdog releases everything after 500 ms without a press (a mouse move does not count).
    """

    name = "pockethid"
    label = "Pocket HID ESP32"

    def __init__(self, cmd_map: Dict[str, Any], header_ints: Optional[Dict[str, int]] = None,
                 seq_start: int = 1, map_path: str = "") -> None:
        header_ints = header_ints or {}
        self.map_path = map_path
        self.verified = bool(cmd_map.get("verified"))
        sync = cmd_map.get("sync")
        if (isinstance(sync, list) and len(sync) == 2
                and all(isinstance(v, int) and 0 <= v <= 255 for v in sync)):
            self.sync = (sync[0], sync[1])
        elif "SYNC_0" in header_ints and "SYNC_1" in header_ints:
            self.sync = (header_ints["SYNC_0"] & 0xFF, header_ints["SYNC_1"] & 0xFF)
        else:
            self.sync = DEFAULT_SYNC
        overrides = cmd_map.get("firmware")
        overrides = overrides if isinstance(overrides, dict) else {}
        self.fw: Dict[str, int] = {}
        self.unresolved: List[str] = []
        for key, (symbol, fallback) in FIRMWARE_CMDS.items():
            raw_spec = overrides.get(key, symbol)
            resolved = _resolve_id(raw_spec, header_ints)
            if resolved is None:
                self.unresolved.append(f"{key} ({symbol if raw_spec is None else raw_spec})")
                if raw_spec != symbol:
                    resolved = _resolve_id(symbol, header_ints)
            self.fw[key] = fallback if resolved is None else resolved
        self.seq = seq_start & 0xFFFF or 1
        self.parser = FrameParser(self.sync)
        self._sent_cmd: "OrderedDict[int, int]" = OrderedDict()
        self.pos: Optional[Tuple[int, int]] = None
        self.kb: Set[int] = set()
        self.kb_ever: Set[int] = set()
        self.btn = 0
        self.pending = 0
        self.pending_at = 0.0
        self.last_feed = 0.0

    # -- state --------------------------------------------------------------------------
    def forget(self) -> None:
        """Nothing is held on the ESP32 (release-all, stop, or a refusal from the kill switch)."""
        self.kb = set()        # usages the firmware holds (modifiers as 0xE0..0xE7)
        self.kb_ever = set()   # usages pressed since the last release-all
        self.btn = 0           # mouse buttons the firmware holds
        self.pending = 0       # a press held back, sent later as MOUSE_CLICK or MOUSE_BUTTON
        self.pending_at = 0.0

    # -- capabilities -------------------------------------------------------------------
    def ops(self) -> Tuple[str, ...]:
        return ALL_OPS

    def hid_enabled(self) -> bool:
        return self.verified

    def notice(self) -> str:
        if not self.verified:
            return "Keyboard and mouse are off until the ESP32 command map is confirmed."
        return ""

    def describe(self) -> Dict[str, Any]:
        info = super().describe()
        info.update({
            "verified": self.verified,
            "sync": [f"0x{b:02X}" for b in self.sync],
            "commands": {k: [f"0x{v:02X}"] for k, v in self.fw.items()},
            "unresolved": list(self.unresolved),
            "map_path": self.map_path,
            "seq": self.seq,
        })
        return info

    # -- encoding -----------------------------------------------------------------------
    def next_seq(self) -> int:
        self.seq = (self.seq + 1) & 0xFFFF
        if self.seq == 0:
            self.seq = 1
        return self.seq

    def jump_seq(self, by: int = 16384) -> None:
        self.seq = (self.seq + by) & 0xFFFF or 1

    def _frame(self, name: str, payload: bytes = b"") -> Frame:
        cmd = self.fw[name]
        seq = self.next_seq()
        self._sent_cmd[seq] = cmd
        if len(self._sent_cmd) > 512:
            self._sent_cmd.popitem(last=False)
        return Frame(build_frame(seq, cmd, payload, self.sync), seq, name.replace("_", " "))

    def resequence(self, frame: Frame) -> Frame:
        """Rebuild an existing wire frame with a fresh sequence number (e.g. after jump_seq)."""
        if len(frame.data) < HEADER_LEN + CRC_LEN:
            raise DriverError("cannot resequence malformed frame")
        cmd = frame.data[4]
        length = frame.data[5]
        payload = frame.data[HEADER_LEN: HEADER_LEN + length]
        seq = self.next_seq()
        self._sent_cmd[seq] = cmd
        if len(self._sent_cmd) > 512:
            self._sent_cmd.popitem(last=False)
        return Frame(build_frame(seq, cmd, payload, self.sync), seq, frame.op)

    def encode(self, op: str, **args: Any) -> List[Frame]:
        if op not in ALL_OPS:
            raise DriverError(f"Unknown operation {op}")
        if op in HID_OPS and not self.verified:
            raise DriverError("Keyboard and mouse are off until the command map is verified")
        now = time.monotonic()
        full = bool(args.get("full"))  # resend the whole state (after a lost or doubtful frame)
        if op == "ping":
            return [self._frame("ping")]
        if op in ("stop", "release_all"):
            self.forget()
            return [self._frame(op)]
        if op == "key_report":
            frames: List[Frame] = []
            self._flush_pending(frames, now)
            frames += self._keys(int(args.get("mods", 0)), list(args.get("keys", [])), full, now)
        elif op == "mouse_abs":
            frames = self._mouse_abs(float(args.get("x", 0.0)), float(args.get("y", 0.0)),
                                     int(args.get("buttons", 0)), full, now,
                                     bool(args.get("coalesce_click", True)))
        elif op == "mouse_rel":
            frames = self._mouse_rel(int(args.get("dx", 0)), int(args.get("dy", 0)),
                                     int(args.get("buttons", 0)), full, now,
                                     bool(args.get("coalesce_click", True)))
        else:  # wheel: the firmware has a vertical wheel only
            frames = []
            self._flush_pending(frames, now)
            v = clamp(int(args.get("v", 0)), -127, 127)
            if v:
                frames.append(self._frame("mouse_scroll", struct.pack(">b", v)))
        self._refresh(frames, now)
        return frames

    def _refresh(self, frames: List[Frame], now: float) -> None:
        """Feed the firmware's 500 ms stuck-key watchdog while something is held."""
        if now - self.last_feed < REFRESH_S:
            return
        if self.kb:
            usage = min(self.kb, key=lambda u: (_is_mod(u), u))
            frames.append(self._frame("key_press", bytes((usage,))))  # idempotent re-press
            self.last_feed = now
        elif self.btn:
            frames.append(self._frame("mouse_button", bytes((self.btn, 1))))
            self.last_feed = now

    def _keys(self, mods: int, keys: List[Any], full: bool, now: float) -> List[Frame]:
        desired = {0xE0 + bit for bit in range(8) if mods & (1 << bit)}
        for key in keys[:6]:
            usage = clamp(int(key), 0, 255)
            if _valid_usage(usage):
                desired.add(usage)
        if full:
            to_release = (self.kb | self.kb_ever) - desired
            to_press = set(desired)
        else:
            to_release = self.kb - desired
            to_press = desired - self.kb
        # Releases first (keys before modifiers), then presses (modifiers before keys).
        frames = [self._frame("key_release", bytes((u,)))
                  for u in sorted(to_release, key=lambda u: (_is_mod(u), u))]
        frames += [self._frame("key_press", bytes((u,)))
                   for u in sorted(to_press, key=lambda u: (not _is_mod(u), u))]
        if to_press:
            self.last_feed = now
        self.kb = desired
        self.kb_ever |= desired
        return frames

    def _flush_pending(self, frames: List[Frame], now: float) -> None:
        if self.pending:
            frames.append(self._frame("mouse_button", bytes((self.pending, 1))))
            self.btn |= self.pending
            self.pending = 0
            self.last_feed = now

    def _buttons(self, new: int, full: bool, now: float, frames: List[Frame],
                 coalesce_click: bool) -> None:
        """UI transitions may defer a lone press to combine it with release as MOUSE_CLICK.
        Explicit holds bypass deferral so their acknowledgement includes the press."""
        released = (0x1F & ~new) if full else (self.btn & ~new)
        pressed = new if full else (new & ~self.btn)
        if released:
            frames.append(self._frame("mouse_button", bytes((released, 0))))
        self.btn &= ~released
        if not pressed:
            return
        if coalesce_click and not full and self.btn == 0 and pressed in CLICK_BUTTONS:
            self.pending, self.pending_at = pressed, now
            return
        frames.append(self._frame("mouse_button", bytes((pressed, 1))))
        self.btn |= pressed
        self.last_feed = now

    def _mouse_abs(self, x: float, y: float, buttons: int, full: bool, now: float,
                   coalesce_click: bool) -> List[Frame]:
        px = round(min(max(x, 0.0), 1.0) * ABS_MAX)
        py = round(min(max(y, 0.0), 1.0) * ABS_MAX)
        new = clamp(buttons, 0, 0x1F)
        frames: List[Frame] = []
        if full or not coalesce_click:
            # Explicit state replaces deferred intent; a release must never invent a press.
            self.pending = 0
        if self.pending:
            if new == 0:
                button, self.pending = self.pending, 0
                self.pos = (px, py)
                frames.append(self._frame("mouse_click", struct.pack(">HHB", px, py, button)))
                return frames
            if new != self.pending or (px, py) != self.pos or now - self.pending_at >= CLICK_DEFER_S:
                self._flush_pending(frames, now)  # a drag or a long press: press for real
            else:
                return frames
        if full or (px, py) != self.pos:
            frames.append(self._frame("mouse_move_abs", struct.pack(">HH", px, py)))
            self.pos = (px, py)
        self._buttons(new, full, now, frames, coalesce_click)
        return frames

    def _mouse_rel(self, dx: int, dy: int, buttons: int, full: bool, now: float,
                   coalesce_click: bool) -> List[Frame]:
        new = clamp(buttons, 0, 0x1F)
        frames: List[Frame] = []
        if full or not coalesce_click:
            self.pending = 0
        if self.pending:
            if new == 0 and not dx and not dy:
                button, self.pending = self.pending, 0
                frames.append(self._frame("mouse_click", bytes((button,))))
                return frames
            if new != self.pending or dx or dy or now - self.pending_at >= CLICK_DEFER_S:
                self._flush_pending(frames, now)
            else:
                return frames
        if dx or dy:
            for sx, sy in split_relative(dx, dy):
                frames.append(self._frame("mouse_move_rel", struct.pack(">bb", sx, sy)))
        self._buttons(new, full, now, frames, coalesce_click)
        return frames

    # -- decoding -----------------------------------------------------------------------
    def _status_of(self, seq: int, cmd: int, payload: bytes) -> str:
        # A printable command byte must not leak into the status word.
        sent = self._sent_cmd.get(seq)
        if len(payload) > 1 and payload[0] in (sent, cmd):
            stripped = decode_status(payload[1:])
            if re.fullmatch(r"[A-Z][A-Z0-9_]+", stripped):
                return stripped
        return decode_status(payload)

    def feed(self, data: bytes, *, datagram: bool = False) -> List[Reply]:
        replies: List[Reply] = []
        for seq, cmd, payload in self.parser.feed(data, datagram=datagram):
            status = self._status_of(seq, cmd, payload)
            upper = status.upper()
            dup = bool(_DUP.match(status))
            ok = dup or not _FAIL.match(status)
            info: Dict[str, Any] = {"cmd": cmd, "dup": dup, "killed": upper.startswith("KILLED")}
            if upper == "ERR_SEQ_COLLISION":
                info["seq_collision"] = True
            replies.append(Reply(seq, ok, status, payload, info))
        return replies

    def reset_parser(self) -> None:
        self.parser.reset()


def write_verified(path: Path, verified: bool) -> None:
    """Flip the map's "verified" flag, keeping everything else as the user wrote it."""
    path = Path(path)
    with _WRITE_VERIFIED_LOCK:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"{path.name}: expected a command-map JSON object")
        firmware = raw.get("firmware")
        if (not isinstance(firmware, dict) or not firmware
                or not any(k in FIRMWARE_CMDS for k in firmware)
                or not all(isinstance(k, str) for k in firmware)):
            raise ValueError(f"{path.name}: not a command-map JSON object (missing firmware command table)")
        if "verified" in raw and not isinstance(raw["verified"], bool):
            raise ValueError(f"{path.name}: verified field must be a boolean")
        raw["verified"] = bool(verified)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp")
        try:
            tmp.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
            os.replace(tmp, path)
        except OSError:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
