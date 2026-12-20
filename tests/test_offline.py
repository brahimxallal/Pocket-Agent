"""Offline planning uses synthetic requests only; no hardware/model is contacted."""
import json

import pytest

from agent_kit import offline


@pytest.mark.parametrize("text,action", [
    ("task_manager", "task_manager"), ("Open Task Manager", "task_manager"),
    ("settings", "settings"), ("open settings", "settings"),
    ("run_dialog", "run_dialog"), ("open run dialog", "run_dialog"),
    ("terminal", "terminal"), ("  OPEN TERMINAL  ", "terminal"),
])
def test_exact_catalog_matches_whole_commands(text, action):
    assert offline.exact_action(text) == action


@pytest.mark.parametrize("text", [
    "", "do not open settings", "don't open task manager", "not terminal",
    "open settings and terminal", "open terminal then settings", "settings; whoami",
    "open settings please", "open ms-settings:privacy", "close terminal", "open a file",
    "settings\nterminal", "open\nterminal", "x" * 501, None, 17,
])
def test_unknown_ambiguous_negated_or_malformed_command_abstains(text):
    assert offline.exact_action(text) is None


@pytest.mark.parametrize("action,workflow,params", [
    ("task_manager", "windows.task-manager", {}),
    ("settings", "windows.settings", {"uri": "ms-settings:"}),
    ("run_dialog", "windows.run-dialog", {}),
    ("terminal", "windows.terminal", {}),
])
def test_workflows_are_fixed_and_not_model_parameters(action, workflow, params):
    assert offline.workflow_request(action) == {
        "name": "run", "arguments": {"workflow": workflow, "params": params, "image": False}}
    changed = offline.workflow_request(action)
    changed["arguments"]["params"]["uri"] = "arbitrary"
    assert offline.workflow_request(action)["arguments"]["params"] == params


def test_unknown_action_cannot_construct_workflow():
    with pytest.raises(offline.OfflineError):
        offline.workflow_request("windows.settings")


@pytest.mark.parametrize("action", ["task_manager", "settings", "run_dialog", "terminal", "abstain"])
def test_strict_suggestion_accepts_only_catalog_enum(action):
    assert offline.validate_suggestion(json.dumps({"action": action})) == action


@pytest.mark.parametrize("payload", [
    '{"action":"settings","action":"terminal"}',
    '{"action":"settings","params":{"uri":"evil"}}',
    '{"action":"windows.settings"}', '{"action":"shell"}',
    '{"action":null}', '{"action":true}', '{}', '[]', 'null',
    '{"action":"settings"', '{"action":"settings"} trailing',
    '```json\n{"action":"settings"}\n```',
    '{"action":"settings","value":NaN}', ' ' * 4097,
    b'\xff', b'{"action":"settings"}\x00',
])
def test_strict_suggestion_rejects_untrusted_output(payload):
    with pytest.raises(offline.OfflineError):
        offline.validate_suggestion(payload)


class Response:
    def __init__(self, data, status=200):
        self.data, self.status = data, status
        self.read_limits = []

    def read(self, amount):
        self.read_limits.append(amount)
        return self.data[:amount]


class Connection:
    def __init__(self, response):
        self.response = response
        self.requests = []
        self.closed = False

    def request(self, method, path, body, headers):
        self.requests.append((method, path, json.loads(body), headers))

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


