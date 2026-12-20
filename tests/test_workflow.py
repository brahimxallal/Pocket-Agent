"""Workflow discovery and filesystem boundaries, using local temporary fixtures."""

import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent_kit import script as S  # noqa: E402
from agent_kit.workflow import WorkflowLibrary  # noqa: E402


def write_workflow(root, name="sample", target_os="windows", script="KEY enter",
                   description="Open a sample terminal", params=""):
    folder = root / target_os
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.pks"
    path.write_text(f"# name: {name}\n# os: {target_os}\n"
                    f"# description: {description}\n# params: {params}\n"
                    "# verified: synthetic parse only, not run on a target\n\n" + script,
                    encoding="utf-8", newline="")
    return path


def test_discovery_describe_load_match_and_filter(tmp_path):
    root = tmp_path / "library"
    write_workflow(root, "windows.terminal")
    write_workflow(root, "windows.disk", script="READ AS disks", description="Read disk space")
    write_workflow(root, "gnome.terminal", "linux", description="Open GNOME terminal")
    write_workflow(root, "linux.network", "linux", description="Read network addresses")
    library = WorkflowLibrary(root)
    assert [entry["name"] for entry in library.list()] == [
        "gnome.terminal", "linux.network", "windows.disk", "windows.terminal"]
    assert len(library.list(os="windows")) == 2
    description = library.describe("windows.terminal")
    assert description["os"] == "windows"
    assert description["params"] == []
    assert description["script"].endswith("KEY enter")
    assert isinstance(library.load("windows.terminal"), S.Program)
    matches = library.match("open terminal network disk")
    assert len(matches) == 3
    assert all(item["score"] > 0 for item in matches)
    assert matches == sorted(matches, key=lambda item: (-item["score"], item["name"]))
    assert library.match("zzzzunrelated") == []
    assert all(item["os"] == "linux" for item in library.match("terminal", os="linux"))
    with pytest.raises(S.ScriptError, match="invalid_target_os"):
        library.list(os="../outside")


@pytest.mark.parametrize("name", ["../escape", "a/b", "a\\b", ".", "..", "UPPER",
                                  "a" * 49, "a\n", "/absolute", "C:drive", ""])
def test_names_never_become_paths(tmp_path, name):
    root = tmp_path / "library"
    root.mkdir()
    library = WorkflowLibrary(root, save_dir=tmp_path / "saved")
    for operation in (library.load, library.describe):
        with pytest.raises(S.ScriptError, match="invalid_workflow_name"):
            operation(name)
    with pytest.raises(S.ScriptError, match="invalid_workflow_name"):
        library.save_as(name, "KEY enter", target_os="windows", successful=True)


@pytest.mark.parametrize("modification,code", [
    (lambda text: text.replace("# name: sample", "# name: other"), "invalid_header"),
    (lambda text: text.replace("# os: windows", "# os: linux"), "invalid_header"),
    (lambda text: text.replace("# params: ", "# params: bad-name"), "invalid_header"),
    (lambda text: text.replace("# params: ", "# params: x,x"), "invalid_header"),
    (lambda text: text.replace("# description:", "# missing:"), "invalid_header"),
    (lambda text: text.replace("# name: sample", "# name: sample\n# name: sample"), "invalid_header"),
    (lambda text: text + "x" * 65536, "workflow_too_large"),
])
def test_invalid_headers_and_size_are_refused(tmp_path, modification, code):
    root = tmp_path / "library"
    path = write_workflow(root)
    path.write_text(modification(path.read_text(encoding="utf-8")), encoding="utf-8")
    with pytest.raises(S.ScriptError, match=code):
        WorkflowLibrary(root).load("sample")


def test_invalid_utf8_and_exact_size_boundary(tmp_path):
    root = tmp_path / "library"
    path = write_workflow(root)
    content = path.read_bytes()
    path.write_bytes(content + b"\n#" + b"x" * (65536 - len(content) - 2))
    assert WorkflowLibrary(root).describe("sample")["name"] == "sample"
    path.write_bytes(b"\xff")
    with pytest.raises(S.ScriptError, match="invalid_encoding"):
        WorkflowLibrary(root).load("sample")


