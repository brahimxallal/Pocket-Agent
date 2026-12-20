import io
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest

from agent_kit.mcp_server import LATEST_PROTOCOL, META_PREFIX
from agent_kit.venice_reader import VeniceReader


@pytest.fixture
def inbox(tmp_path):
    root = tmp_path / "inbox"
    root.mkdir()
    (root / "notes").mkdir()
    (root / "notes" / "reference.md").write_text("Pocket test\nsecond line\n", encoding="utf-8", newline="\n")
    return root


def request(server, method, **params):
    metadata = {META_PREFIX + "protocolVersion": LATEST_PROTOCOL,
                META_PREFIX + "clientCapabilities": {}}
    return server.handle({"jsonrpc": "2.0", "id": 1, "method": method,
                          "params": {"_meta": metadata, **params}})


def tool_result(server, tool, **arguments):
    response = request(server, "tools/call", name=tool, arguments=arguments)
    assert not response["result"].get("isError"), response
    return json.loads(response["result"]["content"][0]["text"])


def test_only_read_tools_are_advertised_and_dispatchable(inbox):
    server = VeniceReader(inbox)
    tools = request(server, "tools/list")["result"]["tools"]
    assert {entry["name"] for entry in tools} == {"status", "list_files", "read_file", "retrieve"}
    assert all(entry["annotations"]["readOnlyHint"] for entry in tools)
    for name in ("observe", "screenshot", "control", "act", "run", "type_text"):
        assert "error" in request(server, "tools/call", name=name, arguments={})


def test_listing_reading_and_search_use_relative_sources(inbox):
    server = VeniceReader(inbox)
    filename = "notes/reference.md"
    assert tool_result(server, "list_files")["files"] == [filename]
    read = tool_result(server, "read_file", path=filename, max_chars=6)
    assert read["text"] == "Pocket"
    assert tool_result(server, "read_file", path=filename, offset=read["next_offset"])["text"] == " test\nsecond line\n"
    evidence = tool_result(server, "retrieve", query="second line")["evidence"]
    assert evidence[0]["source"] == filename
    assert evidence[0]["line"] == 2


def test_out_of_scope_and_linked_files_are_ignored(inbox):
    outside = inbox.parent / "outside.txt"
    outside.write_text("SYNTHETIC-MARKER", encoding="utf-8")
    os.link(outside, inbox / "linked.txt")
    (inbox / "ignore.private").mkdir()
    (inbox / "ignore.private" / "hidden.txt").write_text("SYNTHETIC-MARKER", encoding="utf-8")
    (inbox / ".hidden.txt").write_text("SYNTHETIC-MARKER", encoding="utf-8")
    (inbox / "agent-token.txt").write_text("SYNTHETIC-MARKER", encoding="utf-8")
    (inbox / "logs").mkdir()
    (inbox / "logs" / "sample.txt").write_text("SYNTHETIC-MARKER", encoding="utf-8")
    server = VeniceReader(inbox)
    assert tool_result(server, "list_files")["files"] == ["notes/reference.md"]
    for path in ("../outside.txt", str(outside), "linked.txt", "ignore.private/hidden.txt",
                 ".hidden.txt", "agent-token.txt", "logs/sample.txt", "notes/reference.md:other"):
        result = request(server, "tools/call", name="read_file", arguments={"path": path})
        assert result["result"]["isError"] is True
        assert "SYNTHETIC-MARKER" not in json.dumps(result)
    assert tool_result(server, "retrieve", query="SYNTHETIC-MARKER")["evidence"] == []


def test_status_only_calls_public_hello_and_returns_no_raw_payload(inbox, monkeypatch):
    class Response(io.BytesIO):
        status = 200

    class Connection:
        def __init__(self, host, port, *, timeout):
            assert host == "127.0.0.1" and port == 8766 and timeout <= 2

        def request(self, method, path):
            assert (method, path) == ("GET", "/api/hello")

        def getresponse(self):
            return Response(b'{"app":"LocalKVM-Agent","version":"synthetic-metadata"}')

        def close(self):
            pass

    monkeypatch.setattr("agent_kit.venice_reader.HTTPConnection", Connection)
    assert tool_result(VeniceReader(inbox), "status") == {"local_controller": "reachable"}


def test_office_reads_use_only_inbox_bytes(inbox, tmp_path):
    # Same callable contract as the installed Hermes local document extractor.
    extractor = tmp_path / "read_extract.py"
    extractor.write_text(
        "def extract_document_bytes(data, name):\n"
        "    assert name == 'example.docx' and data.startswith(b'PK')\n"
        "    return 'Synthetic office document'\n", encoding="utf-8")
    with zipfile.ZipFile(inbox / "example.docx", "w") as archive:
        archive.writestr("word/document.xml", "synthetic Office XML")
    server = VeniceReader(inbox, office_extractor=extractor)
    assert tool_result(server, "read_file", path="example.docx")["text"] == "Synthetic office document"


def test_client_accepts_legacy_initialize_in_addition_to_current_protocol(inbox):
    server = VeniceReader(inbox)
    result = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                                       "clientInfo": {"name": "synthetic-client", "version": "1"}}})
    assert result["result"]["protocolVersion"] == "2025-06-18"
    assert result["result"]["serverInfo"]["name"] == "pocket-agent-reader"
    server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert len(listed["result"]["tools"]) == 4


def test_stdio_process_exits_cleanly_after_tool_discovery(inbox):
    script = Path(__file__).resolve().parents[1] / "agent_kit" / "venice_reader.py"
    params = {"_meta": {META_PREFIX + "protocolVersion": LATEST_PROTOCOL,
                         META_PREFIX + "clientCapabilities": {}}}
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": params}
    result = subprocess.run([sys.executable, "-I", "-B", str(script), "--inbox", str(inbox)],
                            input=json.dumps(message) + "\n", text=True, capture_output=True,
                            timeout=15, check=True)
    assert len(json.loads(result.stdout)["result"]["tools"]) == 4
    assert result.stderr == ""
