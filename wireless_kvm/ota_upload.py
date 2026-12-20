"""Operator tool: upload a provisioned S3 image over the authenticated HTTPS OTA.

The device stops control and confirms a neutral release before it writes the
inactive slot, validates the image and reboots. Nothing here sends HID input.
Keep a known-good provisioned image and physical access before using it.
"""
import argparse
import hashlib
import http.client
import json
import sys
import time
from pathlib import Path

from wireless_kvm.bridge import Device

CHUNK = 4096
PACE_SECONDS = 0.015


def _device(*, pin_certificate: bool = False, tailscale_proxy: str | None = None) -> Device:
    config = Path(__file__).resolve().parents[1] / "wireless.private" / "mcp-client.json"
    options = json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["wireless-kvm"]["args"]
    return Device(
        *(options[options.index(key) + 1] for key in ("--url", "--token-file", "--ca-file")),
        pin_certificate=pin_certificate,
        tailscale_proxy=tailscale_proxy,
    )


def _close_device(device: Device) -> None:
    try:
        device.close_video()
    finally:
        device.close_control()


def _sanitize_response(raw: bytes) -> str:
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict):
        safe = {}
        for key in ("ok", "rebooting", "state", "error", "code"):
            value = parsed.get(key)
            if type(value) in (bool, int):
                safe[key] = value
            elif isinstance(value, str):
                clean = "".join(ch if 0x20 <= ord(ch) < 0x7F else " " for ch in value)[:80].strip()
                if clean:
                    safe[key] = clean
        if safe:
            return json.dumps(safe, sort_keys=True)
    text = raw[:160].decode("ascii", "replace")
    return "".join(ch if 0x20 <= ord(ch) < 0x7F else " " for ch in text).strip() or "(empty)"


def _summary(status: dict) -> dict:
    video = status.get("video") if isinstance(status.get("video"), dict) else {}
    return {"boot": str(status.get("boot_id", ""))[:8], "api": status.get("api"),
            "features": status.get("features"), "uart_baud": status.get("uart_baud"),
            "control_connected": status.get("control_connected"), "killed": status.get("killed"),
            "streaming": video.get("streaming"), "size": [video.get("width"), video.get("height")],
            "net": status.get("net")}


def upload(image: bytes, *, wait_seconds: int = 90, pin_certificate: bool = False,
           tailscale_proxy: str | None = None) -> int:
    device = _device(pin_certificate=pin_certificate, tailscale_proxy=tailscale_proxy)
    try:
        before, _, _ = device.request("GET", "/status")
        print("before:", json.dumps(_summary(before)))
        if before.get("killed") is True:
            print("Refused: device kill switch is latched; reset physically before OTA.")
            return 1
        if before.get("control_connected") is True:
            print("Refused: active control session present; stop it before OTA.")
            return 1
        device.close_control()
        host, port = device.proxy or (device.host, device.port)
        connection = http.client.HTTPSConnection(host, port, timeout=60, context=device.context)
        if device.proxy is not None:
            connection.set_tunnel(device.host, device.port)
        try:
            connection.putrequest("POST", "/ota")
            connection.putheader("Authorization", "Bearer " + device.token)
            connection.putheader("X-KVM-Update", "wireless_kvm")
            connection.putheader("Content-Type", "application/octet-stream")
            connection.putheader("Content-Length", str(len(image)))
            connection.endheaders()
            for offset in range(0, len(image), CHUNK):
                connection.send(image[offset:offset + CHUNK])
                time.sleep(PACE_SECONDS)
            response = connection.getresponse()
            body = _sanitize_response(response.read(512))
            print(f"device answered HTTP {response.status}: {body}")
            if response.status != 200:
                return 1
        finally:
            connection.close()
    finally:
        _close_device(device)
    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        time.sleep(3)
        probe = _device(pin_certificate=pin_certificate, tailscale_proxy=tailscale_proxy)
        try:
            after, _, _ = probe.request("GET", "/status")
        except (OSError, ValueError, http.client.HTTPException):
            continue
        finally:
            _close_device(probe)
        if after.get("boot_id") != before.get("boot_id"):
            print("after: ", json.dumps(_summary(after)))
            return 0
    print("The device did not come back with a new boot identity in time; check it physically.")
    return 2


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", help="provisioned firmware.bin; it contains credentials, keep it local")
    parser.add_argument("--yes", action="store_true", help="confirm that the update should be written")
    parser.add_argument("--pin-certificate", action="store_true", help="verify the device certificate without hostname matching")
    parser.add_argument("--tailscale-proxy", default=None, help="explicit loopback HTTP CONNECT proxy for tailnet OTA")
    args = parser.parse_args(argv)
    image = Path(args.image).read_bytes()
    if not 256 <= len(image) <= 0x640000 or image[0] != 0xE9:
        print("Not a plausible ESP32 application image; nothing was sent.")
        return 1
    print(f"image: {len(image)} bytes, sha256 {hashlib.sha256(image).hexdigest()[:16]}…")
    if not args.yes:
        print("Dry run: add --yes to upload.")
        return 0
    return upload(image, pin_certificate=args.pin_certificate, tailscale_proxy=args.tailscale_proxy)


if __name__ == "__main__":
    sys.exit(main())
