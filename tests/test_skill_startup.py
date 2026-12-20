"""Startup guidance only: never reads private skills or touches the target/service."""
import json
from pathlib import Path
from unittest.mock import Mock

from agent_kit.browser_use_tools import SYSTEM_HINT
from agent_kit.mcp_server import McpServer


def test_mcp_startup_points_to_local_skills_without_exporting_them(tmp_path, monkeypatch):
    skill = tmp_path / "skills/localkvm-controls/SKILL.md"
    skill.parent.mkdir(parents=True)
    marker = "SYNTHETIC_PRIVATE_POLICY_NOT_FOR_AUTOMATIC_EXPORT"
    skill.write_text(marker, encoding="utf-8")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path))
    backend = Mock()
    server = McpServer(backend)
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "server/discover",
                           "params": {"_meta": {
                               "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                               "io.modelcontextprotocol/clientCapabilities": {},
                               "io.modelcontextprotocol/clientInfo": {"name": "synthetic-test", "version": "1"}}}})
    instructions = reply["result"]["instructions"]
    assert "localkvm-controls/SKILL.md" in instructions
    assert "host" in instructions
    assert marker not in json.dumps(reply)
    assert not backend.mock_calls


def test_browser_agent_receives_local_skill_startup_pointer():
    assert "localkvm-controls/SKILL.md" in SYSTEM_HINT


def test_console_agent_guide_receives_same_startup_pointer():
    guide = Path(__file__).resolve().parent.parent / "ui/llms.txt"
    assert "localkvm-controls/SKILL.md" in guide.read_text(encoding="utf-8")
