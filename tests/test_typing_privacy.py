"""Core typing privacy without service constructors, listeners or real devices."""

import asyncio
from collections import OrderedDict
import ctypes
import importlib
import json
import socket
import sys
import threading
from types import SimpleNamespace

import pytest

from agent_kit.kvm_client import LocalKVMClient, LocalKVMError
from agent_kit.mcp_server import McpServer
from kvm.agent import AgentService, _Held
from kvm.keys import text_to_steps


TEXT = "invented-private-sentinel✓✓☃☃"


@pytest.fixture(autouse=True)
def forbid_live_dependencies(monkeypatch):
    from kvm.config import Config
    from kvm.link import Link

    def forbidden(*args, **kwargs):
        pytest.fail("live credentials, runtime files, network and devices are forbidden")

    for name in ("WinDLL", "CDLL", "OleDLL", "PyDLL"):
        monkeypatch.setattr(ctypes, name, forbidden, raising=False)
    for name in ("windll", "cdll", "oledll", "pydll"):
        monkeypatch.setattr(ctypes, name, None, raising=False)
    for name in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, forbidden)
    for cls in (AgentService, Config, Link, LocalKVMClient):
        monkeypatch.setattr(cls, "__init__", forbidden)
    monkeypatch.setattr(LocalKVMClient, "_resolve_token", forbidden)
    monkeypatch.setattr(LocalKVMClient, "_request", forbidden)


@pytest.fixture
def core():
    service = object.__new__(AgentService)
    service.config = SimpleNamespace(agent=lambda: {
        "max_text_chars": 10000, "typing_layout": "us", "typing_speed": "normal"})
    service._held = _Held()
    service._held_epoch = "fake-epoch"
    service._compile_lock = threading.Lock()
    service._tickets_lock = threading.Lock()
    service._forget_lock = threading.Lock()
    service._tickets = OrderedDict()
    service._requests = OrderedDict()
    events = []
    service.publish = events.append
    return service, events


def completed_ticket(service, *, state="done", text=TEXT):
    ticket, items = service._compile([{"type": "type", "text": text}], "norm")
    ticket.request_id = "fake-request"
    ticket.compile_epoch = "fake-epoch"
    ticket.callbacks.append(service._on_ticket_end)
    service._remember_ticket(ticket)
    service._requests[ticket.request_id] = ("fake-digest", "fake-epoch", ticket)
    ticket.seal()
    if state == "done":
        for item in items:
            ticket.item_ok(item.index)  # in-memory acknowledgement; no link worker
    elif state != "pending":
        ticket.item_failed(0, "failed", "synthetic link failure", state)
    return ticket, items


def assert_private(value):
    rendered = json.dumps(value, ensure_ascii=False, default=str)
    for sentinel in ("invented-private-sentinel", "✓", "☃"):
        assert sentinel not in rendered


@pytest.mark.parametrize("layout,text,count", [
    ("us", TEXT, 2), ("fr", "â€✓✓☃", 2), ("us", "✓✓✓", 1),
])
def test_compile_one_reports_distinct_counts_and_preserves_steps(core, layout, text, count):
    service, _ = core
    expected, skipped, typed = text_to_steps(text, layout, "normal")
    items, detail = service._compile_one({"type": "type", "text": text, "layout": layout}, "norm")
    assert [(item.args["mods"], item.args["keys"], item.hold_ms) for item in items] == expected
    assert all(item.op == "key_report" for item in items)
    assert len(skipped) == count
    assert detail == f"typed {typed} characters; skipped {count} distinct unsupported characters ({layout} layout)"
    assert_private(detail)


def test_supported_text_retains_original_detail_and_crlf_mapping(core):
    items, detail = core[0]._compile_one({"type": "type", "text": "a\r\nb"}, "norm")
    assert detail == "typed 3 characters"
    assert [(i.args["mods"], i.args["keys"], i.hold_ms) for i in items] == text_to_steps("a\nb", "us")[0]


@pytest.mark.parametrize("state", ["pending", "done", "failed", "cancelled"])
@pytest.mark.parametrize("surface", ["ticket_dict", "result", "ticket", "request"])
def test_compiled_detail_cannot_leak_via_later_serialization(core, state, surface):
    service, _ = core
    ticket, _ = completed_ticket(service, state=state)
    if surface == "ticket_dict":
        result = ticket.as_dict()
    elif surface == "result":
        result = service._result(ticket)
    elif surface == "ticket":
        result = service.ticket(ticket.id)
    else:
        result = service.request(ticket.request_id)
    assert_private(result)
    assert "skipped 2 distinct unsupported characters" in str(result)


