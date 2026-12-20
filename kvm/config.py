"""Settings stored in config.json next to the app (or in %APPDATA%\\LocalKVM if read-only)."""

from __future__ import annotations

import copy
import ipaddress
import json
import os
import re
import secrets
import threading
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

APP_DIR = Path(__file__).resolve().parent.parent

PROTOCOLS = ("pockethid", "ch9329")
TRANSPORTS = ("udp", "serial")
BAUDS = (9600, 19200, 38400, 57600, 115200, 230400, 460800, 921600, 1000000, 2000000)

LAYOUTS = ("us", "fr")
SPEEDS = ("fast", "normal", "careful")

DEFAULTS: Dict[str, Any] = {
    "version": 1,
    "port": 8766,
    "browser": "auto",  # auto | edge | chrome | default
    "link": {
        "protocol": "pockethid",
        "transport": "udp",
        "udp_host": "",
        "udp_port": 0,
        "serial_port": "",
        "serial_baud": 921600,
        "map_file": "protocol/pockethid_map.json",
        "firmware_dir": str(APP_DIR / "firmware" / "esp32s3_hid"),
    },
    "timing": {
        "ack_timeout_ms": 60,
        "max_retries": 4,
        "keepalive_ms": 200,
        "ping_ms": 1000,
    },
    "agent": {
        "enabled": True,              # the /api/agent/v1 API and the /agent console
        "auto_pause_on_human": True,  # human keys/buttons/wheel pause an active agent
        "observation_ttl_s": 30,     # maximum age of a supplied coordinate observation
        "typing_layout": "us",        # keyboard layout of the target PC for typed text
        "typing_speed": "normal",
        "max_text_chars": 5000,
    },
}

_HOST_RE = re.compile(r"^[A-Za-z0-9.\-]{1,253}$")


class ConfigError(ValueError):
    """A setting is out of range or malformed; the message is shown to the user."""


def _int(value: Any, name: str, lo: int, hi: int) -> int:
    if isinstance(value, bool):
        raise ConfigError(f"{name} must be a number")
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ConfigError(f"{name} must be a number") from None
    if not lo <= number <= hi:
        raise ConfigError(f"{name} must be between {lo} and {hi}")
    return number


def _str(value: Any, name: str, max_len: int = 260) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ConfigError(f"{name} must be text")
    value = value.strip()
    if len(value) > max_len:
        raise ConfigError(f"{name} is too long")
    return value


def _within_root(target: Path, root: Path) -> bool:
    try:
        t = os.path.normcase(str(target.resolve()))
        r = os.path.normcase(str(root.resolve()))
        return os.path.commonpath([r, t]) == r
    except (OSError, ValueError):
        return False


def _validate_confined_path(value: str, name: str, allowed_roots: Tuple[Path, ...],
                            *, allow_empty: bool = False, is_map: bool = False) -> str:
    if not value:
        if allow_empty:
            return ""
        raise ConfigError(f"{name} is required")
    if "\x00" in value or value.startswith(("\\\\", "//")):
        raise ConfigError(f"{name} must be a local path inside the application or config directory")
    candidate = Path(value)
    resolved_base = candidate if candidate.is_absolute() else (APP_DIR / candidate)
    try:
        resolved = resolved_base.resolve()
    except OSError:
        raise ConfigError(f"{name} is not a valid path") from None
    if not any(_within_root(resolved, root) for root in allowed_roots):
        raise ConfigError(f"{name} must stay inside the application or config directory")
    if is_map:
        if resolved.suffix.lower() != ".json" or resolved.name.lower() in ("config.json", "state.json"):
            raise ConfigError(f"{name} must be a command-map .json file")
    return value


def validate_link(raw: Dict[str, Any], base: Dict[str, Any],
                  allowed_roots: Optional[Tuple[Path, ...]] = None) -> Dict[str, Any]:
    link = copy.deepcopy(base)
    if not isinstance(raw, dict):
        raise ConfigError("link settings must be an object")
    roots = allowed_roots if allowed_roots is not None else (APP_DIR.resolve(),)
    if "protocol" in raw:
        if raw["protocol"] not in PROTOCOLS:
            raise ConfigError("Unknown protocol")
        link["protocol"] = raw["protocol"]
    if "transport" in raw:
        if raw["transport"] not in TRANSPORTS:
            raise ConfigError("Unknown transport")
        link["transport"] = raw["transport"]
    if "udp_host" in raw:
        host = _str(raw["udp_host"], "ESP32 address", 253)
        if host and not _HOST_RE.match(host):
            raise ConfigError("ESP32 address must be an IP address or a host name")
        if host and re.fullmatch(r"[0-9.]+", host):
            try:
                ipaddress.IPv4Address(host)
            except ValueError:
                raise ConfigError("ESP32 address is not a valid IPv4 address") from None
        link["udp_host"] = host
    if "udp_port" in raw:
        link["udp_port"] = _int(raw["udp_port"] or 0, "UDP port", 0, 65535)
    if "serial_port" in raw:
        link["serial_port"] = _str(raw["serial_port"], "Serial port", 120)
    if "serial_baud" in raw:
        baud = _int(raw["serial_baud"], "Baud rate", 300, 4_000_000)
        link["serial_baud"] = baud
    if "map_file" in raw:
        map_file = _str(raw["map_file"], "Command map file") or base["map_file"]
        link["map_file"] = _validate_confined_path(map_file, "Command map file", roots, is_map=True)
    if "firmware_dir" in raw:
        fw_dir = _str(raw["firmware_dir"], "Firmware folder")
        link["firmware_dir"] = _validate_confined_path(fw_dir, "Firmware folder", roots, allow_empty=True)
    return link