@pytest.mark.parametrize("old_header", ["successful run reported by engine", "effect checkpoints passed"])
def test_pre_receipt_user_workflows_report_effect_unverified_without_rewriting_source(tmp_path, old_header):
    root, saved = tmp_path / "library", tmp_path / "saved"
    root.mkdir()
    saved.mkdir()
    path = saved / "user.sample.pks"
    original = ("# name: user.sample\n# os: windows\n# description: Sample\n# params: \n"
                f"# verified: {old_header}\n\nKEY enter").encode()
    path.write_bytes(original)
    library = WorkflowLibrary(root, save_dir=saved)

    report = library.describe("user.sample")
    assert report["verified"] == "run completed; application effect unverified"
    assert library.list("windows")[0]["verified"] == library.match("sample")[0]["verified"] == report["verified"]
    assert path.read_bytes() == original and report["script"] == original.decode()


def test_only_configured_os_directories_and_save_namespace_are_read(tmp_path):
    root = tmp_path / "library"
    write_workflow(root)
    outside = tmp_path / "elsewhere"
    write_workflow(outside, "other")
    # Unconfigured trees, nested files and other extensions are not scanned.
    (root / "secret.pks").write_bytes(b"\xff")
    (root / "not-an-os").mkdir()
    (root / "not-an-os" / "bad.pks").write_bytes(b"\xff")
    (root / "windows" / "nested").mkdir()
    (root / "windows" / "nested" / "bad.pks").write_bytes(b"\xff")
    (root / "windows" / "ignore.txt").write_bytes(b"\xff")
    saved = tmp_path / "saved"
    saved.mkdir()
    (saved / "unrelated.pks").write_bytes(b"\xff")
    library = WorkflowLibrary(root, save_dir=saved)
    assert [item["name"] for item in library.list()] == ["sample"]
    with pytest.raises(S.ScriptError, match="unknown_workflow"):
        library.load("other")


def test_duplicate_names_are_not_silently_resolved_to_the_wrong_os(tmp_path):
    root = tmp_path / "library"
    write_workflow(root)
    write_workflow(root, target_os="linux")
    with pytest.raises(S.ScriptError, match="ambiguous_workflow"):
        WorkflowLibrary(root).describe("sample")


@pytest.mark.parametrize("fixture_kind", ["filesystem", "metadata"])
def test_hardlinked_workflow_is_refused(tmp_path, monkeypatch, fixture_kind):
    root = tmp_path / "library"
    path = write_workflow(root)
    if fixture_kind == "filesystem":
        if not hasattr(os, "link"):
            pytest.skip("os.link is unavailable on this platform")
        os.link(path, tmp_path / "linked.pks")
    else:
        original = Path.lstat

        def lstat(candidate, *args, **kwargs):
            info = original(candidate, *args, **kwargs)
            if candidate == path:
                return SimpleNamespace(st_mode=info.st_mode, st_nlink=2)
            return info

        monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(S.ScriptError, match="workflow_link"):
        WorkflowLibrary(root).load("sample")


@pytest.mark.parametrize("kind", ["file", "os-directory", "root", "parent", "save"])
def test_symlinks_are_refused(tmp_path, kind):
    root = tmp_path / "library"
    path = write_workflow(root)
    saved = tmp_path / "saved"
    saved.mkdir()
    try:
        if kind == "file":
            target = tmp_path / "real.pks"
            path.rename(target)
            path.symlink_to(target)
        elif kind == "os-directory":
            (root / "windows").rename(tmp_path / "real-windows")
            (root / "windows").symlink_to(tmp_path / "real-windows", target_is_directory=True)
        elif kind == "root":
            root.rename(tmp_path / "real-root")
            root.symlink_to(tmp_path / "real-root", target_is_directory=True)
        elif kind == "parent":
            (tmp_path / "alias").symlink_to(tmp_path, target_is_directory=True)
            root = tmp_path / "alias" / "library"
        else:
            saved.rmdir()
            saved.symlink_to(tmp_path / "library", target_is_directory=True)
    except OSError as error:
        pytest.skip(f"OS does not permit synthetic symlink fixture: {error.winerror}")
    with pytest.raises(S.ScriptError, match="workflow_link"):
        library = WorkflowLibrary(root, save_dir=saved)
        library.save_as("new", "KEY enter", target_os="windows", successful=True)
        library.load("sample")


