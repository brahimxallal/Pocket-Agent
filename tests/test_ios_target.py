"""iOS declarations only: no capture, HID input or calibration is exercised."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from agent_kit import mcp_server, script


def validate(source, target_os="ios"):
    program = script.expand(script.parse(source), {}.__getitem__, {})
    script.prevalidate(program, layout="us", target_os=target_os,
                       raw_points=False, profile_lock=False)


def test_ios_target_accepts_a_program_without_os_requirement():
    validate("WAIT 0")


@pytest.mark.parametrize("requirement", ["ios", "android|ios"])
def test_ios_requirement_accepts_ios_and_refuses_other_targets(requirement):
    source = f"REQUIRE os {requirement}\nWAIT 0"
    validate(source)
    with pytest.raises(script.ScriptError) as error:
        validate(source, target_os="windows")
    assert error.value.code == "requirement_failed"
    assert error.value.line == 1


def test_mcp_accepts_explicit_ios_target_without_starting_a_server():
    parser = argparse.ArgumentParser()
    mcp_server.add_arguments(parser)
    options = parser.parse_args(["--engine", "--target-os", "ios"])
    assert options.target_os == "ios"
    assert options._engine_options_used


@pytest.mark.parametrize("target_os", ["ios", "unknown", "ipados"])
def test_termux_target_declaration_uses_only_stub_executables(tmp_path, target_os):
    shell = shutil.which("sh")
    if shell is None:
        pytest.skip("POSIX shell unavailable")
    launcher = tmp_path / "project/wireless_kvm/termux/pocket-agent.sh"
    launcher.parent.mkdir(parents=True)
    source = Path(__file__).resolve().parents[1] / "wireless_kvm/termux/pocket-agent.sh"
    launcher.write_bytes(source.read_bytes().replace(b"\r\n", b"\n"))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub_shell = "/bin/sh" if os.name == "nt" else shell
    for name, body in {"termux-wake-lock": "exit 0\n",
                       "python": "printf '%s\\n' \"$@\"\n"}.items():
        stub = bin_dir / name
        stub.write_text(f"#!{stub_shell}\n{body}", encoding="utf-8", newline="\n")
        stub.chmod(0o700)
    settings = tmp_path / ".config/pocket-agent/env"
    settings.parent.mkdir(parents=True)
    settings.write_text("BIND_ROUTE=127.0.0.1\nTRANSPORT=stdio\nLAYOUT=us\nURL=https://192.168.1.2\n"
                        f"AUTONOMY=off\nTARGET_OS={target_os}\n", encoding="utf-8", newline="\n")
    result = subprocess.run([shell, str(launcher)], cwd=tmp_path, capture_output=True,
                            text=True, timeout=10,
                            env={**os.environ, "HOME": tmp_path.as_posix(),
                                 "PATH": str(bin_dir) + os.pathsep + os.environ["PATH"]})
    if target_os == "ipados":
        assert result.returncode == 2
        assert "invalid TARGET_OS" in result.stderr
        assert not result.stdout
    else:
        assert result.returncode == 0, result.stderr
        arguments = result.stdout.splitlines()
        assert arguments[arguments.index("--target-os") + 1] == target_os
