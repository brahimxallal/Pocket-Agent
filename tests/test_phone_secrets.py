"""Interactive enrollment against invented homes, values and terminal metadata."""

import io
import os
from pathlib import PurePosixPath
import stat
from types import SimpleNamespace
import warnings

import pytest

from agent_kit import file_secrets as files
from wireless_kvm import phone_secrets as phone
from test_file_secrets import SyntheticPOSIX


@pytest.fixture
def enrollment(tmp_path, monkeypatch):
    fake = SyntheticPOSIX()
    monkeypatch.setattr(files, "_os", fake)
    monkeypatch.setattr(files, "_POSIX", True)
    home = tmp_path / "home"
    settings = home / ".config/pocket-agent/env"
    settings.parent.mkdir(parents=True)
    settings.write_bytes(b"# synthetic operator settings\nTRANSPORT=stdio\nLAYOUT=fr\n"
                         b"TYPING_SECRETS=old\nOTHER=preserve=exactly\n")
    monkeypatch.setattr(phone.Path, "home", lambda: home)
    monkeypatch.setattr(phone, "_require_termux", lambda: None)
    monkeypatch.setattr(phone, "_require_interactive", lambda: None)
    answers = iter(["invented-private-sentinel"] * 2)
    monkeypatch.setattr(phone.getpass, "getpass", lambda *a, **k: next(answers))
    return home, settings, fake


def root_for(home):
    return home / ".local/share/pocket-agent/typing.private"


def test_list_before_first_enrollment_is_empty(enrollment, capsys):
    assert phone.main(["list"]) == 0
    assert capsys.readouterr().out == ""


def test_show_displays_only_named_credential_without_settings_or_tty(enrollment, monkeypatch, capsys):
    home, settings, fake = enrollment
    root = root_for(home)
    root.mkdir(parents=True)
    (root / "demo.secret").write_bytes(b"invented-private-sentinel")
    (root / "unrelated.secret").write_bytes(b"unrelated-synthetic-value")
    original_open = fake.open

    def scoped_open(path, flags, mode=0o777, *, dir_fd=None):
        resolved = fake.path(path, dir_fd)
        assert resolved != settings
        assert resolved != root / "unrelated.secret"
        return original_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(fake, "open", scoped_open)
    monkeypatch.setattr(phone, "_require_interactive", lambda: pytest.fail("show must work through the agent shell"))
    assert phone.main(["show", "demo"]) == 0
    output = capsys.readouterr()
    assert output.out == "invented-private-sentinel\n"
    assert output.err == ""


@pytest.mark.parametrize("arguments", [["show"], ["show", "../demo"], ["show", "*"],
                                       ["show", "demo", "extra"], ["show", "missing"]])
def test_invalid_show_has_no_secret_output(enrollment, arguments, capsys):
    assert phone.main(arguments) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == "Password operation refused.\n"


