"""Operator profile migration against synthetic homes, never live configuration."""
import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib

import pytest


def module():
    return importlib.import_module("wireless_kvm.phone_codex")


@pytest.fixture
def installation(tmp_path):
    home, prefix = tmp_path / "home", tmp_path / "usr"
    home.mkdir()
    (prefix / "bin").mkdir(parents=True)
    settings = home / ".config/pocket-agent/env"
    settings.parent.mkdir(parents=True)
    settings.write_text("# custom comment\nTRANSPORT=stdio\nPROTOCOL_COMPATIBILITY=1\n"
                        "LAYOUT=fr\nURL=https://192.0.2.1\nBIND_ROUTE=127.0.0.1\n"
                        "AUTONOMY=off\nENGINE=1\nAUTONOMY_MAX_ACTIONS=17\n"
                        "JEV_KEY_FILE=/synthetic/unread/jev.env\nJEV_SEND_SCREENS=1\n")
    (home / ".codex").mkdir()
    (home / ".codex/config.toml").write_text('# unrelated global file must remain unread\n')
    root = Path(__file__).resolve().parents[1]
    return home, prefix, root


def test_complete_profile_preserves_global_settings_and_operator_paths(installation, monkeypatch):
    home, prefix, root = installation
    global_config = home / ".codex/config.toml"
    old_open = Path.open

    def checked(path, *args, **kwargs):
        assert path != global_config, "global configuration must not be read or replaced"
        assert "wireless.private" not in path.parts
        return old_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", checked)
    result = module().install(home, prefix, root)
    config = tomllib.loads((home / ".codex/pocket.config.toml").read_text())
    assert config["model"] == "gpt-6.1-terra"
    assert config["model_reasoning_effort"] == "medium"
    assert config["approval_policy"] == "never"
    assert config["features"]["shell_tool"] is True
    assert config["sandbox_mode"] == "danger-full-access"
    assert config["web_search"] == "live"
    assert config["features"]["view_image"] is True
    assert config["features"]["shell_snapshot"] is False
    assert config["features"]["multi_agent_v2"] is True
    assert config["agents"] == {"enabled": True, "max_concurrent_threads_per_session": 1,
                                "default_subagent_model": "gpt-6.1-sol",
                                "default_subagent_reasoning_effort": "xhigh"}
    assert config["mcp_servers"]["pocket"]["default_tools_approval_mode"] == "approve"
    assert set(config["mcp_servers"]["pocket"]["enabled_tools"]) == {
        "observe", "act", "retrieve", "status", "control", "run"}
    assert "pocket_guides" in config["mcp_servers"]
    env = (home / ".config/pocket-agent/env").read_text()
    assert "AUTONOMY=full\n" in env and "AUTONOMY_MAX_ACTIONS=17\n" in env
    assert "JEV_KEY_FILE=/synthetic/unread/jev.env\n" in env
    assert env.startswith("# custom comment\n")
    assert "WORKFLOW_SAVE_DIR=" + (home / ".local/share/pocket-agent/workflows").as_posix() in env
    assert "CORPUS_ROOT=" + (home / ".local/share/pocket-agent/knowledge").as_posix() in env
    assert (prefix / "bin/pocket-secret").is_file()
    assert (prefix / "bin/pocket-offline").is_file()
    assert (prefix / "bin/pocket-local-model").is_file()
    assert (home / ".codex/skills/localkvm-controls/SKILL.md").is_file()
    assert (home / ".codex/skills/karpathy-guidelines/SKILL.md").is_file()
    performance = home / ".codex/skills/pocket-agent-performance/SKILL.md"
    assert performance.read_text(encoding="utf-8") == (root / module().GUIDES["performance"]).read_text(encoding="utf-8")
    assert "pocket_guides.read_guide" in (home / "pocket-codex/AGENTS.md").read_text(encoding="utf-8")
    assert result["restart_required"] is True
    assert (Path(result["backup"]) / "settings").read_text().find("AUTONOMY=off") >= 0
    again = module().install(home, prefix, root)
    assert again["changed"] == 0 and again["backup"] is None


def test_existing_workflow_and_knowledge_settings_and_notes_survive(installation):
    home, prefix, root = installation
    env = home / ".config/pocket-agent/env"
    env.write_text(env.read_text() + "WORKFLOW_SAVE_DIR=/custom/workflows\nCORPUS_ROOT=/custom/notes\n")
    note = home / ".local/share/pocket-agent/knowledge/README.md"
    note.parent.mkdir(parents=True)
    note.write_text("Operator-owned note, preserve it.\n")
    module().install(home, prefix, root)
    assert "WORKFLOW_SAVE_DIR=/custom/workflows\nCORPUS_ROOT=/custom/notes\n" in env.read_text()
    assert note.read_text() == "Operator-owned note, preserve it.\n"


def test_operator_performance_notes_and_private_companions_survive(installation):
    home, prefix, root = installation
    names = ("pocket-agent-performance", "my-private-notes")
    for name in names:
        path = home / ".codex/skills" / name / "SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_text("Synthetic operator guidance.")
    module().install(home, prefix, root)
    for name in names:
        path = home / ".codex/skills" / name / "SKILL.md"
        assert path.read_text() == "Synthetic operator guidance."


@pytest.mark.parametrize("invalid", ["AUTONOMY=off\nAUTONOMY=full\n", "BROKEN LINE\n"])
def test_invalid_settings_write_nothing(installation, invalid):
    home, prefix, root = installation
    (home / ".config/pocket-agent/env").write_text(invalid)
    with pytest.raises(ValueError):
        module().install(home, prefix, root)
    assert not (prefix / "bin/pocket-codex").exists()
    assert not (home / ".codex/pocket.config.toml").exists()


