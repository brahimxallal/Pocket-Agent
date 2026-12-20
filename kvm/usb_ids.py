"""Tell the project's boards apart by their USB vendor and product IDs.

Shared by the desktop link (kvm/transports.py) and the firmware helper (pocket_setup.py), so it
uses the standard library only and Python 3.8 syntax. Nothing here opens a port.

Kinds:
    "uart"        a USB-to-UART bridge or the ESP32-S3's own USB serial: the wired build's link
                  to the controller, and the port that flashes an ESP32-S3
    "promicro8"   SparkFun Pro Micro 3.3 V / 8 MHz (PIDs 0x9203 bootloader, 0x9204 sketch)
    "promicro16"  SparkFun Pro Micro 5 V / 16 MHz (PIDs 0x9205 bootloader, 0x9206 sketch)
    "atmega32u4"  an ATmega32U4 board whose IDs don't say its clock (Leonardo IDs, clones)
    ""            anything else

A Pro Micro's sketch PID comes from the firmware that was last flashed; the bootloader PID is
the factory one. Neither ever decides between two boards: callers pick a port only when exactly
one fits.
"""
from __future__ import annotations

import re

ESPRESSIF = 0x303A
SPARKFUN = 0x1B4F
ARDUINO = 0x2341
ARDUINO_ORG = 0x2A03

UART_BRIDGES = {
    ESPRESSIF: "Espressif USB",
    0x10C4: "Silicon Labs CP210x",
    0x1A86: "WCH CH340/CH343",
    0x0403: "FTDI",
}

# (vid, pid) -> (kind, label, bootloader)
BOARDS = {
    (SPARKFUN, 0x9203): ("promicro8", "Pro Micro 3.3 V / 8 MHz (bootloader)", True),
    (SPARKFUN, 0x9204): ("promicro8", "Pro Micro 3.3 V / 8 MHz", False),
    (SPARKFUN, 0x9205): ("promicro16", "Pro Micro 5 V / 16 MHz (bootloader)", True),
    (SPARKFUN, 0x9206): ("promicro16", "Pro Micro 5 V / 16 MHz", False),
    (ARDUINO, 0x0036): ("atmega32u4", "Leonardo-compatible board (bootloader)", True),
    (ARDUINO, 0x8036): ("atmega32u4", "Leonardo-compatible board", False),
    (ARDUINO, 0x0037): ("atmega32u4", "Arduino Micro (bootloader)", True),
    (ARDUINO, 0x8037): ("atmega32u4", "Arduino Micro", False),
    (ARDUINO_ORG, 0x0036): ("atmega32u4", "Leonardo-compatible board (bootloader)", True),
    (ARDUINO_ORG, 0x8036): ("atmega32u4", "Leonardo-compatible board", False),
}

PRO_MICRO_KINDS = ("promicro8", "promicro16", "atmega32u4")
PRO_MICRO_ENVS = {"promicro8": "promicro8", "promicro16": "promicro16"}

_HWID = re.compile(r"VID[:_]PID=([0-9A-Fa-f]{4}):([0-9A-Fa-f]{4})")


def classify(vid, pid):
    """{"kind", "label", "bootloader"} for one USB device; kind "" when it isn't one of ours."""
    if vid is None:
        return {"kind": "", "label": "", "bootloader": False}
    board = BOARDS.get((vid, pid))
    if board is not None:
        return {"kind": board[0], "label": board[1], "bootloader": board[2]}
    if vid == SPARKFUN:
        # Another SparkFun board: its clock is unknown, so it never picks an environment.
        return {"kind": "atmega32u4", "label": "SparkFun board %04X" % (pid or 0), "bootloader": False}
    if vid in UART_BRIDGES:
        return {"kind": "uart", "label": UART_BRIDGES[vid], "bootloader": False}
    return {"kind": "", "label": "", "bootloader": False}


def parse_hwid(text):
    """(vid, pid) from a pyserial or PlatformIO hwid such as 'USB VID:PID=1B4F:9206 SER=...'."""
    match = _HWID.search(text or "")
    if not match:
        return None, None
    return int(match.group(1), 16), int(match.group(2), 16)


def only(items):
    """The single item, or None when there are none or several (never guess between them)."""
    items = list(items)
    return items[0] if len(items) == 1 else None
