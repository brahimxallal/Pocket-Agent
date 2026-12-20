"""Shared Pocket notes and workflow recall. No model, network or hardware I/O."""

import argparse
from itertools import zip_longest
import os
from pathlib import Path
import re
import stat
import sys
import uuid

from .retrieval import RetrievalService, _contained_file
from .script import ScriptError


MAX_MEMORY_CHARS = 1200
MAX_MEMORY_MATCHES = 3
MAX_DESCRIPTION_CHARS = 160
_NOTE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")


def _workflow_entry(match, budget):
    entry = {key: match[key] for key in ("name", "os")}
    remaining = budget - sum(map(len, entry.values()))
    if remaining < 0:
        return None, 0
    params_size = sum(map(len, match["params"]))
    if params_size <= min(MAX_DESCRIPTION_CHARS, remaining):
        entry["params"] = match["params"]
        remaining -= params_size
    else:
        entry["params_omitted"] = True
    entry["description"] = match["description"][:min(MAX_DESCRIPTION_CHARS, remaining)]
    if len(entry["description"]) < len(match["description"]):
        entry["description_truncated"] = True
    return entry, budget - remaining + len(entry["description"])


def recall(query, retrieval, *, library=None, target_os="unknown", limit=3, max_chars=1024):
    """Return bounded notes and runnable names from the configured local stores."""
    limit = min(limit, MAX_MEMORY_MATCHES)
    budget = min(max_chars, MAX_MEMORY_CHARS)
    result = {"ok": True, "backend": "memory", "trust": "untrusted_retrieved_content",
              "notes": [], "workflows": [], "blockers": []}

    matches = []
    if library is not None:
        try:
            matches = library.match(query, os=None if target_os == "unknown" else target_os)[:limit]
        except ScriptError as exc:
            result["blockers"].append({"source": "workflows", "code": exc.code})
    notes = retrieval.search(query, backend="local", limit=limit, max_chars=budget)
    result["blockers"].extend({"source": "notes", "code": item["code"]} for item in notes["blockers"])
    remaining, slots = budget, limit
    for match, evidence in zip_longest(matches, notes["evidence"]):
        if match:
            allowance = remaining // 2 if evidence and slots > 1 else remaining
            entry, size = _workflow_entry(match, allowance)
            if entry:
                result["workflows"].append(entry)
                remaining -= size
                slots -= 1
        if slots == 0:
            break
        if evidence and remaining > len(evidence["source"]):
            source = evidence["source"]
            text = evidence["text"][:remaining - len(source)]
            note = {"source": source, "text": text, "line_start": evidence["line_start"]}
            if evidence["truncated"] or len(text) < len(evidence["text"]):
                note["truncated"] = True
            result["notes"].append(note)
            remaining -= len(source) + len(text)
            slots -= 1
        if slots == 0 or remaining == 0:
            break
    result["returned_chars"] = budget - remaining
    return result


def _same_directory(root, identity):
    try:
        info = root.lstat()
    except OSError:
        return False
    return (stat.S_ISDIR(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & 0x400)
            and (info.st_dev, info.st_ino) == identity)


def _write_note(root, name, body, identity):
    """Publish atomically, using a directory handle where the OS supports it."""
    staging = ".memory-" + uuid.uuid4().hex
    directory_fd = None
    if os.rename in os.supports_dir_fd:
        directory_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    source, destination = (staging, name) if directory_fd is not None else (root / staging, root / name)
    owned = False
    try:
        if directory_fd is not None:
            opened = os.fstat(directory_fd)
            if (opened.st_dev, opened.st_ino) != identity:
                raise ValueError("The configured corpus directory changed.")
        if not _same_directory(root, identity):
            raise ValueError("The configured corpus directory changed.")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        descriptor = os.open(source, flags, 0o600, dir_fd=directory_fd)
        owned = True
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(body)
        if not _same_directory(root, identity):
            raise ValueError("The configured corpus directory changed.")
        os.replace(source, destination, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        owned = False
    finally:
        try:
            if owned and (directory_fd is not None or _same_directory(root, identity)):
                try:
                    os.unlink(source, dir_fd=directory_fd)
                except FileNotFoundError:
                    pass
        finally:
            if directory_fd is not None:
                os.close(directory_fd)


def remember(corpus_root, name, text):
    """Set one operator-authored note in an existing, dedicated corpus directory."""
    if not isinstance(name, str) or not _NOTE_NAME.fullmatch(name):
        raise ValueError("Use a note name of 1–48 lowercase letters, digits or hyphens, starting with a letter or digit.")
    cleaned = text.strip() if isinstance(text, str) else ""
    if (not isinstance(text, str) or not cleaned or len(cleaned) > MAX_MEMORY_CHARS
            or any(not char.isprintable() and char not in "\t\r\n" for char in text)):
        raise ValueError("Provide a nonempty note of at most 1200 characters without control characters.")
    configured = Path(corpus_root).absolute()
    info = configured.lstat()
    root = RetrievalService(configured).root
    destination = root / ("memory-" + name + ".md")
    if os.path.lexists(destination) and not _contained_file(destination, root):
        raise ValueError("The note path must refer to an ordinary file in the corpus.")
    _write_note(root, destination.name, (cleaned + "\n").encode("utf-8"), (info.st_dev, info.st_ino))
    return destination.name


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", required=True, type=Path,
                        help="Existing Pocket corpus directory shared by the chosen hosts.")
    commands = parser.add_subparsers(dest="command", required=True)
    note = commands.add_parser("remember", help="Set a reusable operator note from stdin.")
    note.add_argument("name")
    args = parser.parse_args(argv)
    try:
        raw = sys.stdin.read(MAX_MEMORY_CHARS + 64)
        if len(raw) >= MAX_MEMORY_CHARS + 64 and sys.stdin.read(1):
            raise ValueError("Provide a nonempty note of at most 1200 characters without control characters.")
        remember(args.corpus_root, args.name, raw)
    except (OSError, UnicodeError):
        print("Pocket memory could not write to the configured corpus.", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print("Pocket memory note saved.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
