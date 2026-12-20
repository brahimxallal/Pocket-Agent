"""Compile portable firmware protocol contracts; never connect to a device."""

from pathlib import Path
import shutil
import subprocess

import pytest


FIRMWARE = Path(__file__).resolve().parents[1] / "firmware" / "esp32s3_hid"
CASES = (
    "pending_and_results",
    "payload_collision",
    "peer_isolation",
    "bounded_history",
    "sequence_wrap",
    "cancel_pending",
    "uart_fragmented",
    "uart_noise_crc",
    "uart_timeout_stop",
    "uart_bounds_reset",
)


@pytest.fixture(scope="module")
def protocol_binary(tmp_path_factory):
    for name in ("command_history.h", "uart_parser.h"):
        assert (FIRMWARE / "include" / name).is_file(), f"Missing protocol helper: {name}"
    compiler = shutil.which("g++")
    if compiler is None:
        pytest.skip("Native firmware tests require g++")
    binary = tmp_path_factory.mktemp("firmware_protocol") / "contracts.exe"
    result = subprocess.run(
        [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-pedantic",
         "-I", str(FIRMWARE / "include"),
         str(FIRMWARE / "test" / "native" / "protocol_safety.cpp"), "-o", str(binary)],
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return binary


@pytest.mark.parametrize("case", CASES)
def test_protocol_contract(protocol_binary, case):
    result = subprocess.run([str(protocol_binary), case], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip() == f"PASS {case}"