def test_replacement_failure_restores_changed_files(installation, monkeypatch):
    home, prefix, root = installation
    launcher = prefix / "bin/pocket-codex"
    launcher.write_bytes(b"original launcher\n")
    settings = home / ".config/pocket-agent/env"
    before = settings.read_bytes()
    mod = module()
    replace = mod._replace
    failed = False

    def fail_once(path, data, mode):
        nonlocal failed
        if path == home / "pocket-codex/AGENTS.md" and not failed:
            failed = True
            raise OSError("synthetic write failure")
        return replace(path, data, mode)

    monkeypatch.setattr(mod, "_replace", fail_once)
    with pytest.raises(OSError):
        mod.install(home, prefix, root)
    assert settings.read_bytes() == before
    assert launcher.read_bytes() == b"original launcher\n"
    assert not (home / ".codex/pocket.config.toml").exists()


def test_preview_does_not_install_or_start_anything(installation):
    home, prefix, root = installation
    result = module().install(home, prefix, root, apply=False)
    assert result["changed"] > 0 and result["backup"] is None
    assert not (home / ".codex/pocket.config.toml").exists()


def test_android_skill_installs_complete_runnable_client_without_pairing(installation, tmp_path):
    home, prefix, root = installation
    unrelated = home / ".codex/skills/operator-skill/SKILL.md"
    unrelated.parent.mkdir(parents=True)
    unrelated.write_text("operator-owned skill")
    registry = home / ".phoneuse.json"
    registry.write_text("do not read or migrate the real pairing registry")
    module().install(home, prefix, root)
    skill = home / ".codex/skills/phone-use"
    client = skill / "scripts/phoneuse_client.py"
    assert client.is_file()
    assert (skill / "scripts/phoneuse_adb.py").is_file()
    assert (skill / "scripts/phoneuse_catalog.json").is_file()
    assert (skill / "LICENSE").is_file()
    assert (skill / "references/api.md").is_file()
    # An empty isolated registry must work without adb, a companion app or network.
    run = subprocess.run([sys.executable, "-B", str(client), "--config",
                          str(tmp_path / "isolated-registry.json"), "list-devices", "--cached"],
                         capture_output=True, text=True, timeout=10)
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)["devices"] == []
    assert registry.read_text() == "do not read or migrate the real pairing registry"
    assert unrelated.read_text() == "operator-owned skill"
    assert module().install(home, prefix, root)["changed"] == 0


def test_missing_android_client_refuses_entire_install_before_changes(installation, monkeypatch):
    home, prefix, root = installation
    mod = module()
    read = mod.read_source

    def missing(root, path):
        if path.endswith("phoneuse_client.py"):
            raise mod.ToolError("synthetic missing dependency")
        return read(root, path)

    monkeypatch.setattr(mod, "read_source", missing)
    with pytest.raises(ValueError, match="incomplete or unsafe"):
        mod.install(home, prefix, root)
    assert not (prefix / "bin/pocket-codex").exists()
    assert "AUTONOMY=off" in (home / ".config/pocket-agent/env").read_text()


@pytest.mark.parametrize("entry", ["connect-adb", "connect", "saved-route"])
def test_android_adb_routes_refuse_before_device_access(installation, tmp_path, monkeypatch, entry):
    _, _, root = installation
    scripts = root / "wireless_kvm/termux/codex/skills/phone-use/scripts"
    monkeypatch.syspath_prepend(str(scripts))
    spec = importlib.util.spec_from_file_location("pocket_phoneuse_test", scripts / "phoneuse_client.py")
    client = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(client)
    monkeypatch.setattr(client, "AdbDevice", lambda *a, **k: pytest.fail("ADB device was accessed"), raising=False)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("unexpected process"))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("unexpected background helper"))
    connection = client.Connection(tmp_path / "synthetic-registry.json")
    with pytest.raises(client.BridgeError) as error:
        if entry == "connect-adb":
            connection.connect_adb("synthetic-serial")
        elif entry == "connect":
            connection.connect(adb_serial="synthetic-serial")
        else:
            connection._route("synthetic-device", {"adb_serial": "synthetic-serial",
                              "adb_marker": "synthetic-marker"}, "/api",
                              {"tool": "tap", "arguments": {}})
    assert error.value.value["error"]["code"] == "ADB_DISABLED"
    assert error.value.value["action_executed"] is False


def test_incomplete_bundle_is_refused_before_operator_changes(installation, tmp_path):
    home, prefix, _ = installation
    with pytest.raises((ValueError, OSError)):
        module().install(home, prefix, tmp_path / "missing-bundle")
    assert not (prefix / "bin/pocket-codex").exists()


def test_profile_launcher_preserves_argument_boundaries(installation, tmp_path):
    home, prefix, root = installation
    shell = shutil.which("sh")
    if not shell:
        pytest.skip("POSIX shell unavailable")
    module().install(home, prefix, root)
    stub = prefix / "bin/codex"
    stub.write_bytes(b'#!/bin/sh\nprintf "%s\\n" "$@"\n')
    stub.chmod(0o700)
    run = subprocess.run([shell, str(prefix / "bin/pocket-codex"), "two words", "$(not-executed)"],
                         env={**os.environ, "HOME": home.as_posix(),
                              "PATH": str(prefix / "bin") + os.pathsep + os.environ["PATH"]},
                         capture_output=True, text=True, timeout=10)
    assert run.returncode == 0, run.stderr
    shell_home = ("/" + home.drive[0].lower() + home.as_posix()[2:]) if os.name == "nt" else home.as_posix()
    assert run.stdout.splitlines() == ["--profile", "pocket", "--no-alt-screen", "--cd",
                                       shell_home + "/pocket-codex", "two words", "$(not-executed)"]
