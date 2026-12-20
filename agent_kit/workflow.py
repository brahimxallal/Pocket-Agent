"""Local workflow library and deterministic discovery (execution lives elsewhere).

Only immediate .pks files in configured OS directories and user.*.pks in the
separate save directory are read. Names are identifiers, never paths. Symlinks,
Windows reparse points, hardlinks and files larger than 64 KiB are refused.
The caller may save only after a fully successful run, with successful=True.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat

from .script import IDENTIFIER, TARGET_OSES, Program, ScriptError, expand, parse, valid_workflow_name

MAX_FILE_BYTES = 64 * 1024
_HEADER_FIELDS = {"name", "os", "description", "params", "verified"}
_UNVERIFIED_RUN = "run completed; application effect unverified"
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_SHIPPED_PARAM_PATTERNS = {
    "windows.settings": {"uri": re.compile(r"ms-settings:[A-Za-z0-9_.-]{0,64}\Z")},
    "windows.dns-test": {"host": re.compile(r"[A-Za-z0-9.:_-]{1,253}\Z")},
    "gnome.settings": {"panel": re.compile(r"[a-z0-9_-]{1,64}\Z")},
}


def _linked(info: os.stat_result, *, file: bool = False) -> bool:
    return (stat.S_ISLNK(info.st_mode)
            or bool(getattr(info, "st_file_attributes", 0) & _REPARSE_POINT)
            or (file and info.st_nlink != 1))


def _directory(path: Path, *, missing: bool = False) -> None:
    # Inspect components before resolving anything; resolve() would hide a link.
    for component in (*reversed(path.parents), path):
        try:
            info = component.lstat()
        except FileNotFoundError:
            if missing:
                return
            raise ScriptError("workflow_directory", 0) from None
        if _linked(info):
            raise ScriptError("workflow_link", 0)
        if not stat.S_ISDIR(info.st_mode):
            raise ScriptError("workflow_directory", 0)


def _name(name: str) -> None:
    if not valid_workflow_name(name):
        raise ScriptError("invalid_workflow_name", 0)


def _os(name: str) -> None:
    if name not in TARGET_OSES:
        raise ScriptError("invalid_target_os", 0)


def _read(path: Path) -> str:
    _directory(path.parent)
    try:
        before = path.lstat()
        if _linked(before, file=True):
            raise ScriptError("workflow_link", 0)
        if not stat.S_ISREG(before.st_mode):
            raise ScriptError("invalid_workflow", 0)
        if before.st_size > MAX_FILE_BYTES:
            raise ScriptError("workflow_too_large", 0)
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as handle:
            opened = os.fstat(handle.fileno())
            # Check the opened object BEFORE reading in case the path was replaced.
            if (_linked(opened, file=True) or not stat.S_ISREG(opened.st_mode)
                    or (before.st_dev, before.st_ino) != (opened.st_dev, opened.st_ino)):
                raise ScriptError("workflow_link", 0)
            content = handle.read(MAX_FILE_BYTES + 1)
    except OSError:
        raise ScriptError("workflow_io", 0) from None
    if len(content) > MAX_FILE_BYTES:
        raise ScriptError("workflow_too_large", 0)
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        raise ScriptError("invalid_encoding", 0) from None


@dataclass(frozen=True)
class _Workflow:
    name: str
    os: str
    description: str
    params: tuple[str, ...]
    verified: str
    script: str

    def summary(self) -> dict:
        return {"name": self.name, "os": self.os, "description": self.description,
                "params": list(self.params), "verified": self.verified}


def _metadata(path: Path, expected_os: str | None) -> _Workflow:
    script = _read(path)
    fields = {}
    for line in script.splitlines():
        if not line.startswith("#"):
            break
        key, separator, value = line[1:].partition(":")
        key = key.strip().lower()
        if not separator or key not in _HEADER_FIELDS:
            continue
        if key in fields:
            raise ScriptError("invalid_header", 0)
        fields[key] = value.strip()
    if set(fields) != _HEADER_FIELDS:
        raise ScriptError("invalid_header", 0)
    name = fields["name"]
    if (not valid_workflow_name(name) or name != path.stem
            or fields["os"] not in TARGET_OSES
            or (expected_os is not None and fields["os"] != expected_os)
            or not fields["description"] or not fields["verified"]):
        raise ScriptError("invalid_header", 0)
    params = tuple(part.strip() for part in fields["params"].split(",")) if fields["params"] else ()
    if any(not IDENTIFIER.fullmatch(p) for p in params) or len(params) != len(set(params)):
        raise ScriptError("invalid_header", 0)
    if name.startswith("user.") and fields["verified"] in ("effect checkpoints passed", "successful run reported by engine"):
        # Older writers stamped these headers without observing a final screen receipt.
        fields["verified"] = _UNVERIFIED_RUN
    return _Workflow(name, fields["os"], fields["description"], params, fields["verified"], script)


class WorkflowLibrary:
    def __init__(self, directory: str | Path | None = None, *, save_dir: str | Path | None = None):
        default = Path(__file__).absolute().parents[1] / "workflows"
        self.directory = Path(os.path.abspath(directory if directory is not None else default))
        self.save_dir = Path(os.path.abspath(save_dir)) if save_dir is not None else None
        _directory(self.directory)
        if self.save_dir is not None:
            _directory(self.save_dir, missing=True)
            if (self.save_dir.is_relative_to(self.directory)
                    or self.directory.is_relative_to(self.save_dir)):
                raise ScriptError("workflow_directory_overlap", 0)

    @staticmethod
    def _files(directory: Path, *, saved: bool = False) -> list[Path]:
        _directory(directory)
        try:
            paths = sorted(directory.iterdir())
        except OSError:
            raise ScriptError("workflow_io", 0) from None
        return [p for p in paths if p.suffix == ".pks" and (not saved or p.stem.startswith("user."))]

    def _entries(self) -> list[_Workflow]:
        _directory(self.directory)
        entries = []
        for target_os in TARGET_OSES:
            folder = self.directory / target_os
            # lexists includes broken links, so these cannot silently disappear.
            if not os.path.lexists(folder):
                continue
            for path in self._files(folder):
                _name(path.stem)
                entries.append(_metadata(path, target_os))
        if self.save_dir is not None and os.path.lexists(self.save_dir):
            for path in self._files(self.save_dir, saved=True):
                _name(path.stem)
                entries.append(_metadata(path, None))
        names = [entry.name for entry in entries]
        if len(names) != len(set(names)):
            raise ScriptError("ambiguous_workflow", 0)
        return sorted(entries, key=lambda entry: entry.name)

    def list(self, os: str | None = None) -> list[dict]:
        """Metadata only, optionally filtered by the target OS."""
        if os is not None:
            _os(os)
        return [entry.summary() for entry in self._entries() if os is None or entry.os == os]

    def _find(self, name: str) -> _Workflow:
        _name(name)
        for entry in self._entries():
            if entry.name == name:
                return entry
        raise ScriptError("unknown_workflow", 0)

    def describe(self, name: str) -> dict:
        entry = self._find(name)
        return {**entry.summary(), "script": entry.script}

    def load(self, name: str) -> Program:
        """The name-only callable accepted by script.expand; no file path API."""
        return parse(self._find(name).script)

    @staticmethod
    def validate_call(name: str, params: dict | None, line: int = 0) -> None:
        rules = _SHIPPED_PARAM_PATTERNS.get(name)
        if not rules or not params:
            return
        for key, pattern in rules.items():
            if key in params:
                value = params[key]
                if not isinstance(value, str) or pattern.fullmatch(value) is None:
                    raise ScriptError("invalid_parameter", line)

    def prepare(self, *, script=None, workflow=None, params=None) -> tuple[str, Program]:
        """Resolve an invocation with one fresh catalogue scan, only when needed."""
        if (script is None) == (workflow is None):
            raise ScriptError("invalid_workflow_selector", 0)
        entries = None

        def source(name):
            nonlocal entries
            _name(name)
            if entries is None:
                entries = {entry.name: entry.script for entry in self._entries()}
            if name not in entries:
                raise ScriptError("unknown_workflow", 0)
            return entries[name]

        if workflow is not None:
            self.validate_call(workflow, params, 0)
        raw = source(workflow) if script is None else script
        return raw, expand(parse(raw), lambda name: parse(source(name)), params,
                           _on_call=self.validate_call)

    def match(self, text: str, *, os: str | None = None) -> list[dict]:
        """Top three lexical matches, name-token weight 3, description weight 1.

        Scores are query-token coverage with the above weights. No model,
        network, synonyms or screen text are involved; ties sort by name.
        """
        if not isinstance(text, str):
            raise ScriptError("invalid_query", 0)

        def tokens(value: str) -> set[str]:
            return set(re.findall(r"[^\W_]+", value.casefold()))

        query = tokens(text)
        matches = []
        for entry in self.list(os=os):
            name_tokens = tokens(entry["name"])
            description_tokens = tokens(entry["description"])
            score = sum(3 if token in name_tokens else 1 if token in description_tokens else 0
                        for token in query)
            if score:
                matches.append({**entry, "score": score / len(query)})
        return sorted(matches, key=lambda entry: (-entry["score"], entry["name"]))[:3]

    def save_as(self, name: str, script: str, *, target_os: str, successful: bool = False,
                description: str = "User saved workflow", params: tuple[str, ...] = (),
                effect_verified: bool = False) -> dict:
        """Create user.<name>.pks exclusively, after the engine reports success.

        The generated header is prepended to the exact UTF-8 script bytes;
        existing text, whitespace and line endings are not rewritten.
        """
        _name(name)
        full_name = "user." + name
        _name(full_name)
        if successful is not True:
            raise ScriptError("run_not_successful", 0)
        if self.save_dir is None:
            raise ScriptError("save_disabled", 0)
        _os(target_os)
        if (not isinstance(description, str) or not description.strip()
                or re.search(r"[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]", description)
                or any(not isinstance(p, str) or not IDENTIFIER.fullmatch(p) for p in params)
                or len(params) != len(set(params))):
            raise ScriptError("invalid_header", 0)
        if not isinstance(script, str):
            raise ScriptError("syntax", 0)
        verification = "screen receipt observed on saved run" if effect_verified else _UNVERIFIED_RUN
        header = (f"# name: {full_name}\n# os: {target_os}\n# description: {description}\n"
                  f"# params: {','.join(params)}\n"
                  f"# verified: {verification}\n\n")
        content = (header + script).encode("utf-8")
        if len(content) > MAX_FILE_BYTES:
            raise ScriptError("workflow_too_large", 0)
        # Syntax validation is pure and occurs before creating any file.
        parse(header + script)
        _directory(self.directory)
        for os_name in TARGET_OSES:
            folder = self.directory / os_name
            if not os.path.lexists(folder):
                continue
            _directory(folder)
            if os.path.lexists(folder / f"{full_name}.pks"):
                raise ScriptError("workflow_exists", 0)
        _directory(self.save_dir, missing=True)
        try:
            self.save_dir.mkdir(parents=True, exist_ok=True)
            _directory(self.save_dir)
            path = self.save_dir / f"{full_name}.pks"
            with path.open("xb") as handle:
                handle.write(content)
        except FileExistsError:
            raise ScriptError("workflow_exists", 0) from None
        except OSError:
            raise ScriptError("workflow_io", 0) from None
        return _metadata(path, target_os).summary()
