"""Safe, stdlib-only demonstration: synthetic pictures and a loopback fake ESP32.

Never reads the application's token/configuration or uses a real capture device.
"""
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from test_agent_api import FakePage, Harness, wait_for  # noqa: E402 (standalone script)
from agent_kit import LocalKVMClient  # noqa: E402
from kvm.ws import OP_BINARY  # noqa: E402


def solid_png(rgb, width=64, height=64):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    pixels = (b"\0" + bytes(rgb)*width)*height
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b""))


class SyntheticPage(FakePage):
    def __init__(self, harness):
        self.device = harness.device
        super().__init__(harness, image=solid_png((180, 30, 30)), size=(64, 64))

    def answer(self, req):
        changed = bool(self.device.clicks and any(event[0] == "press" for event in self.device.key_events))
        image = solid_png((30, 180, 30) if changed else (180, 30, 30))
        self.send(OP_BINARY, struct.pack(">IHHHHB3x", req["id"], 64, 64, 64, 64, 2) + image)


def run_demo():
    harness = Harness()
    page = None
    try:
        page = SyntheticPage(harness)
        assert wait_for(lambda: harness.app.agent.frames.size() == (64, 64))
        client = LocalKVMClient(f"http://127.0.0.1:{harness.port}", token=harness.token)
        assert client.status()["agent"]["paused"] is False
        before = client.screenshot(format="png", fresh=True)
        clicked = client.click(32, 32, space="screenshot", control_epoch=before.control_epoch,
                               observation_id=before.observation_id, request_id="demo-click")
        client.type_text("demo", control_epoch=before.control_epoch, request_id="demo-type")
        after = client.screenshot(format="png", fresh=True)
        client.pause("synthetic demo finished")
        result = {"synthetic_only": True, "clicks": len(harness.device.clicks),
                  "image_changed": before.data != after.data,
                  "input_acknowledged": clicked.get("input_acknowledged"),
                  "paused_at_end": client.status()["agent"]["paused"]}
        assert result["clicks"] == 1 and result["image_changed"] and result["paused_at_end"]
        return result
    finally:
        if page is not None:
            page.close()
        harness.close()


if __name__ == "__main__":
    print(json.dumps(run_demo(), indent=2))
