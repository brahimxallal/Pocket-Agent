"""MCP 2026-07-28 wire contract tests; no hardware or credentials are used."""

import io
import json
import threading

import pytest

from agent_kit.mcp_server import McpServer, serve
from test_adapter_safety import FakeObservationClient


VERSION = "2026-07-28"
PREFIX = "io.modelcontextprotocol/"


def modern(method, request_id=1, **params):
    return {
        "jsonrpc": "2.0", "id": request_id, "method": method,
        "params": dict(params, _meta={
            PREFIX + "protocolVersion": VERSION,
            PREFIX + "clientInfo": {"name": "synthetic-test", "version": "1"},
            PREFIX + "clientCapabilities": {},
        }),
    }


def test_discovery_requires_no_handshake_and_returns_modern_wire_result():
    client = FakeObservationClient()
    server = McpServer(client)
    result = server.handle(modern("server/discover"))["result"]
    assert result["resultType"] == "complete"
    assert result["supportedVersions"] == [VERSION]
    assert result["capabilities"] == {"tools": {}}
    assert result["_meta"][PREFIX + "serverInfo"]["name"] == "localkvm-agent"
    assert result["ttlMs"] == 0
    assert result["cacheScope"] == "private"
    assert client.events == []
    assert not server.initialized


def test_tools_list_and_call_work_without_discovery():
    server = McpServer(FakeObservationClient())
    result = server.handle(modern("tools/list"))["result"]
    assert result["resultType"] == "complete"
    assert result["ttlMs"] == 0
    assert result["cacheScope"] == "private"
    assert any(tool["name"] == "status" for tool in result["tools"])
    result = server.handle(modern("tools/call", 2, name="status", arguments={}))["result"]
    assert result["resultType"] == "complete"
    assert result["structuredContent"]["agent"]["control_epoch"] == "epoch-4"
    assert PREFIX + "serverInfo" in result["_meta"]


@pytest.mark.parametrize("metadata", [{"progressToken": 0}, {"progressToken": "synthetic"}, {}])
def test_compatibility_accepts_request_metadata_from_codex(metadata):
    server = McpServer(FakeObservationClient(), protocol_compatibility=True)
    init = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "clientInfo": {}, "capabilities": {},
    }})
    assert "result" in init
    server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list",
                            "params": {"_meta": metadata}})
    assert any(tool["name"] == "status" for tool in listed["result"]["tools"])
    called = server.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                            "params": {"name": "status", "arguments": {}, "_meta": metadata}})
    assert called["result"]["structuredContent"]["agent"]["control_epoch"] == "epoch-4"
    invalid = server.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/list",
                             "params": {"_meta": metadata, "unexpected": True}})
    assert invalid["error"]["code"] == -32602


@pytest.mark.parametrize("missing", ["protocolVersion", "clientCapabilities"])
def test_required_metadata_is_validated_on_every_request(missing):
    client = FakeObservationClient()
    server = McpServer(client)
    assert "result" in server.handle(modern("server/discover"))
    request = modern("tools/call", 2, name="status")
    del request["params"]["_meta"][PREFIX + missing]
    assert server.handle(request)["error"]["code"] == -32602
    assert client.events == []


@pytest.mark.parametrize("field,value", [
    ("protocolVersion", 20260728), ("clientCapabilities", []),
    ("clientInfo", "name"), ("clientInfo", {"name": "test"}),
    ("clientInfo", {"name": "test", "version": 1}),
])
def test_malformed_metadata_fails_before_backend_dispatch(field, value):
    client = FakeObservationClient()
    server = McpServer(client)
    request = modern("tools/call", name="status")
    request["params"]["_meta"][PREFIX + field] = value
    assert server.handle(request)["error"]["code"] == -32602
    assert client.events == []


def test_client_identity_is_optional_and_not_an_authorization_gate():
    server = McpServer(FakeObservationClient())
    request = modern("tools/list")
    del request["params"]["_meta"][PREFIX + "clientInfo"]
    assert "result" in server.handle(request)


