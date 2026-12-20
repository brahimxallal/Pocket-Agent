"""Build a source-only, deterministic phone archive without runtime data."""

import argparse
import fnmatch
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import tarfile
import uuid

ROOT = Path(__file__).absolute().parents[1]
_DENIED_PARTS = frozenset({
    "wireless.private", "logs", "runs", "backups", ".tools", ".tmp", ".git",
    ".venv-agentic", "__pycache__", "workstation-upgrade", "managed_components", ".pio",
})
_DENIED_NAMES = frozenset({"agent-token", "config.json", "state.json", "mcp-client.json"})
_DENIED_PATTERNS = (
    "*.private", "*.pem", "*.key", ".env*", "*.env", "*.secret", "*.bak",
    "*.crt", "*.p12", ".phoneuse.json*", "*.local.h", "*.sqlite3", "*.db",
)
_TEXT_EXTENSIONS = frozenset({
    ".sh", ".py", ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".example", ".pks",
})
_TEXT_NAMES = frozenset({"run", "down", "LICENSE", "00-pocket-agent"})
_EXECUTABLE_PATHS = frozenset({
    "wireless_kvm/termux/service/run",
    "wireless_kvm/termux/service/log/run",
    "wireless_kvm/termux/boot/00-pocket-agent",
})
_TESTS = frozenset({
    "wireless_fake_v3.py", "wireless_fake_legacy.py", "test_timeline.py", "test_sequence_wire.py",
    "test_wireless_sequence.py", "benchmark_wireless_sequence.py", "test_script.py", "test_workflow.py", "test_engine.py",
    "test_agentic_engine.py", "test_http_transport.py", "test_textreader.py", "benchmark_textreader.py", "conftest.py",
    "test_autopilot.py", "test_vision.py", "test_jev.py", "fake_typesafe.py",
    "test_phone_guides.py", "test_phone_codex.py", "test_phone_bundle.py", "test_remote_launcher.py",
    "test_file_secrets.py", "test_phone_secrets.py", "test_typing_secrets.py",
    "test_wireless_agent.py", "test_wireless_idle.py", "test_wireless.py", "wireless_fixture.py", "wireless_uart.cpp",
    "test_wireless_tailnet_proxy.py", "test_tailnet_capture_phase.py",
    "test_observe_image_only.py", "test_drawing_batches.py", "test_capture_fix.py",
    "test_ios_target.py", "test_offline.py", "test_offline_runtime.py",
    "test_jev_startup.py", "test_jev_eval.py",
})
_TEST_SUPPORT = frozenset({"firmware/wireless_common/wireless_wire.h"})
_EXACT = frozenset({"requirements-agentic.txt", "docs/phone-controller.md",
                    "docs/hardware-acceptance.md", "docs/codex-on-phone.md",
                    "docs/agentic-mcp.md", "docs/pocket-engine.md",
                    "docs/wireless-protocol-v3.md",
                    "docs/computer-use.md", "docs/iphone-target.md", "docs/pocket-offline.md",
                    "docs/pocket-tailnet.md", "docs/research/pocket-direct-internet-20261115.md"})


def _denied(path):
    parts = tuple(part.lower() for part in path.parts)
    name = parts[-1]
    return (bool(_DENIED_PARTS.intersection(parts)) or name in _DENIED_NAMES
            or any(fnmatch.fnmatchcase(name, pattern) for pattern in _DENIED_PATTERNS)
            or ("token" in name and not name.endswith(".py"))
            or name.endswith((".ps1", ".bat")) or name == "start_model.py"
            or (parts[0] == "wireless_kvm" and fnmatch.fnmatchcase(name, "d7_*.py")))


def _linked(info):
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & 0x400))


def _allowed(path, with_tests):
    parts = path.parts
    return (path.as_posix() in _EXACT
            or (with_tests and path.as_posix() in _TEST_SUPPORT)
            or (parts[0] in {"agent_kit", "wireless_kvm", "kvm"} and path.suffix == ".py")
            or (parts[:2] == ("wireless_kvm", "termux"))
            or (parts[0] == "workflows" and path.suffix == ".pks")
            or (with_tests and parts[0] == "tests"
                and ((len(parts) == 2 and parts[1] in _TESTS)
                     or parts[:2] == ("tests", "conformance"))))


