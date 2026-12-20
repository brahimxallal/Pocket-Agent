"""Protocol drivers for the ESP32 HID link."""

from __future__ import annotations

from typing import Any, Dict, Optional, Tuple

from .pockethid import PocketHidDriver, load_map
from .base import ALL_OPS, HID_OPS, Driver, DriverError, Frame, Reply
from .ch9329 import Ch9329Driver

LABELS = {"pockethid": "Pocket HID ESP32 (AA 55 + CRC32)", "ch9329": "CH9329 compatible"}

__all__ = [
    "ALL_OPS", "HID_OPS", "Driver", "DriverError", "Frame", "Reply", "PocketHidDriver",
    "Ch9329Driver", "make_driver", "LABELS",
]


def make_driver(protocol: str, map_path, header_ints: Optional[Dict[str, int]],
                seq_start: int) -> Tuple[Optional[Driver], str]:
    """Build the driver for a protocol. Returns (driver, error_text)."""
    if protocol == "ch9329":
        return Ch9329Driver(), ""
    if protocol == "pockethid":
        try:
            cmd_map: Dict[str, Any] = load_map(map_path)
        except FileNotFoundError:
            return None, f"Command map not found: {map_path}"
        except (OSError, ValueError, DriverError) as exc:
            return None, f"Command map could not be read: {exc}"
        try:
            return PocketHidDriver(cmd_map, header_ints or {}, seq_start, str(map_path)), ""
        except DriverError as exc:
            return None, f"Command map is invalid: {exc}"
    return None, f"Unknown protocol {protocol!r}"