def test_unknown_version_returns_supported_versions_without_poisoning_next_request():
    server = McpServer(FakeObservationClient())
    request = modern("tools/list")
    request["params"]["_meta"][PREFIX + "protocolVersion"] = "2099-01-01"
    error = server.handle(request)["error"]
    assert error["code"] == -32022
    assert error["data"] == {"requested": "2099-01-01", "supported": [VERSION]}
    assert "result" in server.handle(modern("tools/list", 2))


def test_default_rejects_initialize_and_removed_ping():
    server = McpServer(FakeObservationClient())
    init = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "clientInfo": {}, "capabilities": {},
    }})
    assert init["error"]["code"] == -32601
    assert VERSION in init["error"]["message"]
    assert server.handle(modern("ping", 2))["error"]["code"] == -32601


def test_completed_request_id_can_be_reused_but_outstanding_id_cannot():
    started, finish = threading.Event(), threading.Event()

    class SlowClient(FakeObservationClient):
        def status(self):
            started.set()
            assert finish.wait(3)
            return super().status()

    server = McpServer(SlowClient())
    replies = []
    worker = threading.Thread(target=lambda: replies.append(
        server.handle(modern("tools/call", name="status"))))
    worker.start()
    try:
        assert started.wait(3)
        assert server.handle(modern("tools/list"))["error"]["code"] == -32600
    finally:
        finish.set()
        worker.join(3)
    assert replies[0]["result"]["isError"] is False
    assert "result" in server.handle(modern("tools/list"))
    assert "result" in server.handle(modern("tools/list"))


def test_modern_stdio_rejects_batches_and_stays_usable():
    client = FakeObservationClient()
    output = io.BytesIO()
    incoming = io.BytesIO((json.dumps([modern("tools/list")]) + "\n" +
                           json.dumps(modern("server/discover", 2)) + "\n").encode())
    serve(McpServer(client), incoming, output)
    replies = [json.loads(line) for line in output.getvalue().splitlines()]
    assert replies[0]["error"]["code"] == -32600
    assert replies[1]["result"]["supportedVersions"] == [VERSION]
    assert client.events == ["release"]


def test_explicit_protocol_compatibility_preserves_observation_binding():
    server = McpServer(FakeObservationClient(), protocol_compatibility=True)
    init = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-03-26", "clientInfo": {}, "capabilities": {},
    }})
    assert init["result"]["protocolVersion"] == "2025-03-26"
    assert "resultType" not in init["result"]
    server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    old = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    click = next(tool for tool in old["result"]["tools"] if tool["name"] == "click")
    assert "observation_id" in click["inputSchema"]["required"]
    assert "resultType" not in old["result"]
    fresh = server.handle(modern("tools/call", 3, name="status"))["result"]
    assert "structuredContent" in fresh
    assert fresh["resultType"] == "complete"
    old_call = server.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                              "params": {"name": "status"}})["result"]
    assert "structuredContent" not in old_call
    assert "resultType" not in old_call


@pytest.mark.parametrize("name", ["status", "click"])
def test_modern_cancel_suppresses_response_even_for_blocked_read(name):
    started, finish = threading.Event(), threading.Event()

    class BlockedClient(FakeObservationClient):
        def status(self):
            if name == "status":
                started.set()
                assert finish.wait(3)
            return super().status()

        def click(self, x, y, **kwargs):
            started.set()
            assert finish.wait(3)
            return super().click(x, y, **kwargs)

    client = BlockedClient()
    server = McpServer(client)
    arguments = {}
    if name == "click":
        assert not server.call_tool({"name": "screenshot"})["isError"]
        arguments = {"x": 2, "y": 2, "observation_id": "obs-1"}
        server.active_request = "cancel-me"
    replies = []
    worker = threading.Thread(target=lambda: replies.append(server.handle(
        modern("tools/call", "cancel-me", name=name, arguments=arguments))))
    worker.start()
    try:
        assert started.wait(3)
        server.handle({"jsonrpc": "2.0", "method": "notifications/cancelled",
                       "params": {"requestId": "cancel-me"}})
    finally:
        finish.set()
        worker.join(3)
    assert replies == [None]
    assert ("release" in client.events) == (name == "click")
    assert "result" in server.handle(modern("tools/list", "cancel-me"))


