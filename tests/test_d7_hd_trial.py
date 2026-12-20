"""Regressions for the optional D7 bench experiment; no USB access."""

import re
from pathlib import Path
import pytest
from wireless_kvm.d7_hd_hook import (
    BODY,
    ENTRY,
    HD_TIMING,
    MARKER,
    active_hook,
    hook_bytes,
)
from wireless_kvm.jpeg_evidence import count_mcus

TIMING = bytes.fromhex("07067202ee050002d01d0117700104001900280005")


def test_d7_trial_returns_to_supervisor_without_automatic_mode_replay():
    root = Path(__file__).resolve().parents[1]
    cpp = (root / "firmware/esp32s3_capture/src/d7_trial.cpp").read_text()
    trial = cpp.split("void d7_test_stream(", 1)[1].split("void d7_status(", 1)[0]
    assert "while" not in trial and "compare_exchange" not in trial
    assert "consumed" in trial and trial.count("try_mode(") == 1
    assert "bool d7_mode_pending()" in cpp and "bool d7_hook_installed()" in cpp
    assert "video_reconfigure(true)" in cpp and "video_reconfigure(false)" in cpp


@pytest.mark.parametrize("height,width", [(720, 1280), (1080, 1920)])
def test_select_live_profile(height, width):
    from wireless_kvm.video_mode import select_mode

    class Device:
        def __init__(self):
            self.paths = []

        def request(self, method, path):
            self.paths.append((method, path))
            d7 = {"phase": "hd_frames", "mode_w": width, "mode_usb_fps": 10, "mode_raster_fps": 2}
            video = {"width": width, "height": height, "d7": d7}
            return ({"video": video} if path == "/status" else {"queued": True}), {}, b""

    device = Device()
    select_mode(device, height)
    assert device.paths == [("POST", f"/d7-mode?width={width}&fps=10&raster=2"), ("GET", "/status")]


def test_firmware_uses_tested_hook():
    root = Path(__file__).resolve().parents[1]
    cpp = (root / "firmware/esp32s3_capture/src/d7_trial.cpp").read_text()
    values = re.search(r"uint8_t hook\[\] = \{(.*?)\};", cpp, re.S)[1].split(",")
    body = hook_bytes(TIMING)
    assert bytes(int(x.strip(), 0) for x in values if x.strip()) == body
    assert body[5 + body[4] :] == body[8 + body[7] :] == bytes.fromhex("d0d002cd6e")
    assert BODY + len(body) < MARKER


def test_hook_restores_ram_after_capture_failure():
    class Device:
        def __init__(self):
            self.dev = self
            self.ram = bytearray((i * 7) & 255 for i in range(65536))
            self.ram[ENTRY : ENTRY + 3] = bytes.fromhex("02cd6e")
            self.ram[HD_TIMING : HD_TIMING + 21] = TIMING

        def read(self, address, size):
            return bytes(self.ram[address : address + size])

        def send_feature_report(self, report):
            assert report[1] == 0xB6
            self.ram[int.from_bytes(report[2:4], "big")] = report[4]

    d = Device()
    before = bytes(d.ram)
    with pytest.raises(TimeoutError):
        with active_hook(d):
            assert d.read(ENTRY, 3) == bytes.fromhex("02d06e")
            raise TimeoutError()
    assert bytes(d.ram) == before


def test_jpeg_header_cannot_hide_encoded_mcu_count():
    cv2 = pytest.importorskip("cv2")
    np = pytest.importorskip("numpy")
    image = cv2.imencode(".jpg", np.zeros((720, 1280, 3), np.uint8))[1].tobytes()
    i = image.index(bytes.fromhex("ffc0"))
    disguised = image[: i + 5] + bytes.fromhex("01e00280") + image[i + 9 :]
    result = count_mcus(disguised)
    assert result["header"] == [640, 480]
    assert result["encoded_mcus"] == result["expected_hd"] != result["expected_vga"]