@pytest.mark.parametrize("state", ["done", "failed", "cancelled"])
def test_event_and_log_paths_never_contain_typed_or_skipped_values(core, capsys, caplog, state):
    service, events = core
    ticket, _ = completed_ticket(service, state=state)
    assert len(events) == 1
    assert events[0]["ticket"] == ticket.id
    assert_private(events)
    captured = capsys.readouterr()
    assert_private(captured.out + captured.err + caplog.text)


def fake_client(service, state="done"):
    client = object.__new__(LocalKVMClient)

    def request(method, path, body=None, timeout=None):
        assert method == "POST" and path == "/type"
        ticket, _ = completed_ticket(service, state=state, text=body["text"])
        status, result = service._result(ticket)
        return status, {}, json.dumps(result).encode()

    client._request = request
    return client


@pytest.mark.parametrize("state", ["done", "failed", "pending"])
def test_real_client_json_and_error_paths_with_in_memory_transport(core, state):
    client = fake_client(core[0], state)
    if state == "done":
        assert_private(client.type_text(TEXT))
    else:
        with pytest.raises(LocalKVMError) as error:
            client.type_text(TEXT)
        assert_private(error.value.body)
        assert_private(error.value.describe())


@pytest.mark.parametrize("state", ["done", "failed", "pending"])
def test_granular_result_and_error_do_not_restore_skipped_values(core, state, caplog):
    server = McpServer(fake_client(core[0], state), legacy=True)
    result = server.call_tool({"name": "type_text", "arguments": {"text": TEXT}})
    assert result["isError"] is (state != "done")
    assert_private(result)
    assert_private(caplog.text)


def test_browser_use_typing_result_and_memory_are_private(core, monkeypatch):
    from agent_kit import kvm_client

    # Importing this adapter normally constructs a URL-only client. Substitute it
    # before import as well, so even that constructor cannot inspect runtime state.
    with monkeypatch.context() as patch:
        patch.setattr(kvm_client, "LocalKVMClient", lambda **kw: SimpleNamespace(base_url="http://127.0.0.1:8766"))
        browser = importlib.import_module("agent_kit.browser_use_tools")

    class Registry:
        def __init__(self):
            self.functions = {}

        def action(self, *args, **kwargs):
            def register(fn):
                self.functions[fn.__name__] = fn
                return fn
            return register

    monkeypatch.setenv("ANONYMIZED_TELEMETRY", "false")
    monkeypatch.setenv("BROWSER_USE_CLOUD_SYNC", "false")
    monkeypatch.setitem(sys.modules, "browser_use", SimpleNamespace(ActionResult=SimpleNamespace, Tools=Registry))

    async def in_memory_call(fn, *args, **kwargs):
        return fn(*args, **kwargs)

    monkeypatch.setattr(asyncio, "to_thread", in_memory_call)

    def actions(steps, **kwargs):
        ticket, _ = completed_ticket(core[0], text=steps[0]["text"])
        return core[0]._result(ticket)[1]

    client = SimpleNamespace(actions=actions, release=lambda: {}, resume=lambda: {})
    registry = browser.build_tools(client=client, tools=Registry(), legacy=True)
    coroutine = registry.functions["kvm_type"](TEXT)
    try:
        with pytest.raises(StopIteration) as completed:
            coroutine.send(None)  # all awaited work is immediate; no event loop/socket/thread
        result = completed.value.value
    finally:
        coroutine.close()
    assert_private(vars(result))
    assert "distinct unsupported characters" in result.long_term_memory


@pytest.mark.parametrize("state", ["done", "pending", "failed"])
def test_compact_projection_contains_nested_core_ticket_diagnostics(core, state):
    from agent_kit import typing_secrets
    ticket, _ = completed_ticket(core[0], state=state)
    ticket.set_detail(0, "invented-private-sentinel")
    body = core[0]._result(ticket)[1]
    assert "invented-private-sentinel" in repr(body)  # Demonstrate a real tainted diagnostic.
    project = getattr(typing_secrets, "public_action_result", None)
    assert callable(project), "missing compact diagnostic projection"
    public = project(body, request_id="fake-request")
    assert_private(public)
    assert public["ticket"] == ticket.id and public["request_id"] == "fake-request"
    assert public["input_acknowledged"] is (state == "done")
