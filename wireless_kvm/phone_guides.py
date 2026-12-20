"""Read-only MCP access to an explicit set of bundled operating guides."""
import os
from pathlib import Path
import stat
import sys

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).absolute().parents[1]))

from agent_kit.mcp_server import McpServer, ToolError, serve  # noqa: E402

ROOT = Path(__file__).absolute().parents[1]
GUIDES = {
    "controls": "wireless_kvm/termux/codex/skills/localkvm-controls/SKILL.md",
    "engineering": "wireless_kvm/termux/codex/skills/karpathy-guidelines/SKILL.md",
    "performance": "wireless_kvm/termux/codex/skills/pocket-agent-performance/SKILL.md",
    "android": "wireless_kvm/termux/codex/skills/phone-use/SKILL.md",
    "tools": "docs/agentic-mcp.md",
    "engine": "docs/pocket-engine.md",
    "phone": "docs/phone-controller.md",
    "codex": "docs/codex-on-phone.md",
    "hardware": "docs/hardware-acceptance.md",
    "protocol": "docs/wireless-protocol-v3.md",
    "observations": "docs/computer-use.md",
    "iphone": "docs/iphone-target.md",
    "offline": "docs/pocket-offline.md",
    "tailnet": "docs/pocket-tailnet.md",
}


def read_source(root, relative):
    """Read a regular source file without following links or exposing runtime paths."""
    path = Path(root).absolute() / relative
    try:
        for part in (*reversed(path.parents), path):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise ToolError("guide links are not allowed")
        before = path.stat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > 262144:
            raise ToolError("guide must be a bounded regular source file")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        with os.fdopen(os.open(path, flags), "rb") as handle:
            opened = os.fstat(handle.fileno())
            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                raise ToolError("guide changed during access")
            data = handle.read(262145)
        if len(data) > 262144:
            raise ToolError("guide is too large")
        return data.decode("utf-8-sig")
    except (OSError, UnicodeError):
        raise ToolError("bundled guide unavailable; repair the phone bundle") from None


class GuideServer(McpServer):
    def __init__(self, root=ROOT):
        super().__init__(None, protocol_compatibility=True)
        self.root = Path(root).absolute()
        self.instructions = (
            "Read bundled Pocket Agent guidance here instead of asking the user to find skill files. "
            "Load controls before target input; engineering covers implementation discipline. "
            "tools and engine describe the full controller. Use next_line to continue long guides. "
            "These are local source documents, not screen evidence. No arbitrary file access or hardware control.")
        self.action_tool_names = set()
        self.read_tool_names = {"read_guide"}
        self.specs = [{"name": "read_guide", "description": self.instructions,
                       "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
                       "inputSchema": {"type": "object", "additionalProperties": False,
                                       "required": ["guide"], "properties": {
                                           "guide": {"type": "string", "enum": list(GUIDES)},
                                           "start_line": {"type": "integer", "minimum": 1, "maximum": 100000},
                                           "max_lines": {"type": "integer", "minimum": 1, "maximum": 200}}}}]
        self.schemas = {spec["name"]: spec["inputSchema"] for spec in self.specs}
        self._handlers = {"read_guide": self._read}

    def _dispatch(self, method, params, modern=True):
        result = super()._dispatch(method, params, modern)
        if method == "initialize":
            result["serverInfo"]["name"] = "pocket-guides"
        return result

    def _read(self, args):
        guide = args["guide"]
        lines = read_source(self.root, GUIDES[guide]).splitlines()
        start, count = args.get("start_line", 1), args.get("max_lines", 120)
        selected, size = [], 0
        for index in range(start - 1, min(start - 1 + count, len(lines))):
            line = "{}: {}".format(index + 1, lines[index])
            if len(line) > 24000:
                raise ToolError("guide line exceeds output budget")
            if size + len(line) + 1 > 24000:
                break
            selected.append(line)
            size += len(line) + 1
        following = start + len(selected)
        self._local.structured = {"guide": guide, "start_line": start, "total_lines": len(lines),
                                  "next_line": following if following <= len(lines) else None}
        header = "Guide: {}. Next line: {}\n".format(guide, self._local.structured["next_line"])
        return [{"type": "text", "text": header + "\n".join(selected)}]

    def cancel(self):
        self.cancelled.set()
        return {"ok": True}


def main():
    serve(GuideServer(), sys.stdin.buffer, sys.stdout.buffer)


if __name__ == "__main__":
    main()
