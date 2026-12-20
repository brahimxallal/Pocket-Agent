"""Install the operator-selected direct Codex profile without starting hardware."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import uuid

from wireless_kvm.phone_guides import GUIDES, ROOT, read_source
from agent_kit.mcp_server import ToolError


# Pinned, reviewed public skill. Keep this explicit: never copy arbitrary runtime files.
ANDROID_SKILL_FILES = (
    "SKILL.md", "LICENSE", "PROVENANCE.md", "README.zh-CN.md", "agents/openai.yaml",
    "references/api.md", "references/api.zh-CN.md",
    "references/transport-security.md", "references/transport-security.zh-CN.md",
    "scripts/phoneuse_client.py", "scripts/phoneuse_adb.py", "scripts/phoneuse_catalog.json",
)

def _check_path(path):
    for part in (*reversed(path.parents), path):
        if not os.path.lexists(part):
            continue
        info = part.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("profile installation refuses links and reparse points")
    if path.exists():
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 262144:
            raise ValueError("profile target must be a bounded regular file")


def _settings(data, home):
    lines = data.decode("utf-8").splitlines()
    values = {}
    for line in lines:
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or not re.fullmatch(r"[A-Z][A-Z0-9_]*", key) or key in values:
            raise ValueError("invalid or duplicate operator setting")
        values[key] = value
    if any(not values.get(key) for key in ("URL", "BIND_ROUTE", "LAYOUT")):
        raise ValueError("provision the controller before installing its Codex profile")
    if values.get("TRANSPORT") != "stdio":
        raise ValueError("stop the HTTP controller and select TRANSPORT=stdio first")
    replacements = {"AUTONOMY": "full", "ENGINE": "1", "PROTOCOL_COMPATIBILITY": "1"}
    defaults = {"WORKFLOW_SAVE_DIR": (home / ".local/share/pocket-agent/workflows").as_posix(),
                "CORPUS_ROOT": (home / ".local/share/pocket-agent/knowledge").as_posix()}
    replacements.update({key: value for key, value in defaults.items() if key not in values})
    result = [line.split("=", 1)[0] + "=" + replacements[line.split("=", 1)[0]]
              if line.split("=", 1)[0] in replacements else line for line in lines]
    result.extend(key + "=" + value for key, value in replacements.items() if key not in values)
    return ("\n".join(result) + "\n").encode()


def profile(root, prefix):
    def quote(value):
        return json.dumps(str(value), ensure_ascii=False)
    tools = ["observe", "act", "retrieve", "status", "control", "run"]
    text = '''# Managed Pocket Agent profile. Global config and authentication stay untouched.
model = "gpt-6.1-terra"
model_reasoning_effort = "medium"
approval_policy = "never"
sandbox_mode = "danger-full-access"
web_search = "live"

[analytics]
enabled = false
[feedback]
enabled = false
[history]
persistence = "none"
[otel]
exporter = "none"
metrics_exporter = "none"
log_user_prompt = false
[agents]
enabled = true
max_concurrent_threads_per_session = 1
default_subagent_model = "gpt-6.1-sol"
default_subagent_reasoning_effort = "xhigh"
[features]
shell_tool = true
shell_snapshot = false
view_image = true
apps = false
remote_plugin = false
multi_agent_v2 = true
code_mode_host = true
hooks = false
memories = false

[mcp_servers.pocket]
enabled = true
required = true
default_tools_approval_mode = "approve"
startup_timeout_sec = 45
tool_timeout_sec = 180
disabled_tools = []
'''
    text += "command = " + quote(prefix / "bin/sh") + "\n"
    text += "args = [" + quote(root / "wireless_kvm/termux/pocket-agent.sh") + "]\n"
    text += "enabled_tools = " + json.dumps(tools) + "\n"
    for tool in tools:
        text += '\n[mcp_servers.pocket.tools.' + tool + ']\napproval_mode = "approve"\n'
    text += '''
[mcp_servers.pocket_guides]
enabled = true
required = true
default_tools_approval_mode = "approve"
enabled_tools = ["read_guide"]
disabled_tools = []
startup_timeout_sec = 15
tool_timeout_sec = 15
'''
    text += "command = " + quote(prefix / "bin/python") + "\n"
    text += "args = [\"-B\", " + quote(root / "wireless_kvm/phone_guides.py") + "]\n"
    text += '\n[mcp_servers.pocket_guides.tools.read_guide]\napproval_mode = "approve"\n'
    return text.encode()


def _replace(path, data, mode):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = path.with_name(".pocket-profile-" + uuid.uuid4().hex + ".tmp")
    flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
             | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
    fd = os.open(temporary, flags, 0o600)
    try:
        try:
            handle = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            fd = None
            raise
        fd = None
        with handle:
            if hasattr(os, "fchmod"):
                os.fchmod(handle.fileno(), 0o600)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            if hasattr(os, "fchmod") and mode != 0o600:
                os.fchmod(handle.fileno(), mode)
        os.replace(temporary, path)
        if not hasattr(os, "fchmod"):
            path.chmod(mode)
    finally:
        if fd is not None:
            os.close(fd)
        temporary.unlink(missing_ok=True)


def install(home, prefix, root=ROOT, *, apply=True):
    home, prefix, root = (Path(value).absolute() for value in (home, prefix, root))
    # Verify the complete source pack before touching any operator configuration.
    try:
        guidance = {key: read_source(root, path).replace("\r\n", "\n").encode()
                    for key, path in GUIDES.items()}
        instructions = read_source(root, "wireless_kvm/termux/codex/AGENTS.md").encode()
        launcher = read_source(root, "wireless_kvm/termux/codex/pocket-codex.sh").encode()
        secret_launcher = read_source(root, "wireless_kvm/termux/codex/pocket-secret.sh").encode()
        offline_launcher = read_source(root, "wireless_kvm/termux/codex/pocket-offline.sh").encode()
        model_launcher = read_source(root, "wireless_kvm/termux/codex/pocket-local-model.sh").encode()
        android_skill = {name: read_source(root, "wireless_kvm/termux/codex/skills/phone-use/" + name)
                         .replace("\r\n", "\n").encode() for name in ANDROID_SKILL_FILES}
    except ToolError:
        raise ValueError("incomplete or unsafe phone guidance bundle") from None
    settings = home / ".config/pocket-agent/env"
    _check_path(settings)
    operator_data = _settings(settings.read_bytes(), home)
    targets = {
        "settings": (settings, operator_data, 0o600),
        "profile": (home / ".codex/pocket.config.toml", profile(root, prefix), 0o600),
        "launcher": (prefix / "bin/pocket-codex", launcher, 0o700),
        "secret-launcher": (prefix / "bin/pocket-secret", secret_launcher, 0o700),
        "offline-launcher": (prefix / "bin/pocket-offline", offline_launcher, 0o700),
        "local-model-launcher": (prefix / "bin/pocket-local-model", model_launcher, 0o700),
        "instructions": (home / "pocket-codex/AGENTS.md", instructions, 0o600),
        "controls": (home / ".codex/skills/localkvm-controls/SKILL.md", guidance["controls"], 0o600),
        "engineering": (home / ".codex/skills/karpathy-guidelines/SKILL.md", guidance["engineering"], 0o600),
    }
    # Existing phones may have operator-authored measurements and procedures here.
    performance = home / ".codex/skills/pocket-agent-performance/SKILL.md"
    _check_path(performance)
    if not performance.exists():
        targets["performance"] = (performance, guidance["performance"], 0o600)
    for name, data in android_skill.items():
        targets["android-" + name.replace("/", "__")] = (
            home / ".codex/skills/phone-use" / name, data, 0o600)
    for label, directory, text in (
        ("knowledge", "knowledge", "# Pocket Agent notes\n\nSave concise task preferences and verified findings here.\nNever save passwords, raw screens or private records.\n"),
        ("workflows", "workflows", "# Saved Pocket Agent workflows\n\nThe engine saves reusable procedures here with run.save_as.\nUse named secret references, never literal credentials.\n"),
    ):
        path = home / ".local/share/pocket-agent" / directory / "README.md"
        _check_path(path)
        if not path.exists():
            targets[label] = (path, text.encode(), 0o600)
    changes = {}
    for label, (path, data, mode) in targets.items():
        _check_path(path)
        original = path.read_bytes() if path.exists() else None
        old_mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else None
        if original != data or (os.name != "nt" and old_mode != mode):
            changes[label] = (path, data, mode, original, old_mode)
    report = {"changed": len(changes), "backup": None, "applied": apply,
              "restart_required": bool(changes), "model": "gpt-6.1-terra", "reasoning": "medium",
              "autonomy": "full", "guides": len(GUIDES), "hardware_started": False}
    if not changes or not apply:
        return report
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8]
    backup = home / ".local/state/pocket-agent" / ("backup-before-direct-profile-" + stamp)
    _check_path(backup / "manifest.json")
    backup.mkdir(mode=0o700, parents=True)
    manifest = []
    for label, (path, _, _, original, old_mode) in changes.items():
        if original is not None:
            _replace(backup / label, original, 0o600)
        manifest.append({"label": label, "path": str(path), "existed": original is not None, "mode": old_mode})
    _replace(backup / "manifest.json", (json.dumps(manifest, indent=2) + "\n").encode(), 0o600)
    written = []
    try:
        for path, data, mode, original, old_mode in changes.values():
            written.append((path, original, old_mode))
            _replace(path, data, mode)
    except OSError:
        for path, original, old_mode in reversed(written):
            if original is None:
                path.unlink(missing_ok=True)
            else:
                _replace(path, original, old_mode)
        raise
    report["backup"] = str(backup)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="install the authorized direct-control profile")
    args = parser.parse_args(argv)
    prefix = os.environ.get("PREFIX", "")
    if not prefix.endswith("/com.termux/files/usr"):
        parser.exit(1, "run this installer in Termux\n")
    try:
        result = install(Path.home(), prefix, apply=args.apply)
    except (OSError, ValueError, UnicodeError):
        parser.exit(1, "profile installation refused: check bundle, provisioned stdio settings and file access\n")
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
