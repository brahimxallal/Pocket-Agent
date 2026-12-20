"""Select a verified HD capture profile on the provisioned ESP32-S3."""
import argparse
import json
import time
from pathlib import Path

from wireless_kvm.bridge import Device


def select_mode(device, height, usb_fps=10):
    width = {720: 1280, 1080: 1920}[height]
    reply, _, _ = device.request("POST", f"/d7-mode?width={width}&fps={usb_fps}&raster=2")
    if reply.get("queued") is not True:
        raise ValueError("Capture mode request was declined")
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        status, _, _ = device.request("GET", "/status")
        video = status["video"]
        d7 = video.get("d7", {})
        size = video["width"], video["height"]
        mode = d7.get("mode_w"), d7.get("mode_usb_fps"), d7.get("mode_raster_fps")
        if d7.get("phase") == "hd_frames" and size == (width, height) and mode == (width, usb_fps, 2):
            return
        time.sleep(0.3)
    raise TimeoutError(f"{width}×{height} did not become active")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("height", nargs="?", type=int, choices=(720, 1080), default=1080)
    parser.add_argument("--usb-fps", type=int, choices=(5, 10, 15, 20), default=10)
    args = parser.parse_args()
    config = Path(__file__).resolve().parents[1] / "wireless.private" / "mcp-client.json"
    options = json.loads(config.read_text(encoding="utf-8"))["mcpServers"]["wireless-kvm"]["args"]
    device = Device(*(options[options.index(key) + 1] for key in ("--url", "--token-file", "--ca-file")))
    try:
        select_mode(device, args.height, args.usb_fps)
    finally:
        try:
            device.close_video()
        finally:
            device.close_control()
    print(f"{args.height}p active on the ESP32-S3")


if __name__ == "__main__":
    main()
