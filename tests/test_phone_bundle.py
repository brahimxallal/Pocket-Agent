"""Bundle tests use a synthetic source tree, never operator runtime data."""

import ast
import gzip
import hashlib
import importlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tarfile

import pytest


def bundle_module():
    return importlib.import_module("wireless_kvm.phone_bundle")


def plant(root, path, content=b"synthetic fixture\n"):
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(content)
    return file


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "source"
    for name in ("agent_kit/__init__.py", "agent_kit/typing_secrets.py",
                 "wireless_kvm/remote.py", "kvm/keys.py", "workflows/linux/demo.pks",
                 "requirements-agentic.txt", "wireless_kvm/termux/install.sh",
                 "wireless_kvm/termux/service/run", "docs/phone-controller.md",
                 "docs/hardware-acceptance.md", "docs/codex-on-phone.md"):
        plant(root, name)
    return root


def members(path):
    with tarfile.open(path, "r:gz") as archive:
        return {m.name: (m, archive.extractfile(m).read()) for m in archive.getmembers()}


def test_allowlist_and_denylist_win_without_reading_forbidden_files(tree, tmp_path, monkeypatch):
    blocked = ["agent-token", "config.json", "state.json", "mcp-client.json",
               "notes.private", "cert.pem", "secret.key", ".env", ".env.prod",
               "settings.local.h", "cache.sqlite3", "cache.db", "http-token.txt"]
    dirs = ["wireless.private", "logs", "runs", "backups", ".tools", ".tmp",
            ".git", ".venv-agentic", "__pycache__", "workstation-upgrade",
            "managed_components", ".pio", "token.py"]
    forbidden = set()
    for name in blocked:
        forbidden.add(plant(tree, "agent_kit/" + name))
        forbidden.add(plant(tree, "wireless_kvm/termux/" + name))
    for name in dirs:
        forbidden.add(plant(tree, "agent_kit/" + name + "/payload.py"))
    for name in ("wireless_kvm/d7_test.py", "wireless_kvm/d7_more.py",
                 "agent_kit/start_model.py", "wireless_kvm/termux/start.ps1",
                 "wireless_kvm/termux/start.bat", "agent_kit/image.png",
                 "docs/unrelated.md", "unlisted.py"):
        forbidden.add(plant(tree, name))
    original = Path.open
    original_os_open = os.open

    def checked_open(path, *args, **kwargs):
        assert path not in forbidden, "forbidden file opened"
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", checked_open)

    def checked_os_open(path, *args, **kwargs):
        assert Path(path) not in forbidden, "forbidden file opened"
        return original_os_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", checked_os_open)
    output = tmp_path / "phone.tar.gz"
    report = bundle_module().build_bundle(output, root=tree)
    result = members(output)
    expected = {"agent_kit/__init__.py", "agent_kit/typing_secrets.py",
                "wireless_kvm/remote.py", "kvm/keys.py", "workflows/linux/demo.pks",
                "requirements-agentic.txt", "wireless_kvm/termux/install.sh",
                "wireless_kvm/termux/service/run", "docs/phone-controller.md",
                "docs/hardware-acceptance.md", "docs/codex-on-phone.md", "MANIFEST.json"}
    assert set(result) == {"pocket-agent/" + name for name in expected}
    assert report["members"] == len(result)
    assert report["total_bytes"] == sum(len(data) for _, data in result.values())
    assert report["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()


def test_deterministic_headers_modes_and_manifest(tree, tmp_path):
    first, second = tmp_path / "one.tar.gz", tmp_path / "two.tar.gz"
    bundle_module().build_bundle(first, root=tree)
    for path in tree.rglob("*"):
        os.utime(path, (123456789, 123456789))
    bundle_module().build_bundle(second, root=tree)
    assert first.read_bytes() == second.read_bytes()
    assert first.read_bytes()[4:8] == b"\0" * 4
    result = members(first)
    assert list(result) == sorted(result)
    manifest = json.loads(result["pocket-agent/MANIFEST.json"][1])
    assert manifest == {"files": [
        {"path": name.removeprefix("pocket-agent/"), "size": len(data),
         "sha256": hashlib.sha256(data).hexdigest()}
        for name, (_, data) in result.items() if not name.endswith("/MANIFEST.json")
    ]}
    for name, (entry, _) in result.items():
        assert entry.mtime == entry.uid == entry.gid == 0
        assert entry.uname == entry.gname == ""
        assert entry.mode == (0o755 if name.endswith((".sh", "/run")) else 0o644)
        assert entry.isfile()
    assert gzip.decompress(first.read_bytes())


def test_optional_tests_are_explicit(tree, tmp_path):
    names = ["wireless_fake_v3.py", "wireless_fake_legacy.py", "test_timeline.py", "test_sequence_wire.py",
             "test_wireless_sequence.py", "benchmark_wireless_sequence.py", "test_script.py", "test_workflow.py",
             "test_engine.py", "test_agentic_engine.py", "test_http_transport.py",
             "test_textreader.py", "benchmark_textreader.py", "conftest.py", "conformance/sequence_vectors.txt"]
    for name in names + ["test_unrelated.py", "conformance/token.txt"]:
        plant(tree, "tests/" + name)
    plain, full = tmp_path / "plain.gz", tmp_path / "full.gz"
    bundle_module().build_bundle(plain, root=tree)
    bundle_module().build_bundle(full, root=tree, with_tests=True)
    assert not any("/tests/" in name for name in members(plain))
    assert {name for name in members(full) if "/tests/" in name} == {
        "pocket-agent/tests/" + name for name in names}


def test_upgrade_guides_and_tests_ship_without_model_or_apk(tree, tmp_path):
    included = ["docs/iphone-target.md", "docs/pocket-offline.md",
                "tests/test_ios_target.py", "tests/test_offline.py", "tests/test_offline_runtime.py",
                "tests/test_jev_startup.py", "tests/test_jev_eval.py"]
    for name in included + ["models/model.gguf", "PhoneUse.apk"]:
        plant(tree, name)
    output = tmp_path / "upgrades.tar.gz"
    bundle_module().build_bundle(output, root=tree, with_tests=True)
    files = members(output)
    assert all("pocket-agent/" + name in files for name in included)
    assert not any(name.endswith((".gguf", ".apk")) for name in files)


def test_complete_phone_profile_has_every_local_guide(tmp_path):
    from wireless_kvm.phone_guides import GUIDES
    output = tmp_path / "complete-phone.gz"
    bundle_module().build_bundle(output, with_tests=True)
    payloads = members(output)
    for path in GUIDES.values():
        assert "pocket-agent/" + path in payloads
    for path in ("wireless_kvm/phone_guides.py", "wireless_kvm/phone_codex.py",
                 "wireless_kvm/termux/codex/AGENTS.md", "wireless_kvm/termux/codex/pocket-codex.sh",
                 "tests/test_phone_guides.py", "tests/test_phone_codex.py", "tests/test_wireless_agent.py",
                 "tests/test_tailnet_capture_phase.py",
                 "tests/wireless_uart.cpp", "firmware/wireless_common/wireless_wire.h"):
        assert "pocket-agent/" + path in payloads


def test_real_bundle_includes_transitive_local_test_helpers(tmp_path):
    output = tmp_path / "phone.gz"
    bundle_module().build_bundle(output, with_tests=True)
    payloads = members(output)
    local_names = {path.stem for path in Path(__file__).parent.glob("*.py")}
    for name, (_, data) in payloads.items():
        if not name.startswith("pocket-agent/tests/") or not name.endswith(".py"):
            continue
        for node in ast.walk(ast.parse(data)):
            if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                imports = [node.module.split(".")[0]]
            elif isinstance(node, ast.Import):
                imports = [item.name.split(".")[0] for item in node.names]
            else:
                continue
            for dependency in set(imports) & local_names:
                required = "pocket-agent/tests/" + dependency + ".py"
                if required not in payloads:
                    pytest.fail(f"{name} requires {required}")


def test_termux_archive_has_lf_even_from_windows_checkout(tree, tmp_path):
    script = plant(tree, "wireless_kvm/termux/pocket-agent.sh")
    original = b"#!/data/data/com.termux/files/usr/bin/sh\r\nexit 0\r\n"
    script.write_bytes(original)
    output = tmp_path / "phone.gz"
    bundle_module().build_bundle(output, root=tree)
    with tarfile.open(output) as archive:
        data = archive.extractfile("pocket-agent/wireless_kvm/termux/pocket-agent.sh").read()
        manifest = json.load(archive.extractfile("pocket-agent/MANIFEST.json"))
    assert data == original.replace(b"\r\n", b"\n")
    item = next(item for item in manifest["files"] if item["path"].endswith("pocket-agent.sh"))
    assert item["sha256"] == hashlib.sha256(data).hexdigest() and item["size"] == len(data)
    assert script.read_bytes() == original


def test_links_refused(tree, tmp_path):
    target = plant(tmp_path, "external.py")
    try:
        (tree / "agent_kit/link.py").symlink_to(target)
    except OSError:
        pytest.skip("OS does not permit creating symlinks")
    with pytest.raises(ValueError, match="link"):
        bundle_module().build_bundle(tmp_path / "phone.gz", root=tree)


@pytest.mark.parametrize("kind", ["reparse", "symlink"])
def test_link_metadata_refused(tree, tmp_path, monkeypatch, kind):
    original = Path.lstat
    candidate = tree / "agent_kit/__init__.py"

    def lstat(path, *args, **kwargs):
        info = original(path, *args, **kwargs)
        if path == candidate:
            from types import SimpleNamespace
            return SimpleNamespace(st_mode=stat.S_IFLNK if kind == "symlink" else info.st_mode,
                                   st_file_attributes=0x400 if kind == "reparse" else 0)
        return info

    monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(ValueError, match="link"):
        bundle_module().build_bundle(tmp_path / "phone.gz", root=tree)


def test_linked_root_refused(tree, tmp_path):
    alias = tmp_path / "alias"
    try:
        alias.symlink_to(tree, target_is_directory=True)
    except OSError:
        pytest.skip("OS does not permit creating symlinks")
    with pytest.raises(ValueError, match="link"):
        bundle_module().build_bundle(tmp_path / "phone.gz", root=alias)


def test_cli_prints_only_summary(tree, tmp_path, capsys):
    output = tmp_path / "phone.gz"
    assert bundle_module().main(["--root", str(tree), "--output", str(output)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert set(report) == {"members", "total_bytes", "sha256"}
    assert str(tree) not in json.dumps(report)


@pytest.mark.parametrize("entry", ["agent_kit.mcp_server", "agent_kit.http_transport",
                                 "agent_kit.driver", "wireless_kvm.remote", "wireless_kvm.preflight"])
def test_real_bundle_isolated_imports(tmp_path, entry):
    output = tmp_path / "phone.tar.gz"
    bundle_module().build_bundle(output, with_tests=True)
    with tarfile.open(fileobj=io.BytesIO(output.read_bytes())) as archive:
        archive.extractall(tmp_path / "extracted", filter="data")
    root = tmp_path / "extracted/pocket-agent"
    entries = [entry]
    code = (
        "import sys,importlib,json; sys.path.insert(0,sys.argv[1]); results=[]\n"
        "for name in json.loads(sys.argv[2]):\n"
        " try:\n"
        "  module=importlib.import_module(name)\n"
        "  assert __import__('pathlib').Path(module.__file__).is_relative_to(sys.argv[1])\n"
        "  results.append([name, 'ok'])\n"
        " except ModuleNotFoundError as e:\n"
        "  if e.name not in ('numpy','PIL','onnxruntime','cv2','rapidocr','yaml','shapely','pyclipper'): raise\n"
        "  results.append([name, e.name])\n"
        "print(json.dumps(results))\n"
    )
    result = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(root), json.dumps(entries)],
                            cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    results = json.loads(result.stdout)
    # B02 supplies preflight; all entry points must import from the extracted tree.
    assert [name for name, _ in results] == entries
    missing = [dependency for _, dependency in results if dependency != "ok"]
    if missing:
        pytest.skip("OCR dependencies unavailable: " + ", ".join(sorted(set(missing))))
