"""Compile and run the production portable HID safety code without hardware."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIRMWARE = ROOT / "firmware" / "esp32s3_hid"


def test_hid_failure_recovery_and_input_ownership(tmp_path):
    compiler = shutil.which("g++")
    if not compiler:
        pytest.skip("g++ is required for native firmware checks")
    executable = tmp_path / "hid_safety.exe"
    built = subprocess.run(
        [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", str(FIRMWARE / "include"),
         str(FIRMWARE / "test" / "native" / "hid_safety.cpp"), "-o", str(executable)],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert built.returncode == 0, built.stdout + built.stderr
    ran = subprocess.run([str(executable)], capture_output=True, text=True, timeout=10, check=False)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    assert ran.stdout.startswith("PASS HID recovery")


def test_existing_keyboard_parser_and_ownership_contracts(tmp_path):
    compiler = shutil.which("g++")
    if not compiler:
        pytest.skip("g++ is required for native firmware checks")
    executable = tmp_path / "keyboard_contracts.exe"
    built = subprocess.run(
        [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-I", str(FIRMWARE / "include"),
         str(FIRMWARE / "test" / "native" / "keyboard_contracts.cpp"), "-o", str(executable)],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert built.returncode == 0, built.stdout + built.stderr
    for case in (
        "parser_names", "parser_legacy", "parser_rejects", "state_persistent", "state_taps",
        "state_capacity", "state_counter_capacity", "state_cancellation", "state_watchdog",
    ):
        ran = subprocess.run(
            [str(executable), case], capture_output=True, text=True, timeout=10, check=False,
        )
        assert ran.returncode == 0, f"{case}: {ran.stdout}{ran.stderr}"
        assert ran.stdout.strip() == f"PASS {case}"
