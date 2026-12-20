"""Manage named passwords locally; only an explicit show operation outputs a value."""

from contextlib import contextmanager
import getpass
import os
from pathlib import Path
import re
import stat
import sys
import uuid
import warnings

try:
    import fcntl as _fcntl
except ImportError:
    _fcntl = None

from agent_kit import file_secrets as files
from agent_kit.typing_secrets import SecretError, validate_secret_names

_MAX_BACKUPS = 5


@contextmanager
def _dir_lock(fd):
    """Serialize concurrent enrollments on POSIX without calling flock on fake fds."""
    if _fcntl is None or files._os is not os:
        yield
        return
    _fcntl.flock(fd, _fcntl.LOCK_EX)
    try:
        yield
    finally:
        try:
            _fcntl.flock(fd, _fcntl.LOCK_UN)
        except OSError:
            pass


def _prune_backups(directory, keep=_MAX_BACKUPS):
    """Retain at most ``keep`` newest settings backups without touching other files."""
    backups = []
    for entry in files._os.listdir(directory):
        if not (entry.startswith(".env-before-typing-") and entry.endswith(".bak")):
            continue
        try:
            info = files._os.stat(entry, dir_fd=directory, follow_symlinks=False)
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode):
            backups.append((getattr(info, "st_mtime_ns", int(info.st_mtime * 1e9)), entry))
    backups.sort()
    stale = backups[:-keep] if keep > 0 else backups
    for _, name in stale:
        _remove(directory, name)


def _require_termux():
    prefix = os.environ.get("PREFIX", "")
    if (not files._POSIX or sys.platform not in {"linux", "android"}
            or not prefix.endswith("/com.termux/files/usr")
            or str(Path(sys.base_prefix)) != prefix
            or Path(sys.executable).parent != Path(prefix) / "bin"):
        raise SecretError()


def _require_interactive():
    for stream in (sys.stdin, sys.stderr):
        if not stream.isatty() or not os.isatty(stream.fileno()):
            raise SecretError()
    fd = os.open("/dev/tty", os.O_RDWR | getattr(os, "O_NOCTTY", 0))
    try:
        if not os.isatty(fd):
            raise SecretError()
    finally:
        os.close(fd)


def _settings(data, name, root):
    text = data.decode("utf-8", errors="strict")
    if any(char in text for char in ("\0", "\ufeff", "\ufffe")):
        raise SecretError()
    lines = text.splitlines(keepends=True)
    values = {}
    for line in lines:
        content = line.removesuffix("\n").removesuffix("\r")
        if not content or content.startswith("#"):
            continue
        key, separator, value = content.partition("=")
        if not separator or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or key in values:
            raise SecretError()
        values[key] = value
    aliases = values.get("TYPING_SECRETS", "").split(",") if values.get("TYPING_SECRETS") else []
    validate_secret_names(aliases)
    if name not in aliases:
        aliases.append(name)
    replacements = {"TYPING_SECRETS": ",".join(aliases), "TYPING_SECRET_DIR": str(root)}
    result = []
    for line in lines:
        key = line.partition("=")[0]
        if key in replacements:
            ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
            line = key + "=" + replacements[key] + ending
        result.append(line)
    for key, value in replacements.items():
        if key not in values:
            if result and not result[-1].endswith("\n"):
                result[-1] += "\n"
            result.append(key + "=" + value + "\n")
    return "".join(result).encode("utf-8")


def _stage(directory, data, *, backup=False):
    name = ((".env-before-typing-" if backup else ".typing-") + uuid.uuid4().hex
            + (".bak" if backup else ".tmp"))
    flags = (files._os.O_WRONLY | files._os.O_CREAT | files._os.O_EXCL
             | files._os.O_NOFOLLOW | getattr(files._os, "O_CLOEXEC", 0))
    fd = files._os.open(name, flags, 0o600, dir_fd=directory)
    complete = False
    try:
        files._os.fchmod(fd, 0o600)
        files._check(files._os.fstat(fd))
        remaining = memoryview(data)
        while remaining:
            written = files._os.write(fd, remaining)
            if written <= 0:
                raise SecretError()
            remaining = remaining[written:]
        files._os.fsync(fd)
        complete = True
        return name
    finally:
        files._os.close(fd)
        if not complete:
            files._os.unlink(name, dir_fd=directory)