def validate_timing(raw: Dict[str, Any], base: Dict[str, Any]) -> Dict[str, Any]:
    timing = copy.deepcopy(base)
    if not isinstance(raw, dict):
        raise ConfigError("timing settings must be an object")
    limits = {
        "ack_timeout_ms": (5, 2000),
        "max_retries": (0, 20),
        "keepalive_ms": (50, 400),
        "ping_ms": (200, 10000),
    }
    for key, (lo, hi) in limits.items():
        if key in raw:
            timing[key] = _int(raw[key], key, lo, hi)
    return timing


def validate_agent(raw: Dict[str, Any], base: Dict[str, Any]) -> Dict[str, Any]:
    agent = copy.deepcopy(base)
    agent.pop("supervised_mode", None)  # retired setting; existing config files remain compatible
    if not isinstance(raw, dict):
        raise ConfigError("agent settings must be an object")
    for key in ("enabled", "auto_pause_on_human"):
        if key in raw:
            if not isinstance(raw[key], bool):
                raise ConfigError(f"{key} must be true or false")
            agent[key] = raw[key]
    if "observation_ttl_s" in raw:
        agent["observation_ttl_s"] = _int(raw["observation_ttl_s"], "observation_ttl_s", 5, 120)
    if "typing_layout" in raw:
        if raw["typing_layout"] not in LAYOUTS:
            raise ConfigError(f"typing_layout must be one of {', '.join(LAYOUTS)}")
        agent["typing_layout"] = raw["typing_layout"]
    if "typing_speed" in raw:
        if raw["typing_speed"] not in SPEEDS:
            raise ConfigError(f"typing_speed must be one of {', '.join(SPEEDS)}")
        agent["typing_speed"] = raw["typing_speed"]
    if "max_text_chars" in raw:
        agent["max_text_chars"] = _int(raw["max_text_chars"], "max_text_chars", 1, 20000)
    return agent


def _merge(defaults: Dict[str, Any], loaded: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(defaults)
    for key, value in loaded.items():
        if key in out and isinstance(out[key], dict) and isinstance(value, dict):
            out[key] = _merge(out[key], value)
        elif key in out:
            out[key] = value
    return out


class Config:
    """Thread-safe settings with atomic saves."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self.path = path or self._default_path()
        self.data = copy.deepcopy(DEFAULTS)
        self.load_error = ""
        self._load()

    @staticmethod
    def _default_path() -> Path:
        local = APP_DIR / "config.json"
        try:
            if local.exists():
                return local
            probe = APP_DIR / ".write_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return local
        except OSError:
            appdata = Path(os.environ.get("APPDATA") or Path.home()) / "LocalKVM-Agent"
            appdata.mkdir(parents=True, exist_ok=True)
            return appdata / "config.json"

    def _allowed_roots(self) -> Tuple[Path, ...]:
        app_root = APP_DIR.resolve()
        cfg_root = self.path.resolve().parent
        if os.path.normcase(str(cfg_root)) == os.path.normcase(str(app_root)):
            return (app_root,)
        return (app_root, cfg_root)

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("not an object")
            merged = _merge(DEFAULTS, loaded)
            merged["link"] = validate_link(merged["link"], DEFAULTS["link"], self._allowed_roots())
            merged["timing"] = validate_timing(merged["timing"], DEFAULTS["timing"])
            merged["agent"] = validate_agent(merged["agent"], DEFAULTS["agent"])
            merged["port"] = _int(merged.get("port", DEFAULTS["port"]), "port", 1024, 65535)
            if merged.get("browser") not in ("auto", "edge", "chrome", "default"):
                merged["browser"] = "auto"
            self.data = merged
        except (OSError, ValueError, ConfigError) as exc:
            self.load_error = f"config.json was ignored ({exc}); defaults are in use."

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.data)

    def link(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.data["link"])

    def timing(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.data["timing"])

    def agent(self) -> Dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self.data["agent"])

    def update_agent(self, raw: Dict[str, Any]) -> Dict[str, Any]:
        """Validate and store agent settings. Returns the new agent settings."""
        with self._lock:
            new_agent = validate_agent(raw, self.data["agent"])
            if new_agent != self.data["agent"]:
                self.data["agent"] = new_agent
                self.save()
            return copy.deepcopy(new_agent)

    def update(self, link: Optional[Dict[str, Any]] = None,
               timing: Optional[Dict[str, Any]] = None) -> Tuple[Dict[str, Any], bool]:
        """Validate and store new settings. Returns (snapshot, link_changed)."""
        with self._lock:
            new_link = (validate_link(link, self.data["link"], self._allowed_roots())
                        if link is not None else self.data["link"])
            new_timing = (validate_timing(timing, self.data["timing"])
                          if timing is not None else self.data["timing"])
            changed = new_link != self.data["link"] or new_timing != self.data["timing"]
            self.data["link"] = new_link
            self.data["timing"] = new_timing
            if changed:
                self.save()
            return copy.deepcopy(self.data), changed

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_name(f".{self.path.name}.{os.getpid()}.{secrets.token_hex(6)}.tmp")
            try:
                tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
                os.replace(tmp, self.path)
            except OSError:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                raise

    def resolve(self, relative: str) -> Path:
        path = Path(relative)
        return path if path.is_absolute() else (APP_DIR / path)

    def resolve_confined(self, relative: str, *, name: str = "Command map file",
                         is_map: bool = False) -> Path:
        _validate_confined_path(relative, name, self._allowed_roots(), is_map=is_map)
        return self.resolve(relative).resolve()
