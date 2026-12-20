"""Automatic first-start link setup and USB board recognition.

Nothing here opens a serial port, resolves a name or sends a packet: the port lists are made up,
and the App is never started.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from kvm import autosetup, usb_ids  # noqa: E402
from kvm import server as server_module  # noqa: E402
from kvm.config import DEFAULTS, Config  # noqa: E402
from kvm.headers import read_firmware  # noqa: E402
from kvm.server import STATIC, App  # noqa: E402
from kvm.transports import describe_port, pick_link_port  # noqa: E402

BUNDLED = str(ROOT / "firmware" / "esp32s3_hid")


def port(device, vid=None, pid=None):
    return describe_port(device, device, vid, pid)


# USB IDs -------------------------------------------------------------------

@pytest.mark.parametrize("vid,pid,kind,boot", [
    (0x1B4F, 0x9206, "promicro16", False),
    (0x1B4F, 0x9205, "promicro16", True),
    (0x1B4F, 0x9204, "promicro8", False),
    (0x1B4F, 0x9203, "promicro8", True),
    (0x1B4F, 0x1234, "atmega32u4", False),   # another SparkFun board: clock unknown
    (0x2341, 0x8036, "atmega32u4", False),   # Leonardo IDs, used by most clones
    (0x2341, 0x0036, "atmega32u4", True),
    (0x303A, 0x1001, "uart", False),
    (0x10C4, 0xEA60, "uart", False),
    (0x1A86, 0x55D4, "uart", False),
    (0x0403, 0x6001, "uart", False),
    (0x046D, 0xC52B, "", False),
    (None, None, "", False),
])
def test_classify(vid, pid, kind, boot):
    info = usb_ids.classify(vid, pid)
    assert info["kind"] == kind and info["bootloader"] is boot


def test_parse_hwid_from_pyserial_and_platformio():
    assert usb_ids.parse_hwid("USB VID:PID=1B4F:9206 SER=HIDPC LOCATION=1-1:1.0") == (0x1B4F, 0x9206)
    assert usb_ids.parse_hwid("USB VID:PID=10c4:ea60 SER=0001") == (0x10C4, 0xEA60)
    assert usb_ids.parse_hwid("PNP0501") == (None, None)
    assert usb_ids.parse_hwid(None) == (None, None)


def test_a_link_port_is_picked_only_when_exactly_one_fits():
    cp210x = port("COM5", 0x10C4, 0xEA60)
    ch340 = port("COM7", 0x1A86, 0x7523)
    pro_micro = port("COM9", 0x1B4F, 0x9206)  # the target's keyboard, never this PC's link
    builtin = port("COM1")
    assert cp210x["esp32_like"] and not pro_micro["esp32_like"] and not builtin["esp32_like"]
    assert pick_link_port([builtin, cp210x, pro_micro]) == "COM5"
    assert pick_link_port([cp210x, ch340]) == ""
    assert pick_link_port([builtin, pro_micro]) == ""
    assert pick_link_port([]) == ""


# Planning ------------------------------------------------------------------

def bundled_link(**changes):
    link = dict(DEFAULTS["link"], firmware_dir=BUNDLED)
    link.update(changes)
    return link


def test_one_esp32_port_on_a_fresh_install_selects_usb_serial():
    changes, notes = autosetup.plan_link(bundled_link(), [port("COM5", 0x10C4, 0xEA60)], True,
                                         read_firmware(BUNDLED))
    assert changes == {"transport": "serial", "serial_port": "COM5"}
    assert "COM5" in notes[0] and "921600" in notes[0]


def test_without_pyserial_or_with_two_ports_nothing_serial_is_chosen():
    two = [port("COM5", 0x10C4, 0xEA60), port("COM6", 0x1A86, 0x7523)]
    for ports, has in (([port("COM5", 0x10C4, 0xEA60)], False), (two, True)):
        changes, _ = autosetup.plan_link(bundled_link(), ports, has, read_firmware(BUNDLED))
        assert "serial_port" not in changes and "transport" not in changes


def test_wifi_defaults_come_from_the_bundled_firmware():
    changes, notes = autosetup.plan_link(bundled_link(), [], True, read_firmware(BUNDLED))
    assert changes == {"udp_port": 6000, "udp_host": "pocket-hid.local"}
    assert len(notes) == 2


def test_saved_values_are_never_replaced():
    saved = bundled_link(udp_host="192.0.2.20", udp_port=6100)
    assert autosetup.plan_link(saved, [port("COM5", 0x10C4, 0xEA60)], True,
                               read_firmware(BUNDLED)) == ({}, [])
    serial = bundled_link(transport="serial", serial_port="COM3")
    assert autosetup.plan_link(serial, [port("COM5", 0x10C4, 0xEA60)], True,
                               read_firmware(BUNDLED)) == ({}, [])
    # Only the missing half of a Wi-Fi link is filled.
    half = bundled_link(udp_host="192.0.2.20")
    assert autosetup.plan_link(half, [], True, read_firmware(BUNDLED))[0] == {"udp_port": 6000}


def test_serial_chosen_but_no_port_yet_takes_the_single_candidate():
    link = bundled_link(transport="serial", udp_host="192.0.2.20")  # Wi-Fi was tried before
    changes, _ = autosetup.plan_link(link, [port("/dev/ttyUSB0", 0x1A86, 0x7523)], True, {})
    assert changes == {"serial_port": "/dev/ttyUSB0"}


def test_another_firmware_folder_gets_no_host_name_and_ch9329_is_left_alone(tmp_path):
    other = bundled_link(firmware_dir=str(tmp_path))
    changes, _ = autosetup.plan_link(other, [], True, read_firmware(str(tmp_path)))
    assert changes == {}
    ch = bundled_link(protocol="ch9329")
    assert autosetup.plan_link(ch, [port("COM5", 0x10C4, 0xEA60)], True, {}) == ({}, [])


def test_the_host_name_and_port_match_the_firmware_defaults():
    text = (ROOT / "firmware" / "esp32s3_hid" / "include" / "wifi_config_defaults.h").read_text(encoding="utf-8")
    host = re.search(r'#define OTA_HOSTNAME "([^"]+)"', text).group(1)
    listen = int(re.search(r"#define UDP_LISTEN_PORT (\d+)", text).group(1))
    assert autosetup.BUNDLED_MDNS_HOST == host + ".local"
    assert listen == 6000
    main = (ROOT / "firmware" / "esp32s3_hid" / "src" / "main.cpp").read_text(encoding="utf-8")
    assert "MDNS.begin(OTA_HOSTNAME)" in main
    assert autosetup.is_bundled_firmware(DEFAULTS["link"]["firmware_dir"])


# Applying it in the helper -------------------------------------------------

def make_app(tmp_path, monkeypatch, ports, has_pyserial=True, link=None):
    monkeypatch.setattr(server_module, "list_serial_ports", lambda: (ports, has_pyserial))
    config = Config(tmp_path / "config.json")
    if link:
        config.update(link)
    return App(config, 0, keep_open=True), config


def test_app_saves_the_plan_to_config_json(tmp_path, monkeypatch):
    app, config = make_app(tmp_path, monkeypatch, [port("COM5", 0x10C4, 0xEA60)])
    notes = app.autosetup()
    assert config.link()["transport"] == "serial" and config.link()["serial_port"] == "COM5"
    assert '"serial_port": "COM5"' in (tmp_path / "config.json").read_text(encoding="utf-8")
    state = app.state()
    assert state["auto_port"] == "COM5" and state["autosetup_notes"] == notes


def test_app_leaves_a_configured_link_alone(tmp_path, monkeypatch):
    app, config = make_app(tmp_path, monkeypatch, [port("COM5", 0x10C4, 0xEA60)],
                           link={"udp_host": "192.0.2.20", "udp_port": 6000})
    before = config.link()
    assert app.autosetup() == []
    assert config.link() == before and app.state()["autosetup_notes"] == []


def test_state_offers_no_port_without_pyserial(tmp_path, monkeypatch):
    app, _ = make_app(tmp_path, monkeypatch, [port("COM5", 0x10C4, 0xEA60)], has_pyserial=False,
                      link={"udp_host": "192.0.2.20", "udp_port": 6000})
    assert app.state()["auto_port"] == ""


def test_calibration_script_is_served_and_loaded():
    assert STATIC["/calibrate.js"][0] == "calibrate.js"
    html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
    assert html.index('src="calibrate.js"') < html.index('src="app.js"')
    assert 'id="calAuto"' in html


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_calibration_math_on_synthetic_frames():
    done = subprocess.run(["node", "--test", str(ROOT / "tests" / "test_calibrate.js")],
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
