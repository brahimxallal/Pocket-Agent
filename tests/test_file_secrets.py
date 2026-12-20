"""Synthetic files and POSIX metadata only; never open an operator store."""

import hashlib
import os
from pathlib import Path
import re
import stat
import traceback
from types import SimpleNamespace

import pytest

from agent_kit import file_secrets as files
from agent_kit.typing_secrets import (
    SecretError, bind_references, parse_template, resolve_template,
)


class SyntheticPOSIX:
    """Exercise descriptor-relative operations on Windows using invented metadata."""

    O_DIRECTORY = 0x10000000
    O_NOFOLLOW = 0x20000000
    O_PATH = 0x40000000

    def __init__(self):
        self.directories = {}
        self.overrides = {}
        self.reads = []
        self.creations = []
        self.permissions = []

    def __getattr__(self, name):
        return getattr(os, name)

    def geteuid(self):
        return 1234

    def path(self, path, dir_fd=None):
        return self.directories[dir_fd] / path if dir_fd is not None else Path(path)

    def metadata(self, result, path):
        attrs = {key: getattr(result, key) for key in dir(result) if key.startswith("st_")}
        attrs.update(st_uid=1234, st_mode=(stat.S_IFDIR | 0o700 if path.is_dir()
                                        else stat.S_IFREG | 0o600))
        if os.name == "nt":
            # Windows stat reports birth time here while fstat may report change
            # time. This POSIX fake uses one clock; native tests cover real ctime.
            attrs["st_ctime_ns"] = result.st_mtime_ns
        attrs.update(self.overrides.get(path, {}))
        return SimpleNamespace(**attrs)

    def stat(self, path, *, dir_fd=None, follow_symlinks=True):
        path = self.path(path, dir_fd)
        return self.metadata(os.stat(path, follow_symlinks=follow_symlinks), path)

    def open(self, path, flags, mode=0o777, *, dir_fd=None):
        path = self.path(path, dir_fd)
        if path.exists():
            info = self.stat(path, follow_symlinks=False)
            if flags & self.O_NOFOLLOW and (stat.S_ISLNK(info.st_mode)
                                          or getattr(info, "st_file_attributes", 0) & 0x400):
                raise OSError("invented-private-sentinel")
        if flags & self.O_DIRECTORY:
            if not path.is_dir():
                raise OSError("invented-private-sentinel")
            descriptor = 100000 + len(self.directories)
            while descriptor in self.directories:
                descriptor += 1
            self.directories[descriptor] = path
            return descriptor
        if flags & os.O_CREAT:
            self.creations.append((path, flags, mode))
        flags = (flags & ~(self.O_DIRECTORY | self.O_NOFOLLOW)) | getattr(os, "O_BINARY", 0)
        return os.open(path, flags, mode)

    def fstat(self, fd):
        if fd in self.directories:
            return self.stat(self.directories[fd])
        info = os.fstat(fd)
        attrs = {key: getattr(info, key) for key in dir(info) if key.startswith("st_")}
        attrs.update(st_uid=1234, st_mode=stat.S_IFREG | 0o600)
        if os.name == "nt":
            attrs["st_ctime_ns"] = info.st_mtime_ns
        return SimpleNamespace(**attrs)

    def close(self, fd):
        if fd in self.directories:
            del self.directories[fd]
        else:
            os.close(fd)

    def read(self, fd, size):
        self.reads.append(size)
        return os.read(fd, size)

    def mkdir(self, path, mode=0o777, *, dir_fd=None):
        self.creations.append((self.path(path, dir_fd), None, mode))
        os.mkdir(self.path(path, dir_fd), mode)

    def unlink(self, path, *, dir_fd=None):
        os.unlink(self.path(path, dir_fd))

    def replace(self, source, target, *, src_dir_fd=None, dst_dir_fd=None):
        os.replace(self.path(source, src_dir_fd), self.path(target, dst_dir_fd))

    def listdir(self, fd):
        return os.listdir(self.directories[fd])

    def fchmod(self, fd, mode):
        assert mode == 0o600
        self.permissions.append((fd, mode))


