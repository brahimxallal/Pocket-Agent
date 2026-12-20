"""Read-only setup diagnostic. Never captures a screen or sends HID input."""
import argparse
import json
from . import __version__
from .kvm_client import LocalKVMClient, LocalKVMError


def inspect_status(client):
    status = client.status()
    if not isinstance(status, dict):
        status = {}

    def section(key):
        value = status.get(key)
        return value if isinstance(value, dict) else {}

    agent, link, screen = (section(key) for key in ("agent", "link", "screen"))
    checks = {"authenticated": status.get("ok") is True,
              "agent_enabled": agent.get("enabled") is True,
              "link_connected": link.get("state") == "up",
              "hid_enabled": link.get("hid") is True,
              "kill_switch_clear": link.get("killed") is False,
              "capture_available": screen.get("available") is True,
              "observation_protocol": section("capabilities").get("observations") is True}
    ready = all(checks.values()) and agent.get("paused") is False
    next_step = ("Ready for an authorized agent task." if ready else
                 "Resume explicitly when you want to continue." if all(checks.values()) else
                 "Resolve the failed readiness checks, then check again.")
    return {"diagnostic_only": True, "ready": ready,
            "server_version": status.get("version"), "client_version": __version__,
            "checks": checks, "paused": agent.get("paused", True),
            "screen_size": [screen.get("width"), screen.get("height")],
            "keyboard_layout": section("typing").get("default_layout"),
            "next_step": next_step}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=None, help="Loopback server URL")
    parser.add_argument("--token-file", default=None, help="Local token file; contents are never printed")
    parser.add_argument("--check", action="store_true", help="Explicit read-only check (also the default)")
    args = parser.parse_args(argv)
    try:
        result = inspect_status(LocalKVMClient(args.url, token_file=args.token_file, timeout=3))
    except (LocalKVMError, ValueError) as exc:
        print(json.dumps({"ready": False, "code": getattr(exc, "code", "bad_url"),
                          "error": "Cannot inspect the local service; check URL, token and server readiness."}))
        return 2
    print(json.dumps(result, indent=2))
    return 0 if result["ready"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
