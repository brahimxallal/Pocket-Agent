"""Offline runtime startup: synthetic model and fake executable only."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


def runtime():
    from wireless_kvm import offline_runtime
    return offline_runtime


def test_runtime_refuses_changed_model_before_launch(tmp_path, monkeypatch):
    module = runtime()
    model = tmp_path / "model.gguf"
    model.write_bytes(b"wrong")
    monkeypatch.setattr(module, "MODEL_SHA256", hashlib.sha256(b"expected").hexdigest())
    with pytest.raises(ValueError, match="model_hash_mismatch"):
        module.command(model)


def test_runtime_fixed_local_route_and_no_inherited_runtime_options(tmp_path, monkeypatch):
    module = runtime()
    model = tmp_path / "model.gguf"
    model.write_bytes(b"synthetic")
    monkeypatch.setattr(module, "MODEL_SHA256", hashlib.sha256(b"synthetic").hexdigest())
    command = module.command(model)
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert command[command.index("--port") + 1] == "8089"
    assert command[command.index("--alias") + 1] == "pocket-offline"
    assert command[command.index("--model") + 1] == str(model)
    assert all(option in command for option in (
        "--offline", "--no-agent", "--no-ui", "--no-ui-mcp-proxy", "--log-disable"))
    assert command[command.index("--ctx-size") + 1] == "1024"
    assert command[command.index("--parallel") + 1] == "1"
    assert command[command.index("--device") + 1] == "none"
    environment = module.environment({"PATH": "native-bin", "HOME": "home",
        "LLAMA_ARG_HOST": "0.0.0.0", "LLAMA_ARG_HF_REPO": "some/model",
        "http_proxy": "http://remote", "HTTPS_PROXY": "http://remote", "ALL_PROXY": "x",
        "NO_PROXY": "*", "HF_TOKEN": "synthetic-secret", "HF_TOKEN_PATH": "/synthetic",
        "LD_PRELOAD": "/synthetic.so", "LD_LIBRARY_PATH": "/synthetic/lib"})
    assert environment == {"PATH": "native-bin", "HOME": "home",
                           "HF_HUB_OFFLINE": "1", "DO_NOT_TRACK": "1"}


def test_runtime_no_download_or_launch_when_model_missing(tmp_path, monkeypatch, capsys):
    module = runtime()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(module.os, "execvpe", lambda *args: pytest.fail("must not start"))
    assert module.main([]) == 2
    assert capsys.readouterr().out == '{"ok": false, "code": "model_unavailable"}\n'


def test_runtime_rejects_symlink_model(tmp_path):
    module = runtime()
    target = tmp_path / "target"
    target.write_bytes(b"synthetic")
    link = tmp_path / "link"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("symlinks unavailable")
    with pytest.raises(ValueError, match="model_unavailable"):
        module.command(link)


@pytest.mark.parametrize("module_name", ["offline", "offline_runtime"])
def test_invalid_cli_arguments_never_echo_operator_data(module_name, capsys):
    import importlib
    module = importlib.import_module("wireless_kvm." + module_name)
    with pytest.raises(SystemExit) as error:
        module.main(["--unexpected", "SYNTH_TASK_MARKER", "SYNTH_PATH_MARKER"])
    assert error.value.code == 2
    out = capsys.readouterr()
    assert json.loads(out.out) == {"ok": False, "code": "invalid_arguments"}
    assert out.err == ""


@pytest.mark.parametrize("name", ["pocket-offline.sh", "pocket-local-model.sh"])
def test_missing_bundle_wrapper_has_fixed_diagnostic(tmp_path, name):
    shell = None
    for candidate in ("sh", "bash"):
        found = shutil.which(candidate)
        if found is None:
            continue
        try:
            probe = subprocess.run([found, "-c", "exit 0"], capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if probe.returncode == 0:
            shell = found
            break
    if shell is None:
        pytest.skip("POSIX shell unavailable")
    root = Path(__file__).absolute().parents[1]
    wrapper = root / "wireless_kvm/termux/codex" / name
    result = subprocess.run([shell, str(wrapper)], capture_output=True, text=True,
                            env={**os.environ, "HOME": str(tmp_path / "SYNTH_HOME_MARKER")})
    assert result.returncode == 2
    assert json.loads(result.stdout) == {"ok": False, "code": "bundle_unavailable"}
    assert result.stderr == ""