@pytest.fixture
def store(tmp_path, monkeypatch):
    fake = SyntheticPOSIX()
    monkeypatch.setattr(files, "_os", fake)
    monkeypatch.setattr(files, "_POSIX", True)
    root = tmp_path / "typing.private"
    root.mkdir()
    (root / "demo.secret").write_bytes(b"invented-private-sentinel")
    return root, fake, files.FileCredentialResolver(root)


def assert_static(callback):
    with pytest.raises(SecretError) as error:
        callback()
    assert error.value.__context__ is None
    assert error.value.__cause__ is None
    rendered = "".join(traceback.format_exception(error.value))
    assert "invented-private-sentinel" not in rendered
    assert str(error.value) in ("Secret is unavailable.", "Invalid secret template or name.")


def test_traversal_does_not_require_read_permission_on_android_ancestors(store, monkeypatch):
    root, fake, resolver = store
    original_open = fake.open

    def execute_only_ancestors(path, flags, mode=0o777, *, dir_fd=None):
        full = fake.path(path, dir_fd)
        if full != root and root.is_relative_to(full) and not flags & fake.O_PATH:
            raise PermissionError("synthetic Android ancestor is search-only")
        return original_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(fake, "open", execute_only_ancestors)
    assert resolver.resolve("demo").value == "invented-private-sentinel"


def test_unrelated_directory_entry_changes_do_not_invalidate_identity(store, monkeypatch):
    _, fake, resolver = store
    original_fstat = fake.fstat

    def directory_activity(fd):
        info = original_fstat(fd)
        if fd in fake.directories:
            info.st_mtime_ns += 1
            info.st_size += 1
        return info

    monkeypatch.setattr(fake, "fstat", directory_activity)
    assert resolver.resolve("demo").value == "invented-private-sentinel"


@pytest.mark.skipif(os.name != "posix", reason="native POSIX/Termux acceptance")
def test_native_owner_only_store_resolves_and_lists_without_fake_filesystem(tmp_path):
    from wireless_kvm.phone_secrets import _aliases, _enroll
    home = tmp_path / "synthetic-home"
    settings = home / ".config/pocket-agent"
    settings.mkdir(parents=True, mode=0o700)
    (settings / "env").write_text("TRANSPORT=stdio\n")
    (settings / "env").chmod(0o600)
    _enroll(home, "native-test", "invented-value")
    resolver = files.FileCredentialResolver(home / ".local/share/pocket-agent/typing.private")
    assert resolver.resolve("native-test").value == "invented-value"
    assert _aliases(home) == ["native-test"]


def test_round_trip_metadata_only_binding_and_rotation(store, monkeypatch):
    root, fake, resolver = store
    template = parse_template("{{secret:demo}}", frozenset(["demo"]))
    references = bind_references(template, resolver)
    assert fake.reads == []
    version = references[0]["last_written"]
    assert re.fullmatch("[0-9a-f]{16}", version)
    assert version != hashlib.sha256(b"invented-private-sentinel").hexdigest()[:16]
    snapshot = resolver.resolve("demo")
    assert snapshot.version == version
    assert snapshot.value == "invented-private-sentinel"
    assert "invented-private-sentinel" not in repr(snapshot) + repr(resolver)
    replacement = root / "new"
    replacement.write_bytes(b"another-invented-value")
    replacement.replace(root / "demo.secret")
    assert resolver.version("demo") != version
    with pytest.raises(SecretError) as error:
        resolve_template(template, references, resolver)
    assert error.value.code == "typing_secret_changed"


@pytest.mark.parametrize("name", ["", "../demo", "/demo", "a.b", "A", "x" * 33, None])
@pytest.mark.parametrize("operation", ["version", "resolve"])
def test_invalid_names_never_open_files(store, monkeypatch, name, operation):
    _, fake, resolver = store
    monkeypatch.setattr(fake, "open", lambda *a, **k: pytest.fail("invalid name opened a file"))
    assert_static(lambda: getattr(resolver, operation)(name))


@pytest.mark.parametrize("data", [b"", b"x" * 1281, b"x" * 5121, b"\xff", b"x\0y",
                                     b"x\ny", b"x\ry", b"\xef\xbb\xbfx", b"x\xef\xbb\xbf"])
def test_invalid_and_bounded_values(store, data):
    root, fake, resolver = store
    (root / "demo.secret").write_bytes(data)
    assert_static(lambda: resolver.resolve("demo"))
    assert all(size <= 5121 for size in fake.reads)