@pytest.mark.parametrize("kind", ["file", "os-directory", "root", "parent", "save"])
def test_windows_reparse_flags_are_refused_without_symlink_privileges(tmp_path, monkeypatch, kind):
    root = tmp_path / "library"
    path = write_workflow(root)
    saved = tmp_path / "saved"
    saved.mkdir()
    flagged = {"file": path, "os-directory": path.parent, "root": root,
               "parent": tmp_path, "save": saved}[kind]
    original = Path.lstat

    def lstat(candidate, *args, **kwargs):
        info = original(candidate, *args, **kwargs)
        if candidate == flagged:
            return SimpleNamespace(st_mode=info.st_mode, st_nlink=info.st_nlink,
                                   st_file_attributes=0x400)
        return info

    monkeypatch.setattr(Path, "lstat", lstat)
    with pytest.raises(S.ScriptError, match="workflow_link"):
        WorkflowLibrary(root, save_dir=saved).load("sample")


def test_save_requires_success_separate_directory_and_never_overwrites(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    saved = tmp_path / "saved"
    library = WorkflowLibrary(root, save_dir=saved)
    raw = 'TYPE  verbatim  \r\nEXPECT "Done|Termine"'
    with pytest.raises(S.ScriptError, match="run_not_successful"):
        library.save_as("demo", raw, target_os="windows", successful=False)
    assert not saved.exists()
    entry = library.save_as("demo", raw, target_os="windows", successful=True)
    assert entry["name"] == "user.demo"
    path = saved / "user.demo.pks"
    assert path.read_bytes().endswith(raw.encode("utf-8"))
    content = path.read_bytes()
    with pytest.raises(S.ScriptError, match="workflow_exists"):
        library.save_as("demo", "KEY enter", target_os="windows", successful=True)
    assert path.read_bytes() == content
    assert library.describe("user.demo")["script"].endswith(raw)
    assert len(library.list()) == 1
    for overlap in (root, root / "saved", tmp_path):
        with pytest.raises(S.ScriptError, match="workflow_directory_overlap"):
            WorkflowLibrary(root, save_dir=overlap)
    with pytest.raises(S.ScriptError, match="save_disabled"):
        WorkflowLibrary(root).save_as("demo", raw, target_os="windows", successful=True)


def test_save_header_injection_and_large_scripts_are_refused(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    saved = tmp_path / "saved"
    library = WorkflowLibrary(root, save_dir=saved)
    with pytest.raises(S.ScriptError, match="invalid_header"):
        library.save_as("demo", "KEY enter", target_os="windows", successful=True,
                        description="hello\n# name: injected")
    with pytest.raises(S.ScriptError, match="workflow_too_large"):
        library.save_as("demo", "#" + "x" * 65536, target_os="windows", successful=True)


@pytest.mark.skipif(not hasattr(os, "link"), reason="os.link is unavailable on this platform")
def test_save_existing_hardlink_is_refused(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    saved = tmp_path / "saved"
    library = WorkflowLibrary(root, save_dir=saved)
    saved.mkdir(exist_ok=True)
    existing = saved / "user.demo.pks"
    existing.write_text("unchanged", encoding="utf-8")
    os.link(existing, tmp_path / "hardlink.pks")
    with pytest.raises(S.ScriptError, match="workflow_exists"):
        library.save_as("demo", "KEY enter", target_os="windows", successful=True)
    assert existing.read_text(encoding="utf-8") == "unchanged"


@pytest.mark.parametrize("separator", ["\v", "\f", "\x85", "\u2028", "\u2029"])
def test_generated_headers_reject_all_line_separators(tmp_path, separator):
    root = tmp_path / "library"
    root.mkdir()
    library = WorkflowLibrary(root, save_dir=tmp_path / "saved")
    with pytest.raises(S.ScriptError, match="invalid_header"):
        library.save_as("demo", "KEY enter", target_os="windows", successful=True,
                        description="hello" + separator + "# name: injected")
    assert not (tmp_path / "saved").exists()


def test_shipped_workflows_expand_and_prevalidate_for_both_layouts():
    library = WorkflowLibrary()
    entries = library.list()
    expected = {"windows.run-dialog", "windows.terminal", "windows.elevated-powershell",
                "windows.settings", "windows.task-manager", "windows.lock",
                "windows.ipconfig", "windows.network-adapters", "windows.disk-space",
                "windows.failed-services", "windows.recent-errors", "windows.pending-reboot",
                "windows.dns-test", "gnome.terminal", "gnome.settings", "gnome.system-info",
                "linux.ip-addresses", "linux.network-devices", "linux.dns-status",
                "linux.disk-space", "linux.failed-services", "linux.recent-errors",
                "linux.memory"}
    browser_find = {os + ".browser-find" for os in ("windows", "linux", "macos")}
    assert {entry["name"] for entry in entries} == expected | browser_find
    assert all(entry["verified"] == "synthetic parse only, not run on a target" for entry in entries)
    params = {"uri": "ms-settings:display", "panel": "display", "host": "example.com"}
    diagnostics = expected - {"windows.run-dialog", "windows.terminal",
                              "windows.elevated-powershell", "windows.settings",
                              "windows.task-manager", "windows.lock", "gnome.terminal",
                              "gnome.settings", "gnome.system-info"}
    for entry in entries:
        for layout in ("us", "fr"):
            parsed = library.load(entry["name"])
            expanded = S.expand(parsed, library.load, params)
            S.prevalidate(expanded, layout=layout, target_os=entry["os"],
                          raw_points=False, profile_lock=False)
            assert all(not isinstance(s, S.Call) for s in expanded.statements)
            if entry["name"] in browser_find:
                requirement, shortcut, checkpoint = expanded.statements
                assert requirement.kind == "os" and requirement.values == (entry["os"],)
                combo = "cmd+f" if entry["os"] == "macos" else "ctrl+f"
                assert isinstance(shortcut, S.Key) and shortcut.combos == (combo,)
                assert isinstance(checkpoint, S.Expect) and checkpoint.condition.kind == "exact"
                continue
            checkpoints = [s for s in expanded.statements if isinstance(s, S.Expect)]
            assert checkpoints
            assert any(len(s.condition.patterns) >= 2 for s in checkpoints)
            if entry["name"] in diagnostics:
                assert isinstance(expanded.statements[-1], S.Read)
            assert len(S.sha256(expanded)) == 64
    elevated = S.expand(library.load("windows.elevated-powershell"), library.load, {})
    uac = [s for s in elevated.statements if isinstance(s, S.Expect)
           and "User Account Control" in s.condition.patterns]
    assert len(uac) == 1 and uac[0].on_failure == "stop"


def test_linux_workflows_use_phone_budgets_and_a_shell_readiness_checkpoint():
    library = WorkflowLibrary()
    terminal = library.load("gnome.terminal")
    checkpoints = [s for s in terminal.statements if isinstance(s, S.Expect)]
    assert len(checkpoints) == 3
    assert checkpoints[0].condition.region == "top"
    assert all(s.within >= 12000 and s.on_failure == "stop" for s in checkpoints)
    assert checkpoints[1].condition.kind == "stable"
    assert set(checkpoints[2].condition.patterns) == {"$", "#", ">"}
    for entry in library.list(os="linux"):
        if not entry["name"].startswith("linux.") or entry["name"] == "linux.browser-find":
            continue
        program = library.load(entry["name"])
        output_checkpoint = program.statements[-2]
        assert isinstance(output_checkpoint, S.Expect)
        assert output_checkpoint.condition.kind == "stable"
        assert output_checkpoint.within >= 12000
        assert output_checkpoint.on_failure == "stop"
        # Diagnostic output can span the whole terminal; do not silently crop it.
        assert isinstance(program.statements[-1], S.Read)
        assert program.statements[-1].region is None
