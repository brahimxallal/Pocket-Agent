"""Wi-Fi setup decisions with fake clocks and synthetic network credentials only."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def firmware(tmp_path_factory):
    compiler = shutil.which("g++")
    assert compiler is not None, "Native C++ compiler required"
    binary = tmp_path_factory.mktemp("wireless-netplan") / "test.exe"
    result = subprocess.run(
        [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror",
         "-I", str(ROOT / "firmware/esp32s3_capture/src"),
         str(ROOT / "tests/wireless_netplan.cpp"), "-o", str(binary)],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return binary


@pytest.mark.parametrize("case", [
    "order", "offline_clock", "flap", "scan_timeout", "save_forget",
    "empty_and_clock", "credentials", "persistence", "ap_failure", "form", "output",
])
def test_network_plan(firmware, case):
    result = subprocess.run([str(firmware), case], capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stdout + result.stderr