def test_discovery_uses_subclass_instructions_and_scheduler_hooks():
    class CustomServer(McpServer):
        def __init__(self, client):
            super().__init__(client)
            self.instructions = "synthetic compact tools"
            self.action_tool_names = {"act"}
            self.read_tool_names = {"observe"}

    server = CustomServer(FakeObservationClient())
    assert server.handle(modern("server/discover"))["result"]["instructions"] == "synthetic compact tools"
    assert server.is_action_request(modern("tools/call", name="act"))
    assert server.is_read_request(modern("tools/call", name="observe"))
    assert not server.is_action_request(modern("tools/call", name="control"))
    assert not server.is_read_request(modern("tools/call", name="control"))


def test_invalid_metadata_in_legacy_batch_does_not_crash_stdio():
    server = McpServer(FakeObservationClient(), protocol_compatibility=True)
    server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                   "params": {"protocolVersion": "2025-03-26"}})
    server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"})
    batch = [{"jsonrpc": "2.0", "id": 2, "method": "ping", "params": {"_meta": 1}}]
    output = io.BytesIO()
    serve(server, io.BytesIO((json.dumps(batch) + "\n" +
                              json.dumps(modern("server/discover", 3)) + "\n").encode()), output)
    replies = [json.loads(line) for line in output.getvalue().splitlines()]
    assert any(isinstance(reply, dict) and reply.get("id") == 3 and "result" in reply for reply in replies)


@pytest.mark.parametrize("options,code", [([], "grounding_disabled"),
    (["--grounding-endpoint", "http://localhost:8080/v1/chat/completions", "--grounding-model", "local"], None),
    (["--grounding-model", "local"], "grounding_configuration_error"),
    (["--grounding-family", "bad"], "grounding_configuration_error"),
    (["--grounding-timeout", "not-a-number"], "grounding_configuration_error"),
    (["--grounding-timeout", "31"], "grounding_configuration_error")])
def test_compact_startup_grounding_options_are_lazy_and_invalid_settings_preserve_ocr(monkeypatch, options, code):
    import sys
    import socket
    from agent_kit import mcp_server, action_safety, retrieval
    from agent_kit.grounding_client import GroundingClient
    from agent_kit.perception import PerceptionEngine
    from test_agentic_server import FakeClient, call

    def forbidden(*args, **kwargs):
        pytest.fail("startup must not send or read runtime collaborators")
    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", forbidden)
    monkeypatch.setattr(GroundingClient, "ground", forbidden)
    client = FakeClient()
    client.base_url = "http://127.0.0.1:8766"
    monkeypatch.setattr(mcp_server, "LocalKVMClient", lambda **kwargs: client)
    monkeypatch.setattr(action_safety, "ApprovalStore", lambda path: object())
    monkeypatch.setattr(retrieval, "RetrievalService", lambda *args: object())
    served = []
    monkeypatch.setattr(mcp_server, "serve", lambda server, *args: served.append(server))
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO()))
    assert mcp_server.main(options) == 0
    assert client.n == 0 and not client.actions
    server = served[0]
    assert server.grounding.config.error_code == code
    if code is None:
        assert server.grounding.config.timeout == 20
        assert server.grounding.config.model_family == "qwen3-vl"
    server.perception = PerceptionEngine(detector=lambda _: [])
    assert not call(server, "observe")["isError"]


def test_granular_startup_does_not_construct_grounding(monkeypatch):
    import sys
    from agent_kit import mcp_server, grounding_client
    client = FakeObservationClient()
    client.base_url = "http://127.0.0.1:8766"
    monkeypatch.setattr(mcp_server, "LocalKVMClient", lambda **kwargs: client)
    monkeypatch.setattr(grounding_client, "GroundingClient", lambda *args, **kwargs: pytest.fail("compact only"))
    served = []
    monkeypatch.setattr(mcp_server, "serve", lambda server, *args: served.append(server))
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO()))
    assert mcp_server.main(["--tool-surface", "granular", "--grounding-model", "local"]) == 0
    assert not hasattr(served[0], "grounding")
    assert "find" not in served[0].schemas["screenshot"]["properties"]
    assert client.events == []


