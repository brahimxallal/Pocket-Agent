"""Execute real firmware lifecycle/HTTP code with fake time, UART and RTOS only."""
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "firmware/esp32s3_capture/src"


def _function(source: str, name: str) -> str:
    start = source.rfind("\nstatic ", 0, source.index(f" {name}(")) + 1
    end = source.index("\n}", source.index(f" {name}(", start)) + 2
    return source[start:end]


@pytest.fixture(scope="module", params=[0, 1], ids=["lan-build", "tailnet-build"])
def firmware(request, tmp_path_factory):
    compiler = shutil.which("g++")
    assert compiler, "Native C++ compiler required"
    source = (SRC / "main.cpp").read_text(encoding="utf-8")
    # Use the production bodies, not a second implementation of their state machine.
    globals_ = source[source.index("static std::atomic<bool> online"):
                      source.index("int64_t wireless_input_at()")]
    lifecycle = source[source.index("static bool control_active()"):
                       source.index("static void absolute_status(")]
    handlers = "\n".join(_function(source, name) for name in (
        "connect_handler", "release_handler", "sequence_get_handler", "sequence_post_handler", "safety_task"))
    template = (ROOT / "tests/wireless_disconnect_recovery.cpp.in").read_text(encoding="utf-8")
    unit = template.replace("// @GLOBALS@", globals_).replace("// @LIFECYCLE@", lifecycle)
    unit = unit.replace("// @HANDLERS@", handlers)
    directory = tmp_path_factory.mktemp(f"recovery-{request.param}")
    path = directory / "recovery.cpp"
    path.write_text(unit, encoding="utf-8")
    binary = directory / "test.exe"
    result = subprocess.run([
        compiler, "-std=c++11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-variable",
        "-Wno-unused-function", f"-DWK_TAILNET={request.param}", "-DWK_SETUP_AP=1",
        "-I", str(SRC), "-I", str(ROOT / "firmware/wireless_common"),
        str(path), "-o", str(binary),
    ], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    return binary


@pytest.mark.parametrize("case", [
    "player_expiry", "get_expiry", "post_expiry", "renew_boundary", "idle",
    "retained", "reconnect", "replacement_owner", "replacement_lan", "release_failure", "lan_owner",
    "gate_and_lease", "new_post_expiry", "route_mismatch",
])
def test_disconnect_recovery(firmware, case):
    result = subprocess.run([str(firmware), case], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
