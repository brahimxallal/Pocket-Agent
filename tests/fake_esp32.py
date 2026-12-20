"""Fake ESP32 v2: a stand-in for the flashed Pocket HID firmware (esp32s3_hid), for tests and for
trying the app without hardware.

It speaks the real press/release protocol (protocol_defs.h, keyboard_contract.h, main.cpp):

    frame   AA 55 | seq16be | cmd | len | payload | crc32be (zlib CRC over everything before it)
    reply   the same frame with cmd|0x80 (0x7F for STOP and for KILLED) and the status text as payload
    cmds    PING 01, RELEASE_ALL 02, STOP 03 (legacy) / FF, KEY_PRESS 10, KEY_RELEASE 11, KEY_TAP 12,
            TYPE_TEXT 13, MOUSE_MOVE_ABS 20, MOUSE_BUTTON 21, MOUSE_CLICK 22, MOUSE_SCROLL 23,
            MOUSE_MOVE_REL 24
    status  OK, STOPPED, KILLED, ERR_CRC, ERR_LEN, ERR_KEYBOARD, ERR_BUSY, ERR_KEY_CAPACITY,
            DUPLICATE_SUPPRESSED

Same order of checks as the firmware: ERR_LEN, ERR_CRC, STOP (always honoured, latches the kill
switch), KILLED once latched, ERR_KEYBOARD for an invalid key payload (before the duplicate check),
the 64-sequence duplicate window (dedup_buffer.h), then the command. Optionally the 500 ms stuck-key
watchdog (watchdog.h) runs too. An unknown opcode is answered OK and does nothing, as the firmware does.

HID state for assertions (all read-only for tests):
    keys         set of held usages, modifiers as 0xE0..0xE7
    report       (modifier byte, keys tuple) as the USB keyboard report
    buttons      mouse button mask held right now
    pos          (x, y) of the absolute pointer, 0..32767
    wheel        list of signed scroll steps
    clicks       list of (x, y, btn) from MOUSE_CLICK / MOUSE_BUTTON action 2 (x, y None = relative)
    moves        list of (x, y) absolute moves;  rel_moves list of (dx, dy)
    key_events   list of ("press"|"release", usage): every change the target sees
    button_events  list of ("press"|"release"|"click", mask, x, y)
    typed        text sent with TYPE_TEXT
    log          executed commands as (name, payload); commands() returns a copy of it
    history      every answered frame as (seq, name, status);  rejected: (name, payload, status)
    violations   protocol misuse worth failing a test for (coordinate above 32767, bad button mask)

Run it on its own:  python tests/fake_esp32.py --port 4210 [--watchdog]
"""

from __future__ import annotations

import argparse
import json
import socket
import struct
import sys
import threading
import time
import zlib
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Set, Tuple

SYNC = b"\xaa\x55"
ABS_MAX = 32767

# Firmware opcodes (protocol_defs.h, enum CommandCode).
HEADER_SYMBOLS: Dict[str, int] = {
    "CMD_PING": 0x01,
    "CMD_RELEASE_ALL": 0x02,
    "CMD_EMERGENCY_STOP_LEGACY": 0x03,
    "CMD_KEY_PRESS": 0x10,
    "CMD_KEY_RELEASE": 0x11,
    "CMD_KEY_TAP": 0x12,
    "CMD_TYPE_TEXT": 0x13,
    "CMD_MOUSE_MOVE_ABS": 0x20,
    "CMD_MOUSE_BUTTON": 0x21,
    "CMD_MOUSE_CLICK": 0x22,
    "CMD_MOUSE_SCROLL": 0x23,
    "CMD_MOUSE_MOVE_REL": 0x24,
    "CMD_EMERGENCY_STOP": 0xFF,
}
# Command name (as logged, and as in the map's "firmware" section) -> header symbol.
NAME_SYMBOLS: Dict[str, str] = {
    "ping": "CMD_PING",
    "release_all": "CMD_RELEASE_ALL",
    "stop_legacy": "CMD_EMERGENCY_STOP_LEGACY",
    "key_press": "CMD_KEY_PRESS",
    "key_release": "CMD_KEY_RELEASE",
    "key_tap": "CMD_KEY_TAP",
    "type_text": "CMD_TYPE_TEXT",
    "mouse_move_abs": "CMD_MOUSE_MOVE_ABS",
    "mouse_button": "CMD_MOUSE_BUTTON",
    "mouse_click": "CMD_MOUSE_CLICK",
    "mouse_scroll": "CMD_MOUSE_SCROLL",
    "mouse_move_rel": "CMD_MOUSE_MOVE_REL",
    "stop": "CMD_EMERGENCY_STOP",
}
DEFAULT_NAMES: Dict[int, str] = {HEADER_SYMBOLS[sym]: name for name, sym in NAME_SYMBOLS.items()}
KEY_NAMES = ("key_press", "key_release", "key_tap")
STOP_NAMES = ("stop", "stop_legacy")