@pytest.fixture
def secret_startup(monkeypatch):
    import ctypes
    import socket
    import sys
    from types import SimpleNamespace
    from agent_kit import mcp_server, agentic_server, action_safety, retrieval, typing_secrets
    real_server = agentic_server.AgenticMcpServer

    calls = []
    served = []

    def forbidden(*args, **kwargs):
        pytest.fail("startup may not read credentials, network or runtime state")

    for name in ("WinDLL", "CDLL", "OleDLL", "PyDLL"):
        monkeypatch.setattr(ctypes, name, forbidden, raising=False)
    for name in ("windll", "cdll", "oledll", "pydll"):
        monkeypatch.setattr(ctypes, name, None, raising=False)
    for name in ("socket", "create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, forbidden)
    client = SimpleNamespace(base_url="http://127.0.0.1:8766", status=forbidden,
                             screenshot=forbidden, type_text=forbidden)
    resolver = SimpleNamespace(version=forbidden, resolve=forbidden)

    def make_client(**kwargs):
        calls.append("client")
        return client

    def make_store(*args):
        calls.append("store")
        return object()

    def make_resolver():
        calls.append("resolver")
        return resolver

    class FakeCompact:
        def __init__(self, client, *, typing_secret_names=frozenset(), secret_resolver=None, **kwargs):
            self.names = typing_secret_names
            self.resolver = secret_resolver

    monkeypatch.setattr(mcp_server, "LocalKVMClient", make_client)
    monkeypatch.setattr(action_safety, "ApprovalStore", make_store)
    monkeypatch.setattr(retrieval, "RetrievalService", lambda *args: object())
    monkeypatch.setattr(typing_secrets, "WindowsCredentialResolver", make_resolver)
    monkeypatch.setattr(agentic_server, "AgenticMcpServer", FakeCompact)
    monkeypatch.setattr(mcp_server, "serve", lambda server, *args: served.append(server))
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO()))
    return SimpleNamespace(main=mcp_server.main, calls=calls, served=served, resolver=resolver,
                           module=agentic_server, real_server=real_server)


def test_typing_secret_startup_is_empty_and_lazy_by_default(secret_startup):
    startup = secret_startup
    assert startup.main([]) == 0
    assert startup.served[0].names == frozenset()
    assert startup.served[0].resolver is None
    assert "resolver" not in startup.calls


def test_file_secret_directory_requires_named_allowlist_before_runtime(secret_startup, capsys):
    with pytest.raises(SystemExit) as error:
        secret_startup.main(["--typing-secret-dir", "/synthetic/typing.private"])
    assert error.value.code == 2
    assert secret_startup.calls == []
    assert "--typing-secret-dir requires --typing-secret" in capsys.readouterr().err


def test_named_file_resolver_is_selected_without_opening_credentials(secret_startup, monkeypatch):
    import sys
    from types import SimpleNamespace
    roots = []
    resolver = object()

    def make_resolver(root):
        roots.append(root)
        return resolver

    monkeypatch.setitem(sys.modules, "agent_kit.file_secrets", SimpleNamespace(FileCredentialResolver=make_resolver))
    assert secret_startup.main(["--typing-secret-dir", "/synthetic/typing.private",
                                "--typing-secret", "demo-login"]) == 0
    assert roots == ["/synthetic/typing.private"]
    assert secret_startup.served[0].resolver is resolver
    assert secret_startup.served[0].names == frozenset(["demo-login"])
    assert "resolver" not in secret_startup.calls


def test_typing_secret_startup_deduplicates_and_injects_immutable_allowlist(secret_startup):
    startup = secret_startup
    assert startup.main(["--typing-secret", "z", "--typing-secret", "a", "--typing-secret", "z"]) == 0
    assert startup.served[0].names == frozenset(["a", "z"])
    assert isinstance(startup.served[0].names, frozenset)
    assert startup.served[0].resolver is startup.resolver
    assert startup.calls.count("resolver") == 1


@pytest.mark.parametrize("name", ["", "A", "_a", "a" * 33, "a b", "a\n", "invented.private.sentinel"])
def test_typing_secret_invalid_startup_names_fail_before_runtime(secret_startup, name, capsys):
    with pytest.raises(SystemExit) as error:
        secret_startup.main(["--typing-secret", name])
    assert error.value.code == 2
    assert secret_startup.calls == []
    assert secret_startup.served == []
    assert "Invalid secret template or name." in capsys.readouterr().err


