"""Owner-only POSIX credentials, opened relative to verified directory handles."""

from contextlib import contextmanager
import hashlib
import os as _os
from pathlib import Path
import stat

from .typing_secrets import SecretError, SecretSnapshot, validate_secret_names


_POSIX = _os.name == "posix"
_MAX_BYTES = 5120


def _check(info, *, directory=False, private=True):
    mode = info.st_mode
    if stat.S_ISLNK(mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise SecretError()
    if directory:
        if not stat.S_ISDIR(mode):
            raise SecretError()
        if private and (info.st_uid != _os.geteuid() or stat.S_IMODE(mode) & 0o7077):
            raise SecretError()
    elif (not stat.S_ISREG(mode) or info.st_nlink != 1
          or info.st_uid != _os.geteuid() or stat.S_IMODE(mode) != 0o600):
        raise SecretError()


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _directory_identity(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid)


def _open_directory(path, *, create=False):
    if not _POSIX:
        raise SecretError()
    path = Path(path)
    if ".." in path.parts:
        raise SecretError()
    path = path.absolute()
    # Android grants traversal but not directory listing on / and /data.
    # O_PATH verifies those ancestors without requiring read permission.
    flags = (getattr(_os, "O_PATH", _os.O_RDONLY) | _os.O_DIRECTORY
             | _os.O_NOFOLLOW | getattr(_os, "O_CLOEXEC", 0))
    fd = _os.open(path.anchor, flags)
    try:
        _check(_os.fstat(fd), directory=True, private=False)
        for part in path.parts[1:]:
            if create:
                try:
                    _os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            before = _os.stat(part, dir_fd=fd, follow_symlinks=False)
            _check(before, directory=True, private=False)
            child = _os.open(part, flags, dir_fd=fd)
            try:
                if _directory_identity(before) != _directory_identity(_os.fstat(child)):
                    raise SecretError()
            except BaseException:
                _os.close(child)
                raise
            _os.close(fd)
            fd = child
        _check(_os.fstat(fd), directory=True)
        before = _os.fstat(fd)
        readable = _os.open(".", _os.O_RDONLY | _os.O_DIRECTORY | _os.O_NOFOLLOW
                            | getattr(_os, "O_CLOEXEC", 0), dir_fd=fd)
        try:
            if _directory_identity(before) != _directory_identity(_os.fstat(readable)):
                raise SecretError()
        except BaseException:
            _os.close(readable)
            raise
        _os.close(fd)
        fd = readable
        return fd
    except BaseException:
        _os.close(fd)
        raise


@contextmanager
def _directory(path, *, create=False):
    fd = _open_directory(path, create=create)
    try:
        identity = _os.fstat(fd)
        yield fd
        # Rewalk the original path: a renamed/replaced root invalidates the read.
        current = _open_directory(path)
        try:
            after = _os.fstat(current)
            if (identity.st_dev, identity.st_ino) != (after.st_dev, after.st_ino):
                raise SecretError()
        finally:
            _os.close(current)
    finally:
        _os.close(fd)


def _unchanged(directory, name, before, fd=None):
    after = _os.stat(name, dir_fd=directory, follow_symlinks=False)
    _check(after)
    if _stamp(after) != _stamp(before):
        raise SecretError()
    if fd is not None and _stamp(_os.fstat(fd)) != _stamp(before):
        raise SecretError()


@contextmanager
def _file(directory, name, limit):
    before = _os.stat(name, dir_fd=directory, follow_symlinks=False)
    _check(before)
    if not 1 <= before.st_size <= limit:
        raise SecretError()
    flags = (_os.O_RDONLY | _os.O_NOFOLLOW | getattr(_os, "O_CLOEXEC", 0)
             | getattr(_os, "O_NONBLOCK", 0))
    fd = _os.open(name, flags, dir_fd=directory)
    try:
        _check(_os.fstat(fd))
        _unchanged(directory, name, before, fd)
        yield fd, before
        _unchanged(directory, name, before, fd)
    finally:
        _os.close(fd)


def _read(directory, name, limit):
    with _file(directory, name, limit) as (fd, info):
        data = bytearray()
        while len(data) <= limit:
            chunk = _os.read(fd, limit + 1 - len(data))
            if not chunk:
                break
            data.extend(chunk)
        if len(data) != info.st_size or len(data) > limit:
            raise SecretError()
    return bytes(data), info


def _validate_value(value):
    if (not isinstance(value, str) or not 1 <= len(value) <= 1280
            or any(char in value for char in ("\0", "\r", "\n", "\ufeff", "\ufffe"))
            or len(value.encode("utf-8")) > _MAX_BYTES):
        raise SecretError()
    return value


def _version(info):
    # Hash metadata only; neither password bytes nor a password digest enter approval records.
    return hashlib.sha256(repr(_stamp(info)).encode("ascii")).hexdigest()[:16]


class FileCredentialResolver:
    """Read NAME.secret from a dedicated owner-only directory; unavailable on Windows."""

    def __init__(self, root):
        self._root = root

    def version(self, name):
        try:
            validate_secret_names([name])
            with _directory(self._root) as directory:
                with _file(directory, name + ".secret", _MAX_BYTES) as (_, info):
                    version = _version(info)
            return version
        except Exception:
            pass
        # Raising outside the handler discards decoder/OS errors and their context.
        raise SecretError()

    def resolve(self, name):
        try:
            validate_secret_names([name])
            with _directory(self._root) as directory:
                data, info = _read(directory, name + ".secret", _MAX_BYTES)
                value = _validate_value(data.decode("utf-8", errors="strict"))
            return SecretSnapshot(value, _version(info))
        except Exception:
            pass
        raise SecretError()
