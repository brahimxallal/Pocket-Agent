"""WCH CH9329 serial-to-HID protocol (also spoken by many ESP32 'CH9329 emulator' firmwares).

Frame: 57 AB | ADDR | CMD | LEN | DATA[LEN] | SUM   (SUM = low byte of the sum of all bytes before it)
Replies: CMD|0x80 on success, CMD|0xC0 with an error code on failure.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

from .base import Driver, DriverError, Frame, Reply, clamp, split_relative

HEAD = b"\x57\xab"
CMD_GET_INFO = 0x01
CMD_KB_GENERAL = 0x02
CMD_MS_ABS = 0x04
CMD_MS_REL = 0x05
ABS_MAX = 4095

ERRORS = {
    0x00: "OK",
    0xE1: "ERR_TIMEOUT",
    0xE2: "ERR_HEAD",
    0xE3: "ERR_CMD",
    0xE4: "ERR_SUM",
    0xE5: "ERR_PARAM",
    0xE6: "ERR_OPERATE",
}


def build_frame(cmd: int, data: bytes = b"", addr: int = 0x00) -> bytes:
    if len(data) > 64:
        raise DriverError("CH9329 data is limited to 64 bytes")
    body = HEAD + bytes((addr & 0xFF, cmd & 0xFF, len(data))) + data
    return body + bytes((sum(body) & 0xFF,))


def _i8(value: int) -> int:
    return clamp(int(value), -127, 127) & 0xFF


class Ch9329Driver(Driver):
    name = "ch9329"
    label = "CH9329 compatible"

    def __init__(self, addr: int = 0x00) -> None:
        self.addr = addr & 0xFF
        self.buf = bytearray()
        self.buttons = 0
        self.sum_errors = 0

    def ops(self) -> Tuple[str, ...]:
        return ("key_report", "mouse_abs", "mouse_rel", "wheel", "release_all", "ping", "stop")

    def describe(self) -> Dict[str, Any]:
        info = super().describe()
        info.update({"verified": True, "commands": {"key_report": ["0x02"], "mouse_abs": ["0x04"],
                                                     "mouse_rel": ["0x05"], "ping": ["0x01"]}})
        return info

    def _frame(self, cmd: int, data: bytes, op: str) -> Frame:
        return Frame(build_frame(cmd, data, self.addr), cmd, op)

    def encode(self, op: str, **args: Any) -> List[Frame]:
        buttons = clamp(int(args.get("buttons", 0)), 0, 0x1F) & 0x07  # CH9329 reports 3 buttons
        if op == "key_report":
            keys = [clamp(int(k), 0, 255) for k in list(args.get("keys", []))[:6]]
            data = bytes((clamp(int(args.get("mods", 0)), 0, 255), 0)) + bytes(keys) + bytes(6 - len(keys))
            return [self._frame(CMD_KB_GENERAL, data, op)]
        if op == "mouse_abs":
            x = round(min(max(float(args.get("x", 0.0)), 0.0), 1.0) * ABS_MAX)
            y = round(min(max(float(args.get("y", 0.0)), 0.0), 1.0) * ABS_MAX)
            self.buttons = buttons
            data = bytes((0x02, buttons, x & 0xFF, x >> 8, y & 0xFF, y >> 8, 0))
            return [self._frame(CMD_MS_ABS, data, op)]
        if op == "mouse_rel":
            self.buttons = buttons
            frames = []
            for sx, sy in split_relative(int(args.get("dx", 0)), int(args.get("dy", 0))):
                frames.append(self._frame(CMD_MS_REL, bytes((0x01, buttons, _i8(sx), _i8(sy), 0)), op))
            return frames
        if op == "wheel":
            v = int(args.get("v", 0))
            if v == 0:
                return []
            return [self._frame(CMD_MS_REL, bytes((0x01, buttons, 0, 0, _i8(v))), op)]
        if op in ("release_all", "stop"):
            self.buttons = 0
            return [self._frame(CMD_KB_GENERAL, bytes(8), op),
                    self._frame(CMD_MS_REL, bytes((0x01, 0, 0, 0, 0)), op)]
        if op == "ping":
            return [self._frame(CMD_GET_INFO, b"", op)]
        raise DriverError(f"CH9329 has no {op} command")

    def feed(self, data: bytes, *, datagram: bool = False) -> List[Reply]:
        if datagram:
            self.buf.clear()
        self.buf += data
        replies: List[Reply] = []
        while True:
            start = self.buf.find(HEAD)
            if start < 0:
                keep = 0 if datagram else (1 if self.buf[-1:] == HEAD[:1] else 0)
                del self.buf[: len(self.buf) - keep]
                return replies
            if start:
                del self.buf[:start]
            if len(self.buf) < 5:
                if datagram:
                    self.buf.clear()
                return replies
            length = self.buf[4]
            total = 5 + length + 1
            if len(self.buf) < total:
                if datagram:
                    del self.buf[:1]
                    continue
                return replies
            frame = bytes(self.buf[:total])
            if (sum(frame[:-1]) & 0xFF) != frame[-1]:
                self.sum_errors += 1
                del self.buf[:1]
                continue
            del self.buf[:total]
            cmd = frame[3]
            payload = frame[5:-1]
            original = cmd & 0x3F
            if cmd & 0xC0 == 0xC0:
                code = payload[0] if payload else 0xFF
                replies.append(Reply(original, False, ERRORS.get(code, f"ERR_0x{code:02X}"), payload))
            elif cmd & 0x80:
                info: Dict[str, Any] = {}
                status = "OK"
                if original == CMD_GET_INFO and len(payload) >= 3:
                    info = {"version": payload[0], "usb_connected": bool(payload[1]),
                            "num_lock": bool(payload[2] & 1), "caps_lock": bool(payload[2] & 2),
                            "scroll_lock": bool(payload[2] & 4)}
                    status = "OK" if payload[1] else "OK (target USB not enumerated)"
                elif payload and payload[0] != 0x00:
                    status = ERRORS.get(payload[0], f"ERR_0x{payload[0]:02X}")
                    replies.append(Reply(original, False, status, payload))
                    continue
                replies.append(Reply(original, True, status, payload, info))

    def reset_parser(self) -> None:
        self.buf.clear()
