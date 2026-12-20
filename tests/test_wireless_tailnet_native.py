"""Tailnet guard and authority lifecycle with synthetic packets and fake events only."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def firmware(tmp_path_factory: pytest.TempPathFactory) -> Path:
    compiler = shutil.which("g++")
    assert compiler is not None, "Native C++ compiler required"
    binary = tmp_path_factory.mktemp("wireless-tailnet") / "test.exe"
    result = subprocess.run(
        [compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-pthread",
         "-I", str(ROOT / "firmware/esp32s3_capture/src"),
         str(ROOT / "tests/wireless_tailnet.cpp"), "-o", str(binary)],
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return binary


@pytest.mark.parametrize("case", [
    "unconfigured", "valid", "invalid_packets", "spoofing", "routes", "admission",
    "revoked_policy", "map_updates", "reconnect", "playback_loss", "local_unaffected",
    "owner_interleaving", "stale_probe", "epoch_linearized", "generation_wrap", "no_replay", "probe_packet",
    "clock_and_keys",
])
def test_tailnet_guard(firmware: Path, case: str) -> None:
    result = subprocess.run([str(firmware), case], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