def _remove(directory, name):
    if name is not None:
        try:
            files._os.unlink(name, dir_fd=directory)
        except FileNotFoundError:
            pass


def _enroll(home, name, value):
    root = home / ".local/share/pocket-agent/typing.private"
    if any(char in str(root) for char in ("\0", "\r", "\n")):
        raise SecretError()
    settings_dir = home / ".config/pocket-agent"
    with files._directory(settings_dir) as settings_fd, _dir_lock(settings_fd):
        original_settings, settings_info = files._read(settings_fd, "env", 262144)
        updated_settings = _settings(original_settings, name, root)
        with files._directory(root, create=True) as root_fd:
            target = name + ".secret"
            try:
                old_value, old_info = files._read(root_fd, target, files._MAX_BYTES)
            except FileNotFoundError:
                old_value, old_info = None, None
            staged_value = staged_settings = rollback = None
            committed = False
            try:
                staged_value = _stage(root_fd, value.encode("utf-8"))
                if old_value is not None:
                    rollback = _stage(root_fd, old_value)
                if updated_settings != original_settings:
                    staged_settings = _stage(settings_fd, updated_settings)
                    _stage(settings_fd, original_settings, backup=True)
                files._unchanged(settings_fd, "env", settings_info)
                if old_info is not None:
                    files._unchanged(root_fd, target, old_info)
                else:
                    try:
                        files._os.stat(target, dir_fd=root_fd, follow_symlinks=False)
                    except FileNotFoundError:
                        pass
                    else:
                        raise SecretError()
                files._os.replace(staged_value, target, src_dir_fd=root_fd, dst_dir_fd=root_fd)
                staged_value = None
                committed = True
                if staged_settings is not None:
                    files._os.replace(staged_settings, "env", src_dir_fd=settings_fd,
                                      dst_dir_fd=settings_fd)
                    staged_settings = None
                    _prune_backups(settings_fd)
            except BaseException:
                if committed:
                    if rollback is None:
                        files._os.unlink(target, dir_fd=root_fd)
                    else:
                        restore, rollback = rollback, None
                        # Keep the private recovery file if replacement itself fails.
                        files._os.replace(restore, target, src_dir_fd=root_fd, dst_dir_fd=root_fd)
                raise
            finally:
                _remove(root_fd, staged_value)
                _remove(root_fd, rollback)
                _remove(settings_fd, staged_settings)


def _aliases(home):
    root = home / ".local/share/pocket-agent/typing.private"
    try:
        root.lstat()
    except FileNotFoundError:
        return []
    aliases = []
    with files._directory(root) as directory:
        for entry in files._os.listdir(directory):
            if entry.endswith(".secret"):
                name = entry[:-7]
                validate_secret_names([name])
                with files._file(directory, entry, files._MAX_BYTES):
                    pass
                aliases.append(name)
    return sorted(aliases)


def main(argv=None):
    try:
        args = list(sys.argv[1:] if argv is None else argv)
        _require_termux()
        if args == ["list"]:
            aliases = _aliases(Path.home())
            for name in aliases:
                print(name)
            return 0
        if len(args) == 2 and args[0] == "show":
            # Per operator clarification (2026-11-14), `show` is intentionally
            # non-interactive so an explicit operator password request can run
            # through the agent shell without touching env or unrelated aliases.
            validate_secret_names([args[1]])
            root = Path.home() / ".local/share/pocket-agent/typing.private"
            print(files.FileCredentialResolver(root).resolve(args[1]).value)
            return 0
        if len(args) != 2 or args[0] != "set":
            raise SecretError()
        name = args[1]
        validate_secret_names([name])
        _require_interactive()
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            value = files._validate_value(getpass.getpass("Password: "))
            confirmation = getpass.getpass("Confirm password: ")
        if value != confirmation:
            raise SecretError()
        _enroll(Path.home(), name, value)
        print("Password saved. Reopen pocket-codex to use it.")
        return 0
    except (Exception, KeyboardInterrupt):
        pass
    print("Password operation refused.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