def test_typing_secret_granular_opt_in_is_rejected_before_runtime(secret_startup, capsys):
    with pytest.raises(SystemExit) as error:
        secret_startup.main(["--tool-surface", "granular", "--typing-secret", "demo-login"])
    assert error.value.code == 2
    assert secret_startup.calls == []
    assert "--typing-secret requires --tool-surface compact" in capsys.readouterr().err


def test_typing_secret_granular_default_never_constructs_resolver(secret_startup):
    assert secret_startup.main(["--tool-surface", "granular"]) == 0
    assert secret_startup.calls == ["client"]
    assert isinstance(secret_startup.served[0], McpServer)


def test_typing_secret_startup_keeps_real_compact_server(secret_startup, monkeypatch):
    startup = secret_startup
    monkeypatch.setattr(startup.module, "AgenticMcpServer", startup.real_server)
    assert startup.main(["--typing-secret", "demo-login"]) == 0
    server = startup.served[0]
    assert isinstance(server, startup.real_server)
    assert server.typing_secret_names == frozenset(["demo-login"])
    assert server.secret_resolver is startup.resolver
    assert startup.calls == ["resolver", "client", "store"]


@pytest.mark.parametrize("options,valid,mode,limits,names", [
    ([], True, "off", (False, None, None), []),
    (["--autonomy", "off"], True, "off", (False, None, None), []),
    (["--autonomy", "full"], True, "full", (False, None, None), []),
    (["--autonomy", "full", "--log-level", "ERROR", "--typing-secret", "synthetic-name-alpha",
      "--typing-secret", "synthetic-name-zulu", "--typing-secret", "synthetic-name-alpha"], True, "full", (False, None, None), ["synthetic-name-alpha", "synthetic-name-zulu"]),
    (["--autonomy", "off", "--typing-secret", "synthetic-name-alpha"], True, "off", (False, None, None), ["synthetic-name-alpha"]),
    (["--autonomy", "full", "--autonomy-stop-on-loop", "--autonomy-max-actions", "3",
      "--autonomy-max-seconds", "2.5"], True, "full", (True, 3, 2.5), []),
    (["--tool-surface", "granular", "--autonomy", "off"], True, "off", (False, None, None), []),
    (["--tool-surface", "granular", "--autonomy", "full"], False, None, None, []),
    (["--autonomy", "invalid"], False, None, None, []),
    *[(args, False, None, None, []) for args in [
        ["--autonomy-stop-on-loop"], ["--autonomy-max-actions", "1"], ["--autonomy-max-seconds", "1"],
        ["--tool-surface", "granular", "--autonomy-max-actions", "1"],
        *[["--autonomy", "full", "--autonomy-max-actions", v] for v in ("0", "-1", "1.5", "bad")],
        *[["--autonomy", "full", "--autonomy-max-seconds", v] for v in ("0", "-1", "nan", "inf", "bad")],
    ]],
])
def test_autonomy_startup_options_and_logs(secret_startup, monkeypatch, capsys, options, valid, mode, limits, names):
    startup = secret_startup
    from agent_kit import mcp_server
    at_serve = []
    def serve_snapshot(server, *args):
        at_serve.append(capsys.readouterr().err)
        startup.served.append(server)
    monkeypatch.setattr(mcp_server, "serve", serve_snapshot)
    monkeypatch.setattr(startup.module, "AgenticMcpServer", startup.real_server)
    if not valid:
        with pytest.raises(SystemExit) as exc:
            startup.main(options)
        assert exc.value.code == 2
        assert startup.calls == [] and startup.served == []
        assert "LocalKVM autonomy:" not in capsys.readouterr().err
        return
    assert startup.main(options) == 0
    captured = "".join(at_serve) + capsys.readouterr().err
    lines = captured.splitlines()
    assert "synthetic-name-alpha" not in captured and "synthetic-name-zulu" not in captured
    loop, count, seconds = limits
    expected = (f"LocalKVM autonomy: mode={mode}; no_progress_repeat={str(loop).lower()}; "
                f"max_actions={count if count is not None else 'disabled'}; "
                f"max_seconds={seconds if seconds is not None else 'disabled'}")
    assert len(at_serve) == 1 and expected in at_serve[0].splitlines()
    assert lines.count(expected) == 1
    warnings = [line for line in lines if line.startswith("LocalKVM autonomy warning")]
    if mode == "full" and names:
        assert warnings == [f"LocalKVM autonomy warning ({len(names)} allowlisted names): "
            "In full mode an allowlisted secret can be typed into any field the model chooses, "
            "including injected phishing fields, with no human review. Combine --typing-secret "
            "with --autonomy full only where disclosure to anything on the target is acceptable."]
    else:
        assert warnings == []
    if isinstance(startup.served[0], startup.real_server):
        assert startup.served[0]._autonomy == (mode, *limits)
        assert startup.served[0].typing_secret_names == frozenset(names)


