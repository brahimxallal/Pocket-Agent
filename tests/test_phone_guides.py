"""Synthetic guide files only; no operator skill/runtime data."""
import importlib
import io
import json
from pathlib import Path

import pytest


def module():
    return importlib.import_module("wireless_kvm.phone_guides")


def server(tmp_path):
    mod = module()
    for path in mod.GUIDES.values():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("one\ntwo\nthree\nfour\n", encoding="utf-8")
    return mod.GuideServer(tmp_path)


def initialize(instance):
    answer = instance.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "synthetic", "version": "1"}}})
    instance.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    return answer["result"]


def read(instance, **args):
    return instance.call_tool({"name": "read_guide", "arguments": args})


def test_discovery_and_paged_read_without_hardware(tmp_path):
    instance = server(tmp_path)
    init = initialize(instance)
    assert init["serverInfo"]["name"] == "pocket-guides"
    reply = instance.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list",
                             "params": {"_meta": {"progressToken": 0}}})
    assert [tool["name"] for tool in reply["result"]["tools"]] == ["read_guide"]
    assert reply["result"]["tools"][0]["annotations"]["readOnlyHint"] is True
    result = read(instance, guide="controls", start_line=2, max_lines=2)
    assert result["isError"] is False
    assert result["structuredContent"]["next_line"] == 4
    assert "2: two\n3: three" in result["content"][0]["text"]
    assert instance.client is None
    instance.cancel()


@pytest.mark.parametrize("guide", ["iphone", "offline", "tailnet", "performance"])
def test_upgrade_guides_are_available_without_hardware(tmp_path, guide):
    instance = server(tmp_path)
    result = read(instance, guide=guide)
    assert result["isError"] is False
    assert "one" in result["content"][0]["text"]
    assert instance.client is None


@pytest.mark.parametrize("guide", ["../wireless.private/device-token", "config.json", "/etc/passwd", "missing"])
def test_unknown_guide_never_opens_a_file(tmp_path, monkeypatch, guide):
    instance = server(tmp_path)
    monkeypatch.setattr(Path, "open", lambda *a, **k: pytest.fail("unexpected file read"))
    assert read(instance, guide=guide)["isError"] is True


@pytest.mark.parametrize("args", [{"start_line": 0}, {"start_line": True}, {"max_lines": 201},
                                  {"max_lines": 0}, {"path": "secrets"}])
def test_invalid_read_arguments_are_rejected(tmp_path, args):
    assert read(server(tmp_path), guide="controls", **args)["isError"] is True


def test_guide_symlink_is_rejected(tmp_path):
    instance = server(tmp_path)
    target = tmp_path / module().GUIDES["controls"]
    target.unlink()
    outside = tmp_path.parent / "synthetic-outside.md"
    outside.write_text("must not be read")
    try:
        target.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks unavailable")
    assert read(instance, guide="controls")["isError"] is True


def test_stdio_shutdown_does_not_need_a_device(tmp_path):
    instance = server(tmp_path)
    message = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}}
    out = io.BytesIO()
    module().serve(instance, io.BytesIO((json.dumps(message) + "\n").encode()), out)
    assert json.loads(out.getvalue())["result"]["serverInfo"]["name"] == "pocket-guides"
    assert instance.cancelled.is_set()