def crc32(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def frame(seq: int, cmd: int, payload: bytes) -> bytes:
    body = SYNC + bytes(((seq >> 8) & 0xFF, seq & 0xFF, cmd & 0xFF, len(payload))) + payload
    return body + struct.pack(">I", crc32(body))


def ack_cmd(cmd: int) -> int:
    """get_ack_cmd() in protocol_defs.h."""
    return 0x7F if cmd == 0xFF else 0x80 | cmd


def reply_frame(seq: int, cmd: int, status: str) -> bytes:
    """What build_ack_frame() sends: KILLED always carries the stop opcode, so the PC latches it."""
    return frame(seq, ack_cmd(0xFF if status == "KILLED" else cmd), status.encode("ascii"))


# -- firmware building blocks, ported from the C++ headers -------------------------------------
class SequenceDeduplicator:
    """dedup_buffer.h: 64-sequence sliding window. A sequence more than 63 behind the newest one
    is treated as stale (duplicate); a jump of 64 or more ahead restarts the window."""

    def __init__(self) -> None:
        self.head = 0
        self.mask = 0
        self.initialized = False

    def is_duplicate(self, seq: int) -> bool:
        seq &= 0xFFFF
        if not self.initialized:
            self.initialized, self.head, self.mask = True, seq, 1
            return False
        diff = (seq - self.head) & 0xFFFF
        if diff >= 0x8000:
            diff -= 0x10000
        if diff == 0:
            return True
        if diff > 0:
            self.mask = ((self.mask << diff) | 1) & 0xFFFFFFFFFFFFFFFF if diff < 64 else 1
            self.head = seq
            return False
        shift = -diff
        if shift < 64:
            bit = 1 << shift
            if self.mask & bit:
                return True
            self.mask |= bit
            return False
        return True


class CommandHistory:
    """command_history.h: bounded per-peer sequence/command/payload history with in-flight tracking."""

    def __init__(self, capacity: int = 32) -> None:
        self.capacity = capacity
        self._entries: List[Dict[str, object]] = [
            {"used": False, "pending": False, "peer": None, "seq": 0, "cmd": 0,
             "payload": b"", "status": "", "revision": 0}
            for _ in range(capacity)
        ]
        self._next_slot = 0

    def begin(self, peer: object, seq: int, cmd: int, payload: bytes) -> Tuple[bool, Optional[Tuple[int, int]], str]:
        seq &= 0xFFFF
        cmd &= 0xFF
        for entry in self._entries:
            if not entry["used"] or entry["peer"] != peer or entry["seq"] != seq:
                continue
            if entry["cmd"] != cmd or entry["payload"] != payload:
                return False, None, "ERR_SEQ_COLLISION"
            return False, None, ("ERR_PENDING" if entry["pending"] else str(entry["status"]))
        slot = None
        for offset in range(self.capacity):
            candidate = (self._next_slot + offset) % self.capacity
            if not self._entries[candidate]["used"] or not self._entries[candidate]["pending"]:
                slot = candidate
                break
        if slot is None:
            return False, None, "ERR_HISTORY_FULL"
        entry = self._entries[slot]
        entry["used"] = True
        entry["pending"] = True
        entry["peer"] = peer
        entry["seq"] = seq
        entry["cmd"] = cmd
        entry["payload"] = bytes(payload)
        entry["status"] = ""
        entry["revision"] = int(entry["revision"]) + 1  # type: ignore[arg-type]
        self._next_slot = (slot + 1) % self.capacity
        return True, (slot, int(entry["revision"])), ""  # type: ignore[arg-type]

    def finish(self, token: Tuple[int, int], status: str) -> bool:
        slot, revision = token
        if not 0 <= slot < self.capacity:
            return False
        entry = self._entries[slot]
        if not entry["used"] or not entry["pending"] or entry["revision"] != revision:
            return False
        entry["status"] = status if len(status) < 32 else "ERR_RESULT"
        entry["pending"] = False
        return True

    def release(self, token: Tuple[int, int]) -> bool:
        """Release a pending slot without caching (used for transient ERR_BUSY before HID execution)."""
        slot, revision = token
        if not 0 <= slot < self.capacity:
            return False
        entry = self._entries[slot]
        if not entry["used"] or not entry["pending"] or entry["revision"] != revision:
            return False
        entry["used"] = False
        entry["pending"] = False
        entry["status"] = ""
        entry["revision"] = int(entry["revision"]) + 1  # type: ignore[arg-type]
        return True

    def cancel_pending(self) -> None:
        for entry in self._entries:
            if entry["used"] and entry["pending"]:
                entry["status"] = "ERR_CANCELLED"
                entry["pending"] = False
                entry["revision"] = int(entry["revision"]) + 1  # type: ignore[arg-type]


class StuckKeyWatchdog:
    """watchdog.h. Every held input counts; any press or feed restarts the timer."""

    def __init__(self, timeout_ms: float = 500.0) -> None:
        self.timeout_ms = timeout_ms
        self.last_activity_ms = 0.0
        self.held = 0

    def on_input_held(self, now_ms: float) -> None:
        self.held += 1
        self.last_activity_ms = now_ms

    def on_input_released(self) -> None:
        if self.held > 0:
            self.held -= 1

    def feed(self, now_ms: float) -> None:
        self.last_activity_ms = now_ms

    def release_all(self) -> None:
        self.held = 0

    def check_timeout(self, now_ms: float) -> bool:
        if self.held == 0:
            return False
        if now_ms - self.last_activity_ms >= self.timeout_ms:
            self.held = 0
            return True
        return False


class Command(NamedTuple):
    key: int
    modifiers: int
    hold_ms: int


class Report(NamedTuple):
    modifiers: int
    keys: Tuple[int, ...]


def valid_usage(key: int) -> bool:
    return 0 < key < 0xA5 or 0xE0 <= key <= 0xE7


def bounded_hold(hold: int) -> int:
    return 35 if hold == 0 else min(hold, 500)


_ASCII_PLAIN = {" ": 0x2C, "'": 0x34, ",": 0x36, "-": 0x2D, ".": 0x37, "/": 0x38, ";": 0x33, "=": 0x2E,
                "[": 0x2F, "\\": 0x31, "]": 0x30, "`": 0x35}
_ASCII_SHIFT = {"!": 0x1E, '"': 0x34, "#": 0x20, "$": 0x21, "%": 0x22, "&": 0x24, "(": 0x26, ")": 0x27,
                "*": 0x25, "+": 0x2E, ":": 0x33, "<": 0x36, ">": 0x37, "?": 0x38, "@": 0x1F, "^": 0x23,
                "_": 0x2D, "{": 0x2F, "|": 0x31, "}": 0x30, "~": 0x35}
_NAMED = {"enter": 0x28, "tab": 0x2B, "backspace": 0x2A, "esc": 0x29, "space": 0x2C, "left": 0x50,
          "right": 0x4F, "up": 0x52, "down": 0x51, "home": 0x4A, "end": 0x4D, "pageup": 0x4B,
          "pagedown": 0x4E, "insert": 0x49, "delete": 0x4C, "capslock": 0x39, "printscreen": 0x46,
          "scrolllock": 0x47, "pause": 0x48, "numlock": 0x53, "ctrl": 0xE0, "shift": 0xE1, "alt": 0xE2,
          "win": 0xE3}
_MOD_TOKENS = {b"ctrl": 1, b"shift": 2, b"alt": 4, b"win": 8}


def ascii_key(value: int) -> Optional[Tuple[int, int]]:
    ch = chr(value)
    if "a" <= ch <= "z":
        return value - 97 + 4, 0
    if "A" <= ch <= "Z":
        return value - 65 + 4, 2
    if "1" <= ch <= "9":
        return value - 49 + 0x1E, 0
    if ch == "0":
        return 0x27, 0
    if ch in _ASCII_PLAIN:
        return _ASCII_PLAIN[ch], 0
    if ch in _ASCII_SHIFT:
        return _ASCII_SHIFT[ch], 2
    return None


def named_key(data: bytes) -> Optional[Tuple[int, int]]:
    if len(data) == 1:
        if data[0] >= 0x80:  # historical cooked-byte packets
            key = data[0] - 0x80 + 0xE0 if data[0] < 0x88 else data[0] - 0x88
            return (key, 0) if valid_usage(key) else None
        return ascii_key(data[0])
    text = data.decode("latin-1")
    if text in _NAMED:
        return _NAMED[text], 0
    if len(data) in (2, 3) and text[0] == "f" and "1" <= text[1] <= "9":
        number = ord(text[1]) - 48
        if len(data) == 3:
            if not "0" <= text[2] <= "9":
                return None
            number = number * 10 + ord(text[2]) - 48
        if number <= 12:
            return 0x39 + number, 0
    return None


def parse_keyboard(name: str, data: bytes) -> Optional[Command]:
    """pockethid_keyboard::parse(): one usage byte, KEY_TAP [usage hold16], or the structured form."""
    length = len(data)
    if length == 1 or (name == "key_tap" and length == 3):
        if not valid_usage(data[0]):
            return None
        hold = bounded_hold((data[1] << 8) | data[2]) if length == 3 else 35
        return Command(data[0], 0, hold)
    if length < 5 or data[0] == 0 or 4 + data[0] + data[1] != length:
        return None
    named = named_key(bytes(data[4:4 + data[0]]))
    if named is None:
        return None
    key, modifiers = named
    if data[1]:
        for token in bytes(data[4 + data[0]:]).split(b","):
            bit = _MOD_TOKENS.get(token)
            if bit is None:
                return None
            modifiers |= bit
    return Command(key, modifiers, bounded_hold((data[2] << 8) | data[3]))


class KeyboardState:
    """keyboard_contract.h State: held keys own the modifiers pressed with them; a report holds
    six keys at most; text typing owns the keyboard."""

    def __init__(self) -> None:
        self.held: Dict[int, int] = {}          # usage -> modifier bits it owns
        self.transient: Dict[int, int] = {}      # usage -> open taps
        self.transient_mods = [0] * 8
        self.text_active = False

    def report(self, include_transient: bool = True) -> Report:
        mods = 0
        for owned in self.held.values():
            mods |= owned
        usages = {u for u in self.held if u < 0xA5}
        if include_transient:
            usages |= {u for u, count in self.transient.items() if count}
            for bit, count in enumerate(self.transient_mods):
                if count:
                    mods |= 1 << bit
        return Report(mods, tuple(sorted(usages)[:6]))

    @staticmethod
    def usages(report: Report) -> Set[int]:
        return {0xE0 + bit for bit in range(8) if report.modifiers & (1 << bit)} | set(report.keys)

    def input_count(self) -> int:
        report = self.report()
        return len(report.keys) + bin(report.modifiers).count("1")

    def has_inputs(self) -> bool:
        return self.input_count() > 0

    def _has_capacity(self, key: int) -> bool:
        if key >= 0xE0 or key in self.held or self.transient.get(key):
            return True
        return len(self.report().keys) < 6

    @staticmethod
    def _mods_for(command: Command) -> int:
        return command.modifiers | ((1 << (command.key - 0xE0)) if command.key >= 0xE0 else 0)

    def press(self, command: Command) -> str:
        if self.text_active:
            return "ERR_BUSY"
        if not valid_usage(command.key):
            return "ERR_KEYBOARD"
        mods = self._mods_for(command)
        if command.key in self.held:
            return "OK" if self.held[command.key] == mods else "ERR_KEYBOARD"
        if not self._has_capacity(command.key):
            return "ERR_KEY_CAPACITY"
        self.held[command.key] = mods
        return "OK"

    def release(self, command: Command) -> str:
        if self.text_active:
            return "ERR_BUSY"
        if not valid_usage(command.key):
            return "ERR_KEYBOARD"
        self.held.pop(command.key, None)
        return "OK"

    def begin_tap(self, command: Command) -> str:
        if self.text_active:
            return "ERR_BUSY"
        if not valid_usage(command.key):
            return "ERR_KEYBOARD"
        if not self._has_capacity(command.key):
            return "ERR_KEY_CAPACITY"
        mods = self._mods_for(command)
        if command.key < 0xA5:
            self.transient[command.key] = self.transient.get(command.key, 0) + 1
        for bit in range(8):
            if mods & (1 << bit):
                self.transient_mods[bit] += 1
        return "OK"

    def finish_tap(self, command: Command) -> None:
        mods = self._mods_for(command)
        if command.key < 0xA5:
            self.transient[command.key] -= 1
        for bit in range(8):
            if mods & (1 << bit):
                self.transient_mods[bit] -= 1

    def release_all(self) -> None:
        self.held.clear()
        self.transient.clear()
        self.transient_mods = [0] * 8
        self.text_active = False


def _s8(value: int) -> int:
    return value - 256 if value > 127 else value


class FakeEsp32:
    def __init__(self, names: Optional[Dict[int, str]] = None, drop_every: int = 0, killed: bool = False,
                 drop_reply_every: int = 0, watchdog: bool = False, watchdog_ms: float = 500.0,
                 clock: Callable[[], float] = time.monotonic, use_history: bool = False) -> None:
        self.names: Dict[int, str] = dict(DEFAULT_NAMES if names is None else names)
        self.drop_every = drop_every              # every Nth datagram is lost on its way in
        self.drop_reply_every = drop_reply_every  # every Nth executed command loses its reply
        self.drop_names: Set[str] = set()         # commands that never arrive (e.g. {"key_release"})
        self.killed = killed
        self.clock = clock
        self.use_history = use_history
        self.watchdog_enabled = watchdog
        self.watchdog = StuckKeyWatchdog(watchdog_ms)
        self.watchdog_trips = 0
        self.lock = threading.RLock()
        self.dedup = SequenceDeduplicator()
        self.cmd_history = CommandHistory()
        self.busy_remaining = 0                   # transient ERR_BUSY count for tests
        self.received = 0
        self.log: List[Tuple[str, bytes]] = []
        self.seqs: List[int] = []                 # sequence number of every entry in log
        self.history: List[Tuple[int, str, str]] = []
        self.rejected: List[Tuple[str, bytes, str]] = []
        self.unknown: List[Tuple[int, bytes]] = []
        self.violations: List[str] = []
        self.kb = KeyboardState()
        self.buttons = 0
        self.pos: Tuple[int, int] = (0, 0)
        self.wheel: List[int] = []
        self.clicks: List[Tuple[Optional[int], Optional[int], int]] = []
        self.moves: List[Tuple[int, int]] = []
        self.rel_moves: List[Tuple[int, int]] = []
        self.key_events: List[Tuple[str, int]] = []
        self.button_events: List[Tuple[str, int, Optional[int], Optional[int]]] = []
        self.taps: List[Tuple[int, int, int]] = []
        self.typed = ""
        self.release_all_count = 0

    # -- state for assertions ---------------------------------------------------------------
    @property
    def report(self) -> Report:
        with self.lock:
            return self.kb.report(include_transient=False)

    @property
    def keys(self) -> Set[int]:
        with self.lock:
            return KeyboardState.usages(self.kb.report(include_transient=False))

    def commands(self, name: Optional[str] = None) -> List[Tuple[str, bytes]]:
        with self.lock:
            return [(n, p) for n, p in self.log if name is None or n == name]

    def count(self, status: str) -> int:
        """How many frames were answered with this status."""
        with self.lock:
            return sum(1 for _, _, s in self.history if s == status)

    def clear_history(self) -> None:
        with self.lock:
            for items in (self.log, self.seqs, self.history, self.rejected, self.unknown, self.violations,
                          self.wheel, self.clicks, self.moves, self.rel_moves, self.key_events,
                          self.button_events, self.taps):
                items.clear()
            self.typed = ""
            self.release_all_count = 0
            self.watchdog_trips = 0

    def prime_dedup(self, seqs: List[int]) -> None:
        """Pretend an earlier session already used these sequence numbers."""
        with self.lock:
            for seq in seqs:
                self.dedup.is_duplicate(seq & 0xFFFF)

    def prime_history(self, seq: int, cmd: int, payload: bytes = b"", status: str = "OK",
                      pending: bool = False, peer: object = (1, "127.0.0.1", 0)) -> Optional[Tuple[int, int]]:
        """Seed one CommandHistory entry (completed or still in-flight pending) for tests."""
        with self.lock:
            ok, token, _ = self.cmd_history.begin(peer, seq, cmd, payload)
            if ok and token is not None and not pending:
                self.cmd_history.finish(token, status)
            return token

    def reset(self) -> None:
        """A power cycle or the BOOT button: kill switch off, nothing held, dedup window empty."""
        with self.lock:
            self._release_all_inputs()
            self.killed = False
            self.dedup = SequenceDeduplicator()
            self.cmd_history = CommandHistory()
            self.busy_remaining = 0
            self.watchdog = StuckKeyWatchdog(self.watchdog.timeout_ms)

    # -- watchdog ---------------------------------------------------------------------------
    def tick(self) -> None:
        """What the firmware's loop() does between frames: run the stuck-key watchdog."""
        with self.lock:
            self._tick()

    def _now_ms(self) -> float:
        return self.clock() * 1000.0

    def _tick(self) -> None:
        if self.watchdog_enabled and self.watchdog.check_timeout(self._now_ms()):
            self.watchdog_trips += 1
            self._release_all_inputs()

    # -- the wire ---------------------------------------------------------------------------
    def handle(self, data: bytes, peer: object = (1, "127.0.0.1", 0)) -> List[bytes]:
        with self.lock:
            self.received += 1
            self._tick()
            if self.drop_every and self.received % self.drop_every == 0:
                return []  # simulated loss
            if len(data) < 10 or data[:2] != SYNC:
                return []
            seq = (data[2] << 8) | data[3]
            cmd, length = data[4], data[5]
            if len(data) != 6 + length + 4:
                return [self._answer(seq, "?", b"", 0xFF, "ERR_LEN")]
            if struct.unpack(">I", data[6 + length:])[0] != crc32(data[:6 + length]):
                return [self._answer(seq, "?", b"", 0xFF, "ERR_CRC")]
            payload = bytes(data[6:6 + length])
            name = self.names.get(cmd, f"0x{cmd:02X}")
            if name in self.drop_names:
                return []
            if name in STOP_NAMES:
                self.killed = True
                self._release_all_inputs()
                if self.use_history:
                    self.cmd_history.cancel_pending()
                return [self._executed(seq, name, payload, cmd, "STOPPED")]
            if self.killed:
                return [self._answer(seq, name, payload, cmd, "KILLED")]
            command = None
            if name in KEY_NAMES:
                command = parse_keyboard(name, payload)
                if command is None:
                    return [self._answer(seq, name, payload, cmd, "ERR_KEYBOARD")]
            if self.use_history:
                execute, token, cached = self.cmd_history.begin(peer, seq, cmd, payload)
                if not execute:
                    if cached == "OK":
                        self.history.append((seq, name, cached))
                        return [reply_frame(seq, cmd, cached)]
                    return [self._answer(seq, name, payload, cmd, cached)]
                assert token is not None
                if self.busy_remaining > 0:
                    self.busy_remaining -= 1
                    self.cmd_history.release(token)
                    return [self._answer(seq, name, payload, cmd, "ERR_BUSY")]
                status = self._execute(cmd, name, payload, command)
                if status == "ERR_BUSY":
                    self.cmd_history.release(token)
                    return [self._answer(seq, name, payload, cmd, status)]
                current = self.cmd_history.finish(token, status)
                final_status = status if current else "ERR_CANCELLED"
                if final_status != "OK":
                    return [self._answer(seq, name, payload, cmd, final_status)]
                reply = self._executed(seq, name, payload, cmd, "OK")
                if self.drop_reply_every and len(self.log) % self.drop_reply_every == 0:
                    return []
                return [reply]
            if self.dedup.is_duplicate(seq):
                return [self._answer(seq, name, payload, cmd, "DUPLICATE_SUPPRESSED")]
            status = self._execute(cmd, name, payload, command)
            if status != "OK":
                return [self._answer(seq, name, payload, cmd, status)]
            reply = self._executed(seq, name, payload, cmd, "OK")
            if self.drop_reply_every and len(self.log) % self.drop_reply_every == 0:
                return []  # executed, but the reply is lost on the way back
            return [reply]

    def _answer(self, seq: int, name: str, payload: bytes, cmd: int, status: str) -> bytes:
        self.history.append((seq, name, status))
        self.rejected.append((name, payload, status))
        return reply_frame(seq, cmd, status)

    def _executed(self, seq: int, name: str, payload: bytes, cmd: int, status: str) -> bytes:
        self.history.append((seq, name, status))
        self.log.append((name, payload))
        self.seqs.append(seq)
        return reply_frame(seq, cmd, status)

    # -- the firmware's actions ---------------------------------------------------------------
    def _note_keys(self, before: Report, after: Report) -> None:
        old, new = KeyboardState.usages(before), KeyboardState.usages(after)
        for usage in sorted(old - new, key=lambda u: (u >= 0xE0, u)):  # keys first, then modifiers
            self.key_events.append(("release", usage))
        for usage in sorted(new - old, key=lambda u: (u < 0xE0, u)):  # modifiers first
            self.key_events.append(("press", usage))

    def _release_all_inputs(self) -> None:
        before = self.kb.report()
        self.kb.release_all()
        self._note_keys(before, self.kb.report())
        if self.buttons:
            self.button_events.append(("release", self.buttons, *self.pos))
        self.buttons = 0
        self.watchdog.release_all()

    def _sync_watchdog(self, before: int, after: int, now: float) -> None:
        for _ in range(before, after):
            self.watchdog.on_input_held(now)
        for _ in range(after, before):
            self.watchdog.on_input_released()

    def _execute_keyboard(self, name: str, command: Command) -> str:
        now = self._now_ms()
        before_count, before = self.kb.input_count(), self.kb.report()
        if name == "key_press":
            status = self.kb.press(command)
        elif name == "key_release":
            status = self.kb.release(command)
        else:
            status = self.kb.begin_tap(command)
        if status != "OK":
            return status
        self._sync_watchdog(before_count, self.kb.input_count(), now)
        if name != "key_release" and self.kb.has_inputs():
            self.watchdog.feed(now)
        self._note_keys(before, self.kb.report())
        if name == "key_tap":  # the hold elapses at once here
            before_count, before = self.kb.input_count(), self.kb.report()
            self.kb.finish_tap(command)
            self._sync_watchdog(before_count, self.kb.input_count(), now)
            self._note_keys(before, self.kb.report())
            self.taps.append((command.key, command.modifiers, command.hold_ms))
        return "OK"

    def _execute(self, cmd: int, name: str, payload: bytes, command: Optional[Command]) -> str:
        now = self._now_ms()
        if command is not None:
            return self._execute_keyboard(name, command)
        if name == "type_text":
            if self.kb.has_inputs() or self.kb.text_active:
                return "ERR_BUSY"
            self.typed += payload.decode("latin-1")
        elif name == "release_all":
            self.release_all_count += 1
            self._release_all_inputs()
        elif name == "mouse_move_abs":
            if len(payload) >= 4:
                x, y = struct.unpack(">HH", payload[:4])
                self._check_abs(x, y)
                self.pos = (x, y)
                self.moves.append(self.pos)
        elif name == "mouse_button":
            if len(payload) >= 2:
                self._mouse_button(payload[0], payload[1], now)
        elif name == "mouse_click":
            if len(payload) >= 5:
                x, y = struct.unpack(">HH", payload[:4])
                self._check_abs(x, y)
                self.pos = (x, y)
                self.moves.append(self.pos)
                self._click(x, y, self._click_button(payload[4]))
            elif len(payload) >= 1:
                self._click(None, None, self._click_button(payload[0]))
        elif name == "mouse_scroll":
            if len(payload) >= 1:
                self.wheel.append(_s8(payload[0]))
        elif name == "mouse_move_rel":
            if len(payload) >= 2:
                self.rel_moves.append((_s8(payload[0]), _s8(payload[1])))
        elif name == "ping":
            pass
        else:
            self.unknown.append((cmd, payload))  # the firmware answers OK and does nothing
        return "OK"

    @staticmethod
    def _click_button(raw: int) -> int:
        return 2 if raw == 2 else 4 if raw == 4 else 1  # anything else is the left button

    def _check_abs(self, x: int, y: int) -> None:
        if x > ABS_MAX or y > ABS_MAX:
            self.violations.append(f"absolute move ({x}, {y}) is above {ABS_MAX}")

    def _click(self, x: Optional[int], y: Optional[int], button: int) -> None:
        self.clicks.append((x, y, button))
        self.button_events.append(("click", button, x, y))

    def _mouse_button(self, mask: int, action: int, now: float) -> None:
        if mask == 0 or mask > 0x1F:
            self.violations.append(f"button mask 0x{mask:02X}")
        x, y = self.pos
        before = self.buttons
        if action == 0:
            changed = mask & self.buttons
            self.buttons &= ~mask
            if changed:
                self.button_events.append(("release", changed, x, y))
            self._sync_watchdog(bin(before).count("1"), bin(self.buttons).count("1"), now)
        elif action == 1:
            changed = mask & ~self.buttons
            self.buttons |= mask
            if changed:
                self.button_events.append(("press", changed, x, y))
            self._sync_watchdog(bin(before).count("1"), bin(self.buttons).count("1"), now)
            if self.buttons:
                self.watchdog.feed(now)
        elif action == 2:
            self._click(x, y, mask)


class FakeEsp32Udp(threading.Thread):
    def __init__(self, device: FakeEsp32, port: int = 0, delay_ms: float = 0.0) -> None:
        super().__init__(daemon=True)
        self.device = device
        self.delay = delay_ms / 1000.0
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", port))
        self.port = self.sock.getsockname()[1]
        self.running = True

    def run(self) -> None:
        self.sock.settimeout(0.05)
        while self.running:
            try:
                data, addr = self.sock.recvfrom(2048)
            except socket.timeout:
                self.device.tick()  # the firmware's watchdog runs while the line is quiet
                continue
            except OSError:
                return
            replies = (self.device.handle(data, peer=(1, addr[0], addr[1]))
                       if self.device.use_history else self.device.handle(data))
            for reply in replies:
                if self.delay:
                    time.sleep(self.delay)
                try:
                    self.sock.sendto(reply, addr)
                except OSError:
                    return  # stopped

    def stop(self) -> None:
        self.running = False
        self.sock.close()


def _resolve(spec: object) -> Optional[int]:
    if isinstance(spec, bool):
        return None
    if isinstance(spec, int):
        return spec & 0xFF
    if isinstance(spec, str):
        text = spec.strip()
        if text.lower().startswith("0x"):
            try:
                return int(text, 16) & 0xFF
            except ValueError:
                return None
        if text.isdigit():
            return int(text) & 0xFF
        return HEADER_SYMBOLS.get(text)
    return None


def names_from_map(path: Path) -> Dict[int, str]:
    """{opcode: command name} from the map's "firmware" section ("CMD_*" names or numbers).
    Entries the map does not list keep the flashed firmware's value."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{Path(path).name}: expected a JSON object")
    firmware = raw.get("firmware")
    if firmware is None and "commands" in raw:
        raise ValueError(f"{Path(path).name}: report-style map; the fake ESP32 v2 needs a 'firmware' section")
    firmware = firmware if isinstance(firmware, dict) else {}
    names: Dict[int, str] = {}
    for name, symbol in NAME_SYMBOLS.items():
        code = _resolve(firmware.get(name)) if name in firmware else None
        names[HEADER_SYMBOLS[symbol] if code is None else code] = name
    return names


def describe(name: str, payload: bytes) -> str:
    """A readable line for the command-line view."""
    try:
        if name in ("key_press", "key_release") and len(payload) == 1:
            return f"usage 0x{payload[0]:02X}"
        if name == "mouse_move_abs" and len(payload) >= 4:
            return "x=%d y=%d" % struct.unpack(">HH", payload[:4])
        if name == "mouse_click" and len(payload) >= 5:
            return "x=%d y=%d btn=%d" % (*struct.unpack(">HH", payload[:4]), payload[4])
        if name == "mouse_button" and len(payload) >= 2:
            return f"mask=0x{payload[0]:02X} {('release', 'press', 'click')[min(payload[1], 2)]}"
        if name in ("mouse_scroll", "mouse_move_rel"):
            return " ".join(str(_s8(b)) for b in payload)
        if name == "type_text":
            return repr(payload.decode("latin-1"))
    except (struct.error, IndexError):
        pass
    return payload.hex(" ")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--port", type=int, default=4210)
    parser.add_argument("--map", type=Path, default=Path(__file__).with_name("test_map.json"))
    parser.add_argument("--watchdog", action="store_true", help="release held inputs after 500 ms silence")
    parser.add_argument("--killed", action="store_true", help="start with the kill switch latched")
    args = parser.parse_args(argv)
    device = FakeEsp32(names_from_map(args.map), killed=args.killed, watchdog=args.watchdog)
    server = FakeEsp32Udp(device, args.port)
    server.start()
    print(f"Fake ESP32 v2 listening on 127.0.0.1:{server.port} (Ctrl+C to stop)")
    seen = 0
    try:
        while True:
            time.sleep(0.2)
            log = device.commands()
            for name, payload in log[seen:]:
                print(f"{name:15s} {describe(name, payload)}")
            seen = len(log)
    except KeyboardInterrupt:
        server.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