@pytest.mark.parametrize("kwargs", [
    {"autonomy": "bad"}, {"autonomy": None}, {"autonomy_stop_on_loop": True},
    {"autonomy_max_actions": 1}, {"autonomy_max_seconds": 1},
    *[{"autonomy": "full", "autonomy_max_actions": v} for v in (True, 0, -1, 1.5, "1")],
    *[{"autonomy": "full", "autonomy_max_seconds": v} for v in (True, 0, -1, float("nan"), float("inf"), "1")],
    {"autonomy": "full", "autonomy_stop_on_loop": 1},
])
def test_autonomy_startup_options_and_logs_direct_validation(monkeypatch, kwargs):
    from agent_kit import agentic_server
    def forbidden(*a, **kw):
        pytest.fail("validation must precede runtime construction")
    for name in ("PerceptionEngine", "RetrievalService", "GroundingClient"):
        monkeypatch.setattr(agentic_server, name, forbidden)
    with pytest.raises(ValueError):
        agentic_server.AgenticMcpServer(object(), approvals=object(), **kwargs)


@pytest.mark.parametrize("compatibility", [False, True])
def test_autonomy_metadata_and_catalogue_isolation(tmp_path, compatibility):
    import copy
    import hashlib
    from agent_kit.agentic_server import AgenticMcpServer, COMPACT_SPECS, INSTRUCTIONS
    from agent_kit.action_safety import ApprovalStore
    from agent_kit import agentic_server as compact
    from test_agentic_server import FakeClient, call
    original = copy.deepcopy(COMPACT_SPECS)
    store = ApprovalStore(tmp_path / "audit.sqlite3")
    off = AgenticMcpServer(FakeClient(), approvals=store, protocol_compatibility=compatibility)
    full = AgenticMcpServer(FakeClient(), approvals=store, autonomy="full", protocol_compatibility=compatibility)
    assert off.instructions == INSTRUCTIONS
    assert hashlib.sha256(INSTRUCTIONS.encode()).hexdigest() == "caf07b2c89da95b140144fcbeb0e0ab887104531d54fa92a8a8a7cfb6b068d4d"
    assert off.specs == original == COMPACT_SPECS
    assert hashlib.sha256(json.dumps(off.specs, sort_keys=True).encode()).hexdigest() == (
        "be22467ed30ec03851185be4189d709d1a3a9b1dc643b59750de8ae3268220f9")
    assert full.instructions == compact.FULL_INSTRUCTIONS
    assert full.specs[1]["description"] == compact.FULL_ACT_DESCRIPTION
    assert full.specs[4]["description"] == compact.FULL_CONTROL_DESCRIPTION
    assert full.schemas == off.schemas
    for index in (0, 2, 3):
        assert full.specs[index] == off.specs[index]
    for server in (full, off):
        discovered = server.handle(modern("server/discover"))["result"]
        assert discovered["instructions"] == server.instructions
        assert server.handle(modern("tools/list"))["result"]["tools"] == server.specs
        if compatibility:
            initialized = server.handle({"jsonrpc": "2.0", "id": "init", "method": "initialize", "params": {"protocolVersion": "2025-11-25"}})
            assert initialized["result"]["instructions"] == server.instructions
        assert call(server, "observe", autonomy="full")["isError"]
        assert server._autonomy[0] == ("full" if server is full else "off")
    assert COMPACT_SPECS == original
