"""Driver interface: turns logical HID operations into wire frames and parses replies."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Hashable, List, Optional, Tuple

# Logical operations the link understands. Arguments:
#   key_report   mods:int, keys:list[int] (<= 6 HID usages)
#   mouse_abs    x:float, y:float (0..1), buttons:int
#   mouse_rel    dx:int, dy:int, buttons:int
#   wheel        v:int, h:int, buttons:int
#   release_all  -
#   ping         -
#   stop         -   (emergency stop; latches the ESP32 kill switch on Pocket HID firmware)
HID_OPS = ("key_report", "mouse_abs", "mouse_rel", "wheel", "release_all")
ALL_OPS = HID_OPS + ("ping", "stop")


@dataclass
class Frame:
    data: bytes
    key: Optional[Hashable]  # reply that acknowledges it; None = no reply expected
    op: str = ""


@dataclass
class Reply:
    key: Hashable
    ok: bool
    status: str
    raw: bytes = b""
    info: Dict[str, Any] = field(default_factory=dict)


class DriverError(Exception):
    """An operation cannot be encoded (unknown command, bad argument)."""


class Driver:
    name = "base"
    label = "Base"

    def ops(self) -> Tuple[str, ...]:
        return ()

    def hid_enabled(self) -> bool:
        return True

    def notice(self) -> str:
        return ""

    def describe(self) -> Dict[str, Any]:
        return {"name": self.name, "label": self.label, "ops": list(self.ops()),
                "hid_enabled": self.hid_enabled(), "notice": self.notice()}

    def encode(self, op: str, **args: Any) -> List[Frame]:
        raise NotImplementedError

    def feed(self, data: bytes, *, datagram: bool = False) -> List[Reply]:
        raise NotImplementedError

    def reset_parser(self) -> None:
        """Drop any partial frame (after a reconnect)."""


def clamp(value: int, lo: int, hi: int) -> int:
    return lo if value < lo else hi if value > hi else value


def split_relative(dx: int, dy: int, limit: int = 127) -> List[Tuple[int, int]]:
    """Split a large relative move into steps that fit a signed 8-bit report."""
    steps: List[Tuple[int, int]] = []
    while True:
        sx = clamp(dx, -limit, limit)
        sy = clamp(dy, -limit, limit)
        steps.append((sx, sy))
        dx -= sx
        dy -= sy
        if dx == 0 and dy == 0:
            return steps
        if len(steps) >= 64:  # 8000+ counts in one event is never a real mouse move
            return steps