def test_show_keeps_existing_file_permission_checks(enrollment, capsys):
    home, _, fake = enrollment
    root = root_for(home)
    root.mkdir(parents=True)
    target = root / "demo.secret"
    target.write_bytes(b"invented-private-sentinel")
    fake.overrides[target] = {"st_mode": stat.S_IFREG | 0o644}
    assert phone.main(["show", "demo"]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "invented-private-sentinel" not in output.err


def test_missing_alias_in_existing_store_does_not_disclose_another_value(enrollment, capsys):
    home, _, fake = enrollment
    root = root_for(home)
    root.mkdir(parents=True)
    (root / "unrelated.secret").write_bytes(b"unrelated-synthetic-value")
    fake.reads.clear()
    assert phone.main(["show", "missing"]) == 1
    output = capsys.readouterr()
    assert output.out == ""
    assert "unrelated-synthetic-value" not in output.err
    assert fake.reads == []


def test_set_preserves_settings_and_creates_private_non_overwriting_backup(enrollment, capsys):
    home, settings, fake = enrollment
    before = settings.read_bytes()
    assert phone.main(["set", "demo"]) == 0
    root = root_for(home)
    assert (root / "demo.secret").read_bytes() == b"invented-private-sentinel"
    after = settings.read_bytes()
    assert after == before.replace(b"TYPING_SECRETS=old", b"TYPING_SECRETS=old,demo") + (
        "TYPING_SECRET_DIR=" + str(root) + "\n").encode()
    backups = list(settings.parent.glob(".env-before-typing-*.bak"))
    assert len(backups) == 1 and backups[0].read_bytes() == before
    created_files = [(flags, mode) for _, flags, mode in fake.creations if flags is not None]
    assert created_files and all(mode == 0o600 and flags & os.O_EXCL
                                 and flags & fake.O_NOFOLLOW for flags, mode in created_files)
    assert all(mode == 0o700 for _, flags, mode in fake.creations if flags is None)
    assert len(fake.permissions) == len(created_files)
    output = capsys.readouterr()
    assert "invented-private-sentinel" not in output.out + output.err
    assert "reopen pocket-codex" in output.out.lower()


def test_rotation_with_unchanged_settings_does_not_add_backups(enrollment, monkeypatch):
    home, settings, _ = enrollment
    assert phone.main(["set", "demo"]) == 0
    before = settings.read_bytes()
    phone._enroll(home, "demo", "another-invented-value")
    assert settings.read_bytes() == before
    assert (root_for(home) / "demo.secret").read_bytes() == b"another-invented-value"
    assert len(list(settings.parent.glob(".env-before-typing-*.bak"))) == 1


def test_mismatch_writes_nothing(enrollment, monkeypatch, capsys):
    home, settings, _ = enrollment
    before = settings.read_bytes()
    answers = iter(["invented-private-sentinel", "different-synthetic-value"])
    monkeypatch.setattr(phone.getpass, "getpass", lambda *a, **k: next(answers))
    assert phone.main(["set", "demo"]) == 1
    assert settings.read_bytes() == before
    assert not root_for(home).exists()
    output = capsys.readouterr()
    assert "invented-private-sentinel" not in output.out + output.err


@pytest.mark.parametrize("data", [b"A=one\nA=two\n", b"TYPING_SECRETS=a\nTYPING_SECRETS=b\n",
                                     b"TYPING_SECRET_DIR=a\nTYPING_SECRET_DIR=b\n", b"BROKEN LINE\n",
                                     b"TYPING_SECRETS=../bad\n", b"TYPING_SECRETS=a,,b\n"])
def test_invalid_or_duplicate_settings_leave_store_unchanged(enrollment, data):
    home, settings, _ = enrollment
    settings.write_bytes(data)
    assert phone.main(["set", "demo"]) == 1
    assert settings.read_bytes() == data
    assert not (root_for(home) / "demo.secret").exists()


@pytest.mark.parametrize("existing", [False, True])
def test_settings_replace_failure_rolls_back_secret(enrollment, monkeypatch, existing, capsys):
    home, settings, fake = enrollment
    root = root_for(home)
    root.mkdir(parents=True)
    target = root / "demo.secret"
    if existing:
        target.write_bytes(b"prior-synthetic-value")
    before = settings.read_bytes()
    replace = fake.replace

    def fail_settings(source, destination, **kwargs):
        if fake.path(destination, kwargs.get("dst_dir_fd")) == settings:
            raise OSError("invented-private-sentinel")
        replace(source, destination, **kwargs)

    monkeypatch.setattr(fake, "replace", fail_settings)
    assert phone.main(["set", "demo"]) == 1
    assert settings.read_bytes() == before
    assert target.read_bytes() == b"prior-synthetic-value" if existing else not target.exists()
    assert not list(root.glob("*.tmp"))
    output = capsys.readouterr()
    assert "invented-private-sentinel" not in output.out + output.err


def test_secret_replace_failure_preserves_both_originals(enrollment, monkeypatch):
    home, settings, fake = enrollment
    root = root_for(home)
    root.mkdir(parents=True)
    target = root / "demo.secret"
    target.write_bytes(b"prior-synthetic-value")
    before = settings.read_bytes()
    replace = fake.replace

    def fail_secret(source, destination, **kwargs):
        if fake.path(destination, kwargs.get("dst_dir_fd")) == target:
            raise OSError("synthetic failure")
        replace(source, destination, **kwargs)

    monkeypatch.setattr(fake, "replace", fail_secret)
    assert phone.main(["set", "demo"]) == 1
    assert target.read_bytes() == b"prior-synthetic-value"
    assert settings.read_bytes() == before


@pytest.mark.parametrize("target,overrides", [
    ("root", {"st_mode": stat.S_IFDIR | 0o755}),
    ("root", {"st_mode": stat.S_IFLNK | 0o700}),
    ("settings", {"st_nlink": 2}),
    ("settings", {"st_mode": stat.S_IFREG | 0o644}),
    ("settings", {"st_file_attributes": 0x400}),
    ("secret", {"st_nlink": 2}),
    ("secret", {"st_mode": stat.S_IFLNK | 0o600}),
])
def test_unsafe_paths_are_not_changed(enrollment, target, overrides):
    home, settings, fake = enrollment
    root = root_for(home)
    root.mkdir(parents=True)
    secret = root / "demo.secret"
    secret.write_bytes(b"prior-synthetic-value")
    before = settings.read_bytes()
    fake.overrides[{"root": root, "settings": settings, "secret": secret}[target]] = overrides
    assert phone.main(["set", "demo"]) == 1
    assert settings.read_bytes() == before
    assert secret.read_bytes() == b"prior-synthetic-value"


def test_list_reads_alias_metadata_only(enrollment, monkeypatch, capsys):
    home, _, fake = enrollment
    root = root_for(home)
    root.mkdir(parents=True)
    (root / "demo.secret").write_bytes(b"invented-private-sentinel")
    monkeypatch.setattr(fake, "read", lambda *a: pytest.fail("list read a value"))
    monkeypatch.setattr(phone.getpass, "getpass", lambda *a: pytest.fail("list prompted"))
    assert phone.main(["list"]) == 0
    assert capsys.readouterr().out == "demo\n"


@pytest.mark.parametrize("argv", [["set", "../bad"], ["set", "demo", "invented-private-sentinel"],
                                   ["show", "demo"], ["get", "demo"], []])
def test_no_value_argument_or_printing_operation(enrollment, argv, capsys, monkeypatch):
    monkeypatch.setattr(phone.getpass, "getpass", lambda *a: pytest.fail("invalid invocation prompted"))
    assert phone.main(argv) == 1
    output = capsys.readouterr()
    assert "invented-private-sentinel" not in output.out + output.err


def test_real_gate_refuses_windows_and_spoofed_prefix(monkeypatch, capsys):
    monkeypatch.setenv("PREFIX", "/data/data/com.termux/files/usr")
    monkeypatch.setattr(phone.getpass, "getpass", lambda *a: pytest.fail("non-Termux prompted"))
    assert phone.main(["set", "demo"]) == 1
    assert capsys.readouterr().out == ""


def test_pipe_is_refused_before_getpass(enrollment, monkeypatch):
    # Restore the production gate instead of accepting a mocked interactive session.
    monkeypatch.undo()
    monkeypatch.setattr(phone, "_require_termux", lambda: None)
    monkeypatch.setattr(phone.sys, "stdin", io.StringIO("invented-private-sentinel\n"))
    monkeypatch.setattr(phone.getpass, "getpass", lambda *a: pytest.fail("pipe reached getpass"))
    assert phone.main(["set", "demo"]) == 1


@pytest.mark.parametrize("setting_bytes", [
    b"# comment\r\nTRANSPORT=stdio\r\nOTHER=preserve=exactly\r\n",
    b"OTHER=preserve=exactly",
    b"TYPING_SECRETS=\nOTHER=preserve=exactly\n",
])
def test_settings_missing_aliases_and_line_endings_are_preserved(enrollment, setting_bytes):
    home, settings, _ = enrollment
    settings.write_bytes(setting_bytes)
    phone._enroll(home, "demo", "invented-private-sentinel")
    result = settings.read_bytes()
    assert setting_bytes.replace(b"TYPING_SECRETS=\n", b"TYPING_SECRETS=demo\n") in result
    assert b"TYPING_SECRETS=demo\n" in result


@pytest.mark.parametrize("failure", ["write", "fsync", "backup"])
def test_staging_failure_never_changes_existing_credentials(enrollment, monkeypatch, failure):
    home, settings, fake = enrollment
    root = root_for(home)
    root.mkdir(parents=True)
    target = root / "demo.secret"
    target.write_bytes(b"prior-synthetic-value")
    before = settings.read_bytes()

    def fail(*args, **kwargs):
        raise OSError("invented-private-sentinel")

    if failure == "backup":
        stage = phone._stage

        def stage_without_backup(*args, **kwargs):
            return fail() if kwargs.get("backup") else stage(*args, **kwargs)

        monkeypatch.setattr(phone, "_stage", stage_without_backup)
    else:
        monkeypatch.setattr(fake, failure, fail)
    assert phone.main(["set", "demo"]) == 1
    assert target.read_bytes() == b"prior-synthetic-value"
    assert settings.read_bytes() == before
    assert not list(root.glob("*.tmp"))
    assert not list(settings.parent.glob("*.tmp"))


def test_existing_backup_is_never_overwritten(enrollment, monkeypatch):
    home, settings, _ = enrollment
    before = settings.read_bytes()
    backup = settings.parent / ".env-before-typing-fixed.bak"
    backup.write_bytes(b"older-synthetic-settings")
    identifiers = iter(["value", "settings", "fixed"])
    monkeypatch.setattr(phone.uuid, "uuid4", lambda: SimpleNamespace(hex=next(identifiers)))
    assert phone.main(["set", "demo"]) == 1
    assert backup.read_bytes() == b"older-synthetic-settings"
    assert settings.read_bytes() == before
    assert not (root_for(home) / "demo.secret").exists()


@pytest.mark.parametrize("value", ["", "a\nb", "a\rb", "a\0b", "\ufeffa", "x" * 1281])
def test_invalid_prompted_values_never_change_settings(enrollment, monkeypatch, value):
    home, settings, _ = enrollment
    before = settings.read_bytes()
    monkeypatch.setattr(phone.getpass, "getpass", lambda *a, **k: value)
    assert phone.main(["set", "demo"]) == 1
    assert settings.read_bytes() == before
    assert not root_for(home).exists()


def test_getpass_echo_fallback_is_refused(enrollment, monkeypatch):
    home, _, _ = enrollment

    def fallback(*args, **kwargs):
        warnings.warn("synthetic echo fallback", phone.getpass.GetPassWarning)
        pytest.fail("echo fallback continued")

    monkeypatch.setattr(phone.getpass, "getpass", fallback)
    assert phone.main(["set", "demo"]) == 1
    assert not root_for(home).exists()


@pytest.mark.parametrize("platform", ["linux", "android"])
def test_native_termux_gate_checks_interpreter_not_only_prefix(monkeypatch, platform):
    prefix = "/data/data/com.termux/files/usr"
    monkeypatch.setenv("PREFIX", prefix)
    monkeypatch.setattr(files, "_POSIX", True)
    monkeypatch.setattr(phone.sys, "platform", platform)
    monkeypatch.setattr(phone.sys, "base_prefix", prefix)
    monkeypatch.setattr(phone.sys, "executable", prefix + "/bin/python")
    monkeypatch.setattr(phone, "Path", PurePosixPath)
    assert phone._require_termux() is None
    monkeypatch.setattr(phone.sys, "executable", "/usr/bin/python")
    with pytest.raises(files.SecretError):
        phone._require_termux()


@pytest.mark.parametrize("tty_available", [False, True])
def test_real_interactive_gate_requires_controlling_tty(monkeypatch, tty_available):
    stream = SimpleNamespace(isatty=lambda: True, fileno=lambda: 123)
    monkeypatch.setattr(phone.sys, "stdin", stream)
    monkeypatch.setattr(phone.sys, "stderr", stream)
    opened = []
    closed = []
    fake_os = SimpleNamespace(
        isatty=lambda fd: fd == 123 or tty_available,
        open=lambda *args: opened.append(args) or 456,
        close=closed.append, O_RDWR=2, O_NOCTTY=0,
    )
    monkeypatch.setattr(phone, "os", fake_os)
    if tty_available:
        assert phone._require_interactive() is None
    else:
        with pytest.raises(files.SecretError):
            phone._require_interactive()
    assert opened[0][0] == "/dev/tty"
    assert closed == [456]
