"""Actual AVR firmware logic with fake UART/USB, not physical HID verification."""
from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.fixture(scope="module", params=[None, 250000])
def firmware(tmp_path_factory, request):
    root = Path(__file__).resolve().parents[1]
    compiler = shutil.which("g++")
    if compiler is None:
        pytest.skip("Native C++ compiler unavailable")
    binary = tmp_path_factory.mktemp("wireless-avr") / "test.exe"
    flags = [] if request.param is None else [f"-DWK_UART_BAUD={request.param}",
                                             f"-DTEST_UART_BAUD={request.param}", "-DSERIAL_RX_BUFFER_SIZE=128"]
    result = subprocess.run([compiler, *flags, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", str(root/"tests/wireless_avr_stubs"),
                             "-I", str(root/"firmware/wireless_common"), str(root/"tests/wireless_promicro.cpp"), "-o", str(binary)],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return binary


@pytest.mark.parametrize("case", [
    "duplicate", "watchdog", "usb_recovery", "failed_submission", "malformed",
    "descriptor", "open_capability", "open_failed", "absolute", "absolute_invalid",
    "absolute_duplicate", "absolute_failed", "absolute_short", "absolute_usb_off",
    "absolute_release", "absolute_open", "absolute_watchdog", "absolute_recovery",
    "absolute_invalid_watchdog", "relative_short_keyboard", "relative_short_mouse",
    "absolute_click_press_keyboard_short", "absolute_click_press_mouse_short",
    "absolute_click_release_keyboard_short", "absolute_click_release_mouse_short",
    "absolute_session_reconnect", "absolute_stale_duplicate", "absolute_relative_buttons_wheel",
])
def test_promicro_logic(firmware, case):
    result = subprocess.run([str(firmware), case], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr
