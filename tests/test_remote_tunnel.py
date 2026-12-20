"""Offline checks for the optional tunnel launcher; never run a tunnel or real MCP."""
import hashlib
import importlib
import os
from pathlib import Path
import subprocess

import pytest


def create_compact_runtime(root):
    python = root / ".venv-agentic/Scripts/python.exe"
    python.parent.mkdir(parents=True)
    python.write_bytes(b"synthetic Python executable")
    entrypoint = root / "agent_kit/mcp_server.py"
    entrypoint.parent.mkdir(parents=True)
    entrypoint.write_text("# synthetic entrypoint; never executed", encoding="utf-8")


def test_default_check_only_hashes_binary_and_inspects_status(tmp_path, monkeypatch, capsys):
    assert importlib.util.find_spec("agent_kit.remote_tunnel") is not None
    runner = importlib.import_module("agent_kit.remote_tunnel")
    root = tmp_path / "checkout with spaces"
    binary = root / ".tools/openai-tunnel/v0.0.19/tunnel-client.exe"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"synthetic executable")
    create_compact_runtime(root)
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(runner, "BINARY_SHA256", hashlib.sha256(binary.read_bytes()).hexdigest())
    calls = []
    monkeypatch.setattr(runner, "LocalKVMClient", lambda **kwargs: calls.append(kwargs) or object())
    monkeypatch.setattr(runner, "inspect_status", lambda client: {"ready": True})
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("subprocess forbidden")))
    assert runner.main([]) == 0
    assert calls == [{"base_url": "http://127.0.0.1:8766", "token_file": str(root / "agent-token"), "timeout": 3}]
    assert "ready" in capsys.readouterr().out.lower()
    assert not (root / ".remote-mcp").exists()


@pytest.fixture
def setup_runner(tmp_path, monkeypatch):
    runner = importlib.import_module("agent_kit.remote_tunnel")
    root = tmp_path / "checkout with spaces"
    binary = root / ".tools/openai-tunnel/v0.0.19/tunnel-client.exe"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"synthetic executable")
    create_compact_runtime(root)
    monkeypatch.setattr(runner, "ROOT", root)
    monkeypatch.setattr(runner, "BINARY_SHA256", hashlib.sha256(binary.read_bytes()).hexdigest())
    monkeypatch.setattr(runner, "LocalKVMClient", lambda **kwargs: object())
    monkeypatch.setattr(runner, "inspect_status", lambda client: {"ready": True})
    return runner


def test_run_isolated_environment_no_secret_in_argv_or_output(setup_runner, monkeypatch, capsys):
    runner = setup_runner
    monkeypatch.setenv("CONTROL_PLANE_API_KEY", "synthetic-secret")
    for name in ("CONTROL_PLANE_BASE_URL", "TUNNEL_CLIENT_CONFIG", "CLOUDFLARED_TUNNEL_TOKEN",
                 "HTTP_PROXY", "PYTHONPATH", "MCP_COMMAND", "OPENAI_API_KEY"):
        monkeypatch.setenv(name, "must-not-propagate")
    calls = []
    monkeypatch.setattr(runner.subprocess, "run", lambda *args, **kw: calls.append((args, {**kw, "env": dict(kw["env"])})) or
                        subprocess.CompletedProcess(args, 7))
    assert runner.main(["--run", "--tunnel-id", "tunnel_synthetic"]) == 7
    (argv,), kwargs = calls[0]
    assert len(calls) == 1
    assert "synthetic-secret" not in repr(argv)
    assert "synthetic-secret" not in capsys.readouterr().out
    assert kwargs["shell"] is False
    assert kwargs["cwd"] == runner.ROOT
    assert kwargs["env"]["CONTROL_PLANE_API_KEY"] == "synthetic-secret"
    assert "must-not-propagate" not in kwargs["env"].values()
    expected_command = subprocess.list2cmdline([
        str(runner.ROOT / ".venv-agentic/Scripts/python.exe"),
        str(runner.ROOT / "agent_kit/mcp_server.py"),
    ])
    assert argv[argv.index("--mcp.command") + 1] == expected_command
    assert '"' in expected_command  # Each absolute path contains spaces.
    assert "--granular" not in expected_command
    assert "--protocol-compatibility" not in expected_command
    assert "--control-plane.base-url=https://api.openai.com" in argv
    assert "--health.listen-addr=127.0.0.1:0" in argv
    assert "--mcp.stdio-send-initialized-notification=false" in argv
    assert "--log.http-raw-unsafe=false" in argv
    assert "--cloudflared.managed=false" in argv
    assert Path(argv[0]).is_absolute()
    assert os.environ["CONTROL_PLANE_API_KEY"] == "synthetic-secret"
    assert not list((runner.ROOT / ".remote-mcp").iterdir())


@pytest.mark.parametrize("cause", ["hash", "paused", "offline"])
def test_failure_never_launches_or_requests_credentials(setup_runner, monkeypatch, cause):
    runner = setup_runner
    if cause == "hash":
        monkeypatch.setattr(runner, "BINARY_SHA256", "wrong")
    elif cause == "paused":
        monkeypatch.setattr(runner, "inspect_status", lambda client: {"ready": False, "paused": True})
    else:
        monkeypatch.setattr(runner, "inspect_status", lambda client: (_ for _ in ()).throw(ValueError("private detail")))
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **k: pytest.fail("must not start"))
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("must not prompt"))
    assert runner.main(["--run"]) != 0


@pytest.mark.parametrize("tunnel_id", ["", "https://example.invalid", "tunnel_a b", "tunnel_a\narg", "tunnel_" + "a" * 129])
def test_invalid_tunnel_id_never_launches(setup_runner, monkeypatch, tunnel_id):
    runner = setup_runner
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **k: pytest.fail("must not start"))
    assert runner.main(["--run", "--tunnel-id", tunnel_id]) == 2


def test_hidden_interactive_credentials(setup_runner, monkeypatch, capsys):
    runner = setup_runner
    monkeypatch.delenv("CONTROL_PLANE_API_KEY", raising=False)
    monkeypatch.setattr("builtins.input", lambda prompt: "tunnel_synthetic")
    monkeypatch.setattr(runner.getpass, "getpass", lambda prompt: "hidden-synthetic-key")
    calls = []
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **kw: calls.append({**kw, "env": dict(kw["env"])}) or
                        subprocess.CompletedProcess(a, 0))
    assert runner.main(["--run"]) == 0
    assert calls[0]["env"]["CONTROL_PLANE_API_KEY"] == "hidden-synthetic-key"
    assert "hidden-synthetic-key" not in capsys.readouterr().out
    assert "CONTROL_PLANE_API_KEY" not in os.environ


def test_no_echo_fallback_is_refused(setup_runner, monkeypatch):
    import warnings
    runner = setup_runner
    monkeypatch.delenv("CONTROL_PLANE_API_KEY", raising=False)
    def unsafe_prompt(prompt):
        warnings.warn("Cannot hide input", runner.getpass.GetPassWarning)
        pytest.fail("must stop before plaintext fallback")
    monkeypatch.setattr(runner.getpass, "getpass", unsafe_prompt)
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **kw: pytest.fail("must not start"))
    assert runner.main(["--run", "--tunnel-id", "tunnel_synthetic"]) == 2


def test_child_launch_error_does_not_expose_details(setup_runner, monkeypatch, capsys):
    runner = setup_runner
    monkeypatch.setenv("CONTROL_PLANE_API_KEY", "synthetic-secret")
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError("synthetic-secret")))
    assert runner.main(["--run", "--tunnel-id", "tunnel_synthetic"]) == 2
    assert "synthetic-secret" not in capsys.readouterr().out


@pytest.mark.parametrize("missing", [".venv-agentic/Scripts/python.exe", "agent_kit/mcp_server.py"])
def test_missing_compact_runtime_fails_before_credentials_or_backend(setup_runner, monkeypatch, missing):
    runner = setup_runner
    (runner.ROOT / missing).unlink()
    monkeypatch.setattr(runner, "LocalKVMClient", lambda **kw: pytest.fail("must not read the local token"))
    monkeypatch.setattr("builtins.input", lambda *a: pytest.fail("must not request tunnel credentials"))
    monkeypatch.setattr(runner.getpass, "getpass", lambda *a: pytest.fail("must not request an API key"))
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **kw: pytest.fail("must not start"))
    assert runner.main(["--run"]) == 2


def test_legacy_protocol_is_forwarded_only_when_explicitly_requested(setup_runner, monkeypatch):
    runner = setup_runner
    monkeypatch.setenv("CONTROL_PLANE_API_KEY", "synthetic-secret")
    calls = []
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **kw: calls.append(a[0]) or
                        subprocess.CompletedProcess(a, 0))
    assert runner.main(["--run", "--tunnel-id", "tunnel_synthetic", "--protocol-compatibility"]) == 0
    argv = calls[0]
    expected_command = subprocess.list2cmdline([
        str(runner.ROOT / ".venv-agentic/Scripts/python.exe"),
        str(runner.ROOT / "agent_kit/mcp_server.py"),
        "--protocol-compatibility",
    ])
    assert argv[argv.index("--mcp.command") + 1] == expected_command
    assert "--mcp.stdio-send-initialized-notification=true" in argv
    assert "--granular" not in expected_command
