"""Minimal RFC 6455 WebSocket (server side) for the local UI connection."""

from __future__ import annotations

import base64
import hashlib
import os
import socket
import struct
import threading
from typing import BinaryIO, Optional, Union

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_MESSAGE = 1 << 20  # 1 MiB: far above any UI message (type-text sends at most ~200 KB)

OP_CONT, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA


def set_send_timeout(sock: socket.socket, timeout_s: float) -> None:
    """Apply a bounded OS-level SO_SNDTIMEO without altering recv() blocking behavior."""
    if timeout_s <= 0:
        return
    if os.name == "nt":
        ms = max(1, int(round(timeout_s * 1000.0)))
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("I", ms))
    else:
        sec = int(timeout_s)
        usec = int(round((timeout_s - sec) * 1_000_000))
        if sec == 0 and usec == 0:
            usec = 1000
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDTIMEO, struct.pack("ll", sec, usec))


class WSClosed(Exception):
    pass


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")


def valid_client_key(key: Optional[str]) -> bool:
    if not key:
        return False
    try:
        return len(base64.b64decode(key, validate=True)) == 16
    except (ValueError, TypeError):
        return False


def encode_frame(opcode: int, payload: bytes, fin: bool = True, mask: Optional[bytes] = None) -> bytes:
    head = bytearray([(0x80 if fin else 0) | opcode])
    length = len(payload)
    mask_bit = 0x80 if mask else 0
    if length < 126:
        head.append(mask_bit | length)
    elif length < 1 << 16:
        head.append(mask_bit | 126)
        head += struct.pack("!H", length)
    else:
        head.append(mask_bit | 127)
        head += struct.pack("!Q", length)
    if mask:
        head += mask
        payload = _xor(payload, mask)
    return bytes(head) + payload


def _xor(data: bytes, mask: bytes) -> bytes:
    if not data:
        return data
    n = len(data)
    key = (mask * (n // 4 + 1))[:n]
    return (int.from_bytes(data, "big") ^ int.from_bytes(key, "big")).to_bytes(n, "big")


class WebSocket:
    def __init__(self, rfile: BinaryIO, wfile: BinaryIO, max_message: int = MAX_MESSAGE,
                 sock: Optional[socket.socket] = None) -> None:
        self.rfile = rfile
        self.wfile = wfile
        self.max_message = max_message  # screen frames relayed by the UI need more than 1 MiB
        self._sock = sock
        self._send_lock = threading.Lock()
        self.closed = False

    def _read(self, n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = self.rfile.read(n - len(data))
            if not chunk:
                raise WSClosed("connection closed")
            data += chunk
        return data

    def _read_frame(self):
        b1, b2 = self._read(2)
        fin = bool(b1 & 0x80)
        if b1 & 0x70:
            self.close(1002)
            raise WSClosed("reserved bits set")
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._read(2))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._read(8))[0]
        if not masked:
            self.close(1002)
            raise WSClosed("client frames must be masked")
        if length > self.max_message:
            self.close(1009)
            raise WSClosed("message too big")
        if opcode >= 0x8 and (length > 125 or not fin):
            self.close(1002)
            raise WSClosed("bad control frame")
        mask = self._read(4)
        payload = _xor(self._read(length), mask)
        return fin, opcode, payload

    def recv(self) -> Union[str, bytes]:
        """Next text or binary message. Answers pings; raises WSClosed on close."""
        fragments = []
        message_op = None
        total = 0
        while True:
            fin, opcode, payload = self._read_frame()
            if opcode == OP_PING:
                self._send(OP_PONG, payload)
                continue
            if opcode == OP_PONG:
                continue
            if opcode == OP_CLOSE:
                code = struct.unpack("!H", payload[:2])[0] if len(payload) >= 2 else 1000
                self.close(code if code in (1000, 1001) else 1000)
                raise WSClosed(f"closed by peer ({code})")
            if opcode in (OP_TEXT, OP_BINARY):
                if message_op is not None:
                    self.close(1002)
                    raise WSClosed("new message inside a fragmented one")
                message_op = opcode
            elif opcode == OP_CONT:
                if message_op is None:
                    self.close(1002)
                    raise WSClosed("continuation without a message")
            else:
                self.close(1002)
                raise WSClosed(f"unknown opcode {opcode}")
            fragments.append(payload)
            total += len(payload)
            if total > self.max_message:
                self.close(1009)
                raise WSClosed("message too big")
            if fin:
                data = b"".join(fragments)
                if message_op == OP_TEXT:
                    try:
                        return data.decode("utf-8")
                    except UnicodeDecodeError:
                        self.close(1007)
                        raise WSClosed("invalid UTF-8") from None
                return data

    def _send(self, opcode: int, payload: bytes) -> None:
        frame = encode_frame(opcode, payload)
        with self._send_lock:
            if self.closed and opcode != OP_CLOSE:
                raise WSClosed("closed")
            try:
                self.wfile.write(frame)
                self.wfile.flush()
            except (OSError, ValueError) as exc:
                self.closed = True
                if self._sock is not None:
                    try:
                        self._sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                raise WSClosed(str(exc)) from None

    def send_text(self, text: str) -> None:
        self._send(OP_TEXT, text.encode("utf-8"))

    def send_binary(self, data: bytes) -> None:
        self._send(OP_BINARY, data)

    def close(self, code: int = 1000) -> None:
        frame = encode_frame(OP_CLOSE, struct.pack("!H", code))
        with self._send_lock:
            if self.closed:
                return
            self.closed = True
            try:
                self.wfile.write(frame)
                self.wfile.flush()
            except (OSError, ValueError):
                pass