def _files(root, with_tests):
    def walk(path):
        relative = path.relative_to(root)
        if _denied(relative):
            return
        info = path.lstat()
        if _linked(info):
            raise ValueError("bundle refuses links and reparse points")
        if stat.S_ISDIR(info.st_mode):
            # The token exception is for Python source files, never directories.
            if "token" in path.name.lower():
                return
            for child in sorted(path.iterdir()):
                yield from walk(child)
        elif _allowed(relative, with_tests):
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("bundle refuses links and non-regular files")
            yield relative, info

    # Do not resolve: that would hide a linked root or ancestor.
    for component in (*reversed(root.parents), root):
        if _linked(component.lstat()):
            raise ValueError("bundle refuses linked source directories")
    folders = ["agent_kit", "wireless_kvm", "kvm", "workflows"]
    if with_tests:
        folders.append("tests/conformance")
    candidates = [root / folder for folder in folders]
    candidates.extend(root / name for name in _EXACT)
    if with_tests:
        candidates.extend(root / "tests" / name for name in _TESTS)
        candidates.extend(root / name for name in _TEST_SUPPORT)
    for path in sorted(candidates):
        if os.path.lexists(path):
            # Check every intermediate component as well (docs, tests).
            for parent in path.parents:
                if parent == root:
                    break
                if _linked(parent.lstat()):
                    raise ValueError("bundle refuses linked source directories")
            yield from walk(path)


def build_bundle(output, *, root=None, with_tests=False):
    """Return only member count, uncompressed bytes and archive SHA-256."""
    root = Path(os.path.abspath(ROOT if root is None else root))
    content = {}
    for relative, before in _files(root, with_tests):
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(root / relative, flags), "rb") as handle:
            opened = os.fstat(handle.fileno())
            if (_linked(opened) or opened.st_nlink != 1 or not stat.S_ISREG(opened.st_mode)
                    or (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino)):
                raise ValueError("bundle refuses replaced files and links")
            data = handle.read()
            if (relative.parts[:2] == ("wireless_kvm", "termux")
                    and (relative.suffix.lower() in _TEXT_EXTENSIONS or relative.name in _TEXT_NAMES)):
                # Git's Windows checkout may use CRLF; Android shells require LF.
                data = data.replace(b"\r\n", b"\n")
            content[relative.as_posix()] = data
    manifest = {"files": [
        {"path": name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        for name, data in sorted(content.items())
    ]}
    content["MANIFEST.json"] = (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode()
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(".pocket-bundle-" + uuid.uuid4().hex + ".tmp")
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
             | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    fd = os.open(temporary, flags, 0o644)
    try:
        try:
            raw = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            fd = None
            raise
        fd = None
        with raw:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
                with tarfile.open(fileobj=compressed, mode="w", format=tarfile.USTAR_FORMAT) as archive:
                    for name, data in sorted(content.items()):
                        entry = tarfile.TarInfo("pocket-agent/" + name)
                        entry.size = len(data)
                        entry.mode = (0o755 if (name.endswith(".sh") or name in _EXECUTABLE_PATHS)
                                      else 0o644)
                        archive.addfile(entry, io.BytesIO(data))
            raw.flush()
            os.fsync(raw.fileno())
        os.replace(temporary, output)
    finally:
        if fd is not None:
            os.close(fd)
        temporary.unlink(missing_ok=True)
    return {"members": len(content), "total_bytes": sum(map(len, content.values())),
            "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--with-tests", action="store_true")
    args = parser.parse_args(argv)
    try:
        report = build_bundle(args.output, root=args.root, with_tests=args.with_tests)
    except (OSError, ValueError, tarfile.TarError):
        parser.exit(1, "bundle failed: source unavailable, unsafe link, or archive I/O error\n")
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
