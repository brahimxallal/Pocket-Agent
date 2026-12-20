"""Fill in an empty ESP32 link on first start, from what this PC can see without sending anything.

Rules (each one only fills a field that is still empty; a saved choice is never changed):

* Nothing set yet and exactly one serial port looks like an ESP32 link (a CP210x, CH34x, FTDI
  or Espressif USB serial port): use USB serial on that port at the saved baud (921600 for the
  bundled firmware). Two or more such ports: no choice is made.
* Otherwise, on Wi-Fi: the UDP port comes from the firmware headers when they name exactly one
  UDP port, and with the bundled firmware folder the address is its mDNS name, pocket-hid.local
  (OTA_HOSTNAME in firmware/esp32s3_hid/include/wifi_config_defaults.h; mDNS starts on every
  boot in main.cpp). A board provisioned with another name or a static IP still needs its address.

This module only plans. kvm/server.py applies the plan through Config.update, which validates
and saves config.json, and the link opens as it would after the user typed the same values.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .config import APP_DIR
from .transports import pick_link_port

BUNDLED_FIRMWARE_DIR = APP_DIR / "firmware" / "esp32s3_hid"
BUNDLED_MDNS_HOST = "pocket-hid.local"


def _same_dir(a: str, b: Path) -> bool:
    if not a:
        return False
    try:
        return os.path.normcase(str(Path(a).resolve())) == os.path.normcase(str(b.resolve()))
    except (OSError, ValueError):
        return False


def is_bundled_firmware(firmware_dir: str) -> bool:
    return _same_dir(firmware_dir, BUNDLED_FIRMWARE_DIR)


def _udp_port(firmware: Dict[str, Any]) -> int:
    udp = [p for p in firmware.get("port_candidates") or [] if p.get("udp")]
    values = {int(p["value"]) for p in udp}
    return values.pop() if len(values) == 1 else 0


def plan_link(link: Dict[str, Any], ports: List[Dict[str, object]], has_pyserial: bool,
              firmware: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """(changes for Config.update(link=...), one plain note per change). Empty when nothing to do."""
    if link.get("protocol") != "pockethid":
        return {}, []
    unset = not link.get("udp_host") and not link.get("udp_port") and not link.get("serial_port")
    changes: Dict[str, Any] = {}
    notes: List[str] = []
    port = pick_link_port(ports) if has_pyserial else ""
    if unset and port:
        changes = {"transport": "serial", "serial_port": port}
        notes.append(f"Found one ESP32 serial port, {port}, and chose USB serial at "
                     f"{link.get('serial_baud')} baud.")
        return changes, notes
    if link.get("transport") == "serial" and not link.get("serial_port") and port:
        changes["serial_port"] = port
        notes.append(f"Found one ESP32 serial port, {port}, and chose it.")
        return changes, notes
    if link.get("transport") != "udp":
        return changes, notes
    if not link.get("udp_port"):
        udp_port = _udp_port(firmware)
        if udp_port:
            changes["udp_port"] = udp_port
            notes.append(f"UDP port {udp_port} comes from the firmware headers.")
    if not link.get("udp_host") and is_bundled_firmware(str(link.get("firmware_dir") or "")):
        changes["udp_host"] = BUNDLED_MDNS_HOST
        notes.append(f"Trying the bundled firmware's network name, {BUNDLED_MDNS_HOST}. Enter the "
                     "ESP32's IP address instead if your board uses another name.")
    return changes, notes
