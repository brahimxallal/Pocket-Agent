"""Read numeric constants from the ESP32 firmware headers on this PC.

Only protocol_defs.h and net_config.h are read. wifi_config.h (Wi-Fi password) is never opened.
"""

from __future__ import annotations

import ipaddress
import re
from pathlib import Path
from typing import Dict, List

_INT = r"(0[xX][0-9a-fA-F]+|0[bB][01]+|\d+)[uUlL]*"
_DEFINE = re.compile(
    r"^[ \t]*#[ \t]*define[ \t]+([A-Za-z_]\w*)[ \t]+\(?[ \t]*(?:\([ \t]*\w+[ \t]*\)[ \t]*)?"
    + _INT + r"[ \t]*\)?[ \t]*$",
    re.MULTILINE,
)
_DEFINE_STR = re.compile(r'^[ \t]*#[ \t]*define[ \t]+([A-Za-z_]\w*)[ \t]+"([^"\n]*)"', re.MULTILINE)
_CONST = re.compile(
    r"\b(?:static\s+)?(?:inline\s+)?(?:constexpr|const)\s+(?:static\s+)?"
    r"(?:unsigned\s+|signed\s+)?(?:std::)?(?:u?int(?:8|16|32|64)_t|int|unsigned|char|long|short|"
    r"byte|size_t|uint|uint8|uint16)\s+([A-Za-z_]\w*)\s*(?:=\s*|\{\s*)" + _INT + r"\s*\}?\s*;"
)
_CONST_STR = re.compile(
    r"\b(?:static\s+)?(?:constexpr|const)\s+char\s*(?:\*\s*(?:const\s*)?)?([A-Za-z_]\w*)\s*(?:\[\s*\])?"
    r"\s*=\s*\"([^\"\n]*)\"\s*;"
)
_ENUM_BLOCK = re.compile(r"\benum\b[^{;]*\{([^}]*)\}", re.DOTALL)
_ENUM_ENTRY = re.compile(r"([A-Za-z_]\w*)\s*=\s*" + _INT)
_IPADDR = re.compile(
    r"IPAddress\s+([A-Za-z_]\w*)\s*[({]\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*[)}]"
)
_IPADDR_DEFINE = re.compile(
    r"^[ \t]*#[ \t]*define[ \t]+([A-Za-z_]\w*)[ \t]+IPAddress[ \t]*\([ \t]*(\d{1,3})[ \t]*,"
    r"[ \t]*(\d{1,3})[ \t]*,[ \t]*(\d{1,3})[ \t]*,[ \t]*(\d{1,3})[ \t]*\)",
    re.MULTILINE,
)

_NOT_DEVICE_IP = re.compile(r"GATEWAY|GW|SUBNET|MASK|DNS|BROADCAST|HOST_PC|PC_IP|SERVER", re.I)


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.DOTALL)
    return re.sub(r"//[^\n]*", "", text)


def _to_int(literal: str) -> int:
    literal = literal.rstrip("uUlL")
    if literal[:2] in ("0x", "0X"):
        return int(literal, 16)
    if literal[:2] in ("0b", "0B"):
        return int(literal, 2)
    return int(literal, 10)


def parse_header(text: str) -> Dict[str, Dict[str, object]]:
    """Return {"ints": {...}, "strings": {...}, "ips": {...}} for one header's source."""
    clean = _strip_comments(text)
    ints: Dict[str, int] = {}
    strings: Dict[str, str] = {}
    ips: Dict[str, str] = {}
    for name, value in _DEFINE.findall(clean):
        ints[name] = _to_int(value)
    for name, value in _CONST.findall(clean):
        ints.setdefault(name, _to_int(value))
    for block in _ENUM_BLOCK.findall(clean):
        for name, value in _ENUM_ENTRY.findall(block):
            ints.setdefault(name, _to_int(value))
    for name, value in _DEFINE_STR.findall(clean):
        strings[name] = value
    for name, value in _CONST_STR.findall(clean):
        strings.setdefault(name, value)
    for pattern in (_IPADDR, _IPADDR_DEFINE):
        for name, a, b, c, d in pattern.findall(clean):
            octets = [int(a), int(b), int(c), int(d)]
            if all(0 <= o <= 255 for o in octets):
                ips[name] = ".".join(str(o) for o in octets)
    for name, value in strings.items():
        try:
            ipaddress.IPv4Address(value)
            ips.setdefault(name, value)
        except ValueError:
            pass
    return {"ints": ints, "strings": strings, "ips": ips}


def read_firmware(firmware_dir: str) -> Dict[str, object]:
    """Constants and connection hints from <firmware_dir>/include/{protocol_defs,net_config}.h."""
    info: Dict[str, object] = {
        "dir": firmware_dir,
        "found": [],
        "missing": [],
        "ints": {},
        "commands": {},
        "sync": None,
        "ip_candidates": [],
        "port_candidates": [],
        "host_candidates": [],
        "error": "",
    }
    if not firmware_dir:
        info["error"] = "No firmware folder set."
        return info
    base = Path(firmware_dir)
    ints: Dict[str, int] = {}
    strings: Dict[str, str] = {}
    ips: Dict[str, str] = {}
    for name in ("protocol_defs.h", "net_config.h"):
        candidates = [base / "include" / name, base / name]
        path = next((p for p in candidates if p.is_file()), None)
        if path is None:
            info["missing"].append(name)  # type: ignore[union-attr]
            continue
        try:
            parsed = parse_header(path.read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            info["error"] = f"Could not read {path}: {exc}"
            continue
        info["found"].append(str(path))  # type: ignore[union-attr]
        ints.update(parsed["ints"])  # type: ignore[arg-type]
        strings.update(parsed["strings"])  # type: ignore[arg-type]
        ips.update(parsed["ips"])  # type: ignore[arg-type]
    info["ints"] = ints
    info["commands"] = {k: v for k, v in ints.items() if k.startswith("CMD_")}
    if "SYNC_0" in ints and "SYNC_1" in ints:
        info["sync"] = [ints["SYNC_0"] & 0xFF, ints["SYNC_1"] & 0xFF]
    info["ip_candidates"] = sorted(
        ({"name": k, "value": v} for k, v in ips.items() if not _NOT_DEVICE_IP.search(k)),
        key=lambda item: item["name"],
    )
    ports: List[Dict[str, object]] = []
    for key, value in ints.items():
        upper = key.upper()
        if "PORT" in upper and 1 <= value <= 65535 and "OTA" not in upper and "SERIAL" not in upper:
            ports.append({"name": key, "value": value, "udp": "UDP" in upper})
    ports.sort(key=lambda item: (not item["udp"], item["name"]))
    info["port_candidates"] = ports
    info["host_candidates"] = sorted(
        ({"name": k, "value": v} for k, v in strings.items()
         if ("HOST" in k.upper() or "MDNS" in k.upper()) and re.fullmatch(r"[A-Za-z0-9.\-]{1,63}", v)
         and not _NOT_DEVICE_IP.search(k)),
        key=lambda item: item["name"],
    )
    return info