def test_maximum_utf8_value_is_accepted(store):
    root, _, resolver = store
    (root / "demo.secret").write_bytes(("\U0001f600" * 1280).encode())
    assert len(resolver.resolve("demo").value) == 1280


@pytest.mark.parametrize("target,overrides", [
    ("root", {"st_mode": stat.S_IFDIR | 0o750}),
    ("root", {"st_uid": 9999}),
    ("file", {"st_mode": stat.S_IFREG | 0o640}),
    ("file", {"st_mode": stat.S_IFREG | 0o400}),
    ("file", {"st_mode": stat.S_IFREG | 0o4600}),
    ("file", {"st_uid": 9999}),
    ("file", {"st_nlink": 2}),
    ("file", {"st_mode": stat.S_IFIFO | 0o600}),
    ("file", {"st_mode": stat.S_IFLNK | 0o600}),
    ("file", {"st_file_attributes": 0x400}),
    ("root", {"st_file_attributes": 0x400}),
    ("ancestor", {"st_mode": stat.S_IFLNK | 0o700}),
])
@pytest.mark.parametrize("operation", ["version", "resolve"])
def test_unsafe_metadata_is_rejected_before_read(store, target, overrides, operation):
    root, fake, resolver = store
    path = {"root": root, "file": root / "demo.secret", "ancestor": root.parent}[target]
    fake.overrides[path] = overrides
    assert_static(lambda: getattr(resolver, operation)("demo"))
    assert fake.reads == []


@pytest.mark.skipif(not hasattr(os, "link"), reason="platform has no hardlink API")
def test_actual_hardlink_is_rejected(store):
    root, _, resolver = store
    os.link(root / "demo.secret", root / "other.secret")
    assert_static(lambda: resolver.resolve("demo"))


@pytest.mark.parametrize("change", ["replacement", "in_place"])
def test_change_during_read_is_rejected(store, monkeypatch, change):
    root, fake, resolver = store
    original_read = fake.read
    changed = False

    def read(fd, size):
        nonlocal changed
        data = original_read(fd, size)
        if not changed:
            changed = True
            if change == "replacement":
                new = root / "new"
                new.write_bytes(b"rotated-synthetic-value")
                new.replace(root / "demo.secret")
            else:
                (root / "demo.secret").write_bytes(b"rotated-longer-synthetic-value")
        return data

    monkeypatch.setattr(fake, "read", read)
    assert_static(lambda: resolver.resolve("demo"))


def test_read_errors_have_no_sensitive_exception_chain(store, monkeypatch):
    _, fake, resolver = store

    def fail(*args, **kwargs):
        raise OSError("invented-private-sentinel")

    monkeypatch.setattr(fake, "read", fail)
    assert_static(lambda: resolver.resolve("demo"))


def test_windows_is_unavailable_even_for_existing_synthetic_root(store, monkeypatch):
    _, fake, resolver = store
    monkeypatch.setattr(files, "_POSIX", False)
    monkeypatch.setattr(fake, "open", lambda *a, **k: pytest.fail("Windows opened a file"))
    assert_static(lambda: resolver.version("demo"))
    assert_static(lambda: resolver.resolve("demo"))


def test_parent_escape_is_rejected(store):
    root, _, _ = store
    assert_static(lambda: files.FileCredentialResolver(root / ".." / root.name).resolve("demo"))


def test_root_replacement_during_read_is_rejected(store, monkeypatch):
    root, fake, resolver = store
    original_read = fake.read
    changed = False

    def read(fd, size):
        nonlocal changed
        data = original_read(fd, size)
        if not changed:
            changed = True
            root.rename(root.with_name("former-root"))
            root.mkdir()
            (root / "demo.secret").write_bytes(b"invented-private-sentinel")
        return data

    monkeypatch.setattr(fake, "read", read)
    assert_static(lambda: resolver.resolve("demo"))


def test_identity_change_between_stat_and_open_is_rejected(store, monkeypatch):
    _, fake, resolver = store
    original_fstat = fake.fstat

    def fstat(fd):
        info = original_fstat(fd)
        if fd not in fake.directories:
            info.st_ino += 1
        return info

    monkeypatch.setattr(fake, "fstat", fstat)
    assert_static(lambda: resolver.resolve("demo"))
    assert fake.reads == []