def envelope(content='{"action":"settings"}'):
    return json.dumps({"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}).encode()


def connection(monkeypatch, response):
    conn, destinations = Connection(response), []

    def create(host, port, *, timeout):
        destinations.append((host, port, timeout))
        return conn

    monkeypatch.setattr(offline.http.client, "HTTPConnection", create)
    return conn, destinations


def test_suggestion_uses_only_fixed_loopback_request_ignoring_proxies(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://example.invalid:1234")
    monkeypatch.setenv("ALL_PROXY", "http://example.invalid:1234")
    conn, destinations = connection(monkeypatch, Response(envelope()))
    result = offline.suggest("open settings")
    assert result == {"mode": "suggestion", "experimental": True, "action": "settings", "executed": False}
    assert destinations == [("127.0.0.1", 8089, 20)]
    method, path, body, headers = conn.requests[0]
    assert (method, path) == ("POST", "/v1/chat/completions")
    assert body["model"] == "pocket-offline" and body["max_tokens"] == 40
    assert body["stream"] is False and body["temperature"] == 0
    schema = body["response_format"]["json_schema"]["schema"]
    assert schema["additionalProperties"] is False and schema["required"] == ["action"]
    assert set(schema["properties"]["action"]["enum"]) == {
        "task_manager", "settings", "run_dialog", "terminal", "abstain"}
    assert "tools" not in body
    assert headers["Content-Type"] == "application/json"
    assert conn.closed and conn.response.read_limits == [16385]


@pytest.mark.parametrize("response", [
    Response(envelope(), status=302), Response(b"x" * 16385), Response(b"{"),
    Response(envelope('{"action":"settings","action":"terminal"}')),
    Response(b'{"choices":[],"choices":[]}'),
    Response(json.dumps({"choices": [{"message": {"content": '{"action":"settings"}'},
                                          "finish_reason": "length"}]}).encode()),
    Response(json.dumps({"choices": [{"message": {"content": '{"action":"settings"}',
                                                   "tool_calls": [{"name": "run"}]},
                                          "finish_reason": "stop"}]}).encode()),
])
def test_bad_http_or_model_response_fails_closed_without_retry(monkeypatch, response):
    conn, destinations = connection(monkeypatch, response)
    with pytest.raises(offline.OfflineError):
        offline.suggest("open settings")
    assert len(destinations) == len(conn.requests) == 1 and conn.closed


def test_suggestion_transport_failure_closes_connection_and_sanitizes_error(monkeypatch):
    conn, _ = connection(monkeypatch, Response(envelope()))

    def fail(*args):
        raise OSError("secret path /private/key")

    monkeypatch.setattr(conn, "request", fail)
    with pytest.raises(offline.OfflineError) as caught:
        offline.suggest("open settings")
    assert "secret" not in str(caught.value) and "/private" not in str(caught.value)
    assert conn.closed


@pytest.mark.parametrize("text", ["", "x" * 501, "open\x00terminal", "\ud800", None])
def test_invalid_prompt_cannot_start_http(monkeypatch, text):
    monkeypatch.setattr(offline.http.client, "HTTPConnection", lambda *a, **k: pytest.fail("HTTP started"))
    with pytest.raises(offline.OfflineError):
        offline.suggest(text)


def test_planner_cli_does_not_load_controller_or_model(monkeypatch, capsys):
    from wireless_kvm import offline as cli
    monkeypatch.setattr(offline, "suggest", lambda _: pytest.fail("model started"))
    assert cli.main(["open settings"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result == {"mode": "exact", "action": "settings", "executed": False,
                      "handoff": offline.workflow_request("settings")}


def test_suggestion_cli_never_executes(monkeypatch, capsys):
    from wireless_kvm import offline as cli
    monkeypatch.setattr(offline, "suggest", lambda _: {
        "mode": "suggestion", "action": "settings", "experimental": True, "executed": False})
    assert cli.main(["--suggest", "open settings"]) == 0
    assert json.loads(capsys.readouterr().out)["executed"] is False


def test_suggest_and_execute_are_mutually_exclusive():
    from wireless_kvm import offline as cli
    with pytest.raises(SystemExit):
        cli.main(["--suggest", "--execute", "settings"])


@pytest.mark.parametrize("task,expected", [
    ("settings", "exclusive_controller_unavailable"),
    ("do not open settings", "unknown_exact_command"),
    ("terminal and settings", "unknown_exact_command"),
])
def test_execute_fails_before_controller_configuration_import(monkeypatch, capsys, task, expected):
    import builtins
    from wireless_kvm import offline as cli
    original = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name in {"wireless_kvm.remote", "agent_kit.mcp_server", "agent_kit.agentic_server",
                    "agent_kit.wireless_client", "agent_kit.jev", "agent_kit.grounding_client",
                    "agent_kit.retrieval"}:
            pytest.fail("offline execution imported controller/provider configuration")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded)
    monkeypatch.setattr(offline, "suggest", lambda _: pytest.fail("execution started a model"))
    assert cli.main(["--execute", task]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result["code"] == expected and result["executed"] is False
    assert "handoff" not in result


def test_unknown_cli_command_abstains_without_echoing_input(capsys):
    from wireless_kvm import offline as cli
    assert cli.main(["private confidential task"]) == 2
    output = capsys.readouterr().out
    assert "private" not in output and "confidential" not in output
    assert json.loads(output)["action"] == "abstain"


def test_model_failure_cli_returns_only_sanitized_code(monkeypatch, capsys):
    from wireless_kvm import offline as cli

    def fail(_):
        raise offline.OfflineError("model_unavailable")

    monkeypatch.setattr(offline, "suggest", fail)
    assert cli.main(["--suggest", "open settings"]) == 2
    assert json.loads(capsys.readouterr().out) == {
        "ok": False, "code": "model_unavailable", "executed": False}
