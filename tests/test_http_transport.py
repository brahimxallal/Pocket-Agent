"""Authenticated MCP HTTP tests: loopback sockets and synthetic token files."""

import copy
import http.client
import importlib
import json
import socket
import threading
import time
from contextlib import contextmanager

import pytest


TOKEN = "synthetic-http-token-for-loopback-tests-only"
VERSION = "2026-07-28"
PREFIX = "io.modelcontextprotocol/"


class FakeMcp:
    def __init__(self):
        self.calls = []

    def handle(self, message):
        self.calls.append(copy.deepcopy(message))
        if "id" not in message:
            return None
        return {"jsonrpc": "2.0", "id": message["id"], "result": {"synthetic": True}}


def modern(method="tools/list", request_id=1, **params):
    return {"jsonrpc": "2.0", "id": request_id, "method": method,
            "params": dict(params, _meta={PREFIX + "protocolVersion": VERSION,
                                        PREFIX + "clientCapabilities": {}})}


@contextmanager
def running(tmp_path, server=None, **options):
    module = importlib.import_module("agent_kit.http_transport")
    token_file = tmp_path / "synthetic-token.txt"
    token_file.write_text(TOKEN + "\n", encoding="ascii")
    server = server or FakeMcp()
    with module.create_http_server(server, port=0, token=token_file, **options) as listener:
        thread = threading.Thread(target=listener.serve_forever, kwargs={"poll_interval": 0.01})
        thread.start()
        try:
            yield listener, server
        finally:
            listener.shutdown()
            thread.join(timeout=3)
            assert not thread.is_alive()


def request(listener, message=None, *, body=None, headers=None, method="POST", path="/mcp"):
    connection = http.client.HTTPConnection("127.0.0.1", listener.server_port, timeout=3)
    default_headers = {"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"}
    if headers:
        default_headers.update(headers)
    if body is None:
        body = json.dumps(modern() if message is None else message).encode()
    try:
        connection.request(method, path, body, default_headers)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


def test_default_bind_is_ipv4_loopback_and_single_dispatch_is_unchanged(tmp_path):
    message = modern()
    with running(tmp_path) as (listener, server):
        assert listener.server_address[0] == "127.0.0.1"
        status, headers, body = request(listener, message)
    assert status == 200
    assert headers["Content-Type"] == "application/json"
    assert headers["MCP-Protocol-Version"] == VERSION
    assert json.loads(body) == {"jsonrpc": "2.0", "id": 1, "result": {"synthetic": True}}
    assert server.calls == [message]


@pytest.mark.parametrize("authorization", ["", "Bearer wrong", "Basic synthetic", "Bearer", TOKEN])
def test_missing_or_incorrect_bearer_is_refused_before_dispatch(tmp_path, authorization):
    with running(tmp_path) as (listener, server):
        status, headers, _ = request(listener, headers={"Authorization": authorization})
    assert status == 401 and headers["WWW-Authenticate"] == "Bearer" and server.calls == []


def test_bearer_comparison_uses_compare_digest(tmp_path, monkeypatch):
    module = importlib.import_module("agent_kit.http_transport")
    original = module.hmac.compare_digest
    comparisons = []

    def compare(left, right):
        comparisons.append(1)
        return original(left, right)

    monkeypatch.setattr(module.hmac, "compare_digest", compare)
    with running(tmp_path) as (listener, _):
        assert request(listener)[0] == 200
        assert request(listener, headers={"Authorization": "Bearer wrong"})[0] == 401
    assert comparisons == [1, 1]


@pytest.mark.parametrize("host", ["attacker.invalid", "127.0.0.1", "127.0.0.1:1",
                                  "user@127.0.0.1", "127.0.0.1.attacker.invalid:8767"])
def test_host_allowlist_refuses_rebinding_or_wrong_port(tmp_path, host):
    with running(tmp_path) as (listener, server):
        assert request(listener, headers={"Host": host})[0] == 403
    assert server.calls == []


def test_loopback_hostname_alias_is_allowed_on_bound_port(tmp_path):
    with running(tmp_path) as (listener, _):
        assert request(listener, headers={"Host": "localhost:" + str(listener.server_port)})[0] == 200


@pytest.mark.parametrize("origin", ["null", "https://attacker.invalid", "http://localhost",
                                    "http://user@localhost", "http://127.0.0.1.attacker.invalid"])
def test_origin_allowlist_refuses_foreign_or_malformed_origins(tmp_path, origin):
    with running(tmp_path) as (listener, server):
        assert request(listener, headers={"Origin": origin})[0] == 403
    assert server.calls == []


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_absent_or_matching_origin_is_allowed(tmp_path, scheme):
    with running(tmp_path) as (listener, _):
        origin = scheme + "://127.0.0.1:" + str(listener.server_port)
        assert request(listener, headers={"Origin": origin})[0] == 200


def test_notification_returns_204_and_no_json_or_replay(tmp_path):
    notification = {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}}
    with running(tmp_path) as (listener, server):
        status, headers, body = request(listener, notification)
    assert status == 204 and body == b"" and headers["Content-Length"] == "0"
    assert server.calls == [notification]


@pytest.mark.parametrize("method,path,status", [("GET", "/mcp", 405), ("PUT", "/mcp", 405),
                                               ("POST", "/", 404), ("POST", "/mcp?x=1", 404)])
def test_only_post_mcp_is_exposed(tmp_path, method, path, status):
    with running(tmp_path) as (listener, server):
        assert request(listener, method=method, path=path)[0] == status
    assert server.calls == []


@pytest.mark.parametrize("body", [b"{", b"[]", b"null", b'"string"', b"\xff", b'{"id":NaN}'])
def test_body_must_be_one_json_object(tmp_path, body):
    with running(tmp_path) as (listener, server):
        assert request(listener, body=body)[0] == 400
    assert server.calls == []


@pytest.mark.parametrize("headers,status", [
    ({"Content-Type": "text/plain"}, 415),
    ({"Content-Length": "-1"}, 400),
    ({"Content-Length": "not-an-integer"}, 400),
    ({"Content-Length": "999999999"}, 413),
    ({"Transfer-Encoding": "chunked"}, 400),
])
def test_body_framing_and_size_are_checked_before_dispatch(tmp_path, headers, status):
    with running(tmp_path) as (listener, server):
        assert request(listener, headers=headers)[0] == status
    assert server.calls == []


def test_missing_content_length_is_refused_without_reading_body(tmp_path):
    with running(tmp_path) as (listener, server):
        connection = http.client.HTTPConnection("127.0.0.1", listener.server_port, timeout=3)
        try:
            connection.putrequest("POST", "/mcp")
            connection.putheader("Authorization", "Bearer " + TOKEN)
            connection.putheader("Content-Type", "application/json")
            connection.endheaders()
            response = connection.getresponse()
            assert response.status == 411
            response.read()
        finally:
            connection.close()
    assert server.calls == []


@pytest.mark.parametrize("disconnect,status", [(False, 408), (True, 400)])
def test_stalled_or_incomplete_body_never_dispatches(tmp_path, monkeypatch, disconnect, status):
    module = importlib.import_module("agent_kit.http_transport")
    monkeypatch.setattr(module, "REQUEST_TIMEOUT", 0.05)
    with running(tmp_path) as (listener, server):
        connection = http.client.HTTPConnection("127.0.0.1", listener.server_port, timeout=3)
        try:
            connection.request("POST", "/mcp", b"", {
                "Authorization": "Bearer " + TOKEN, "Content-Type": "application/json",
                "Content-Length": "10"})
            if disconnect:
                connection.sock.shutdown(socket.SHUT_WR)
            response = connection.getresponse()
            assert response.status == status
            response.read()
        finally:
            connection.close()
    assert server.calls == []


@pytest.mark.parametrize("header", ["Host", "Origin", "Authorization", "Content-Length"])
def test_duplicate_security_or_framing_headers_are_refused(tmp_path, header):
    with running(tmp_path) as (listener, server):
        connection = http.client.HTTPConnection("127.0.0.1", listener.server_port, timeout=3)
        body = json.dumps(modern()).encode()
        values = {"Host": "127.0.0.1:" + str(listener.server_port),
                  "Origin": "http://127.0.0.1:" + str(listener.server_port),
                  "Authorization": "Bearer " + TOKEN, "Content-Length": str(len(body)),
                  "Content-Type": "application/json"}
        try:
            connection.putrequest("POST", "/mcp", skip_host=True)
            for name, value in values.items():
                connection.putheader(name, value)
                if name == header:
                    connection.putheader(name, value)
            connection.endheaders(body)
            response = connection.getresponse()
            assert response.status in (400, 401, 403)
            response.read()
        finally:
            connection.close()
    assert server.calls == []


@pytest.mark.parametrize("ending", ["eof", "size", "deadline", "read_error", "shutdown_error"])
def test_early_refusal_flushes_and_half_closes_before_bounded_drain(monkeypatch, ending):
    module = importlib.import_module("agent_kit.http_transport")
    events = []
    reads, timeouts = [], []
    clock = [10.0]

    class Connection:
        def shutdown(self, how):
            assert how == socket.SHUT_WR
            events.append("shutdown_write")
            if ending == "shutdown_error":
                raise OSError("synthetic disconnected peer")

        def settimeout(self, timeout):
            assert 0 < timeout <= 0.5
            timeouts.append(timeout)

    class Reader:
        def read1(self, size):
            assert events[:3] == ["response", "flush", "shutdown_write"]
            assert 0 < size <= 64 * 1024
            reads.append(size)
            if ending == "read_error":
                raise OSError("synthetic disconnected peer")
            if ending == "deadline":
                clock[0] += 0.2
            if ending == "eof" and len(reads) > 1:
                return b""
            return b"x" * size

    class Writer:
        def flush(self):
            events.append("flush")

    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    handler = module._Handler.__new__(module._Handler)
    handler.connection, handler.rfile, handler.wfile = Connection(), Reader(), Writer()
    handler._body_read = False
    handler._respond = lambda *args: events.append("response")
    handler._refuse(403, "Synthetic refusal")
    assert events == ["response", "flush", "shutdown_write"]
    if ending == "size":
        assert sum(reads) == 64 * 1024
    elif ending == "deadline":
        assert len(reads) == 3 and timeouts[-1] < timeouts[0]
    elif ending == "eof":
        assert len(reads) == 2
    elif ending == "read_error":
        assert len(reads) == 1
    else:
        assert reads == []


def test_refusal_after_body_read_does_not_linger():
    module = importlib.import_module("agent_kit.http_transport")
    handler = module._Handler.__new__(module._Handler)
    handler._body_read = True
    events = []
    handler._respond = lambda *args: events.append("response")
    # No connection or streams: an attempted post-body drain would fail.
    handler._refuse(400, "Synthetic already-read failure")
    assert events == ["response"]


@pytest.mark.parametrize("refusal,status", [("host", 403), ("authorization", 401)])
def test_early_refusal_delivers_response_before_draining_late_body(tmp_path, refusal, status):
    body = b"synthetic-body-" * 2048
    with running(tmp_path) as (listener, server):
        with socket.create_connection(("127.0.0.1", listener.server_port), timeout=3) as peer:
            host = "attacker.invalid" if refusal == "host" else "127.0.0.1:" + str(listener.server_port)
            headers = ["POST /mcp HTTP/1.1", "Host: " + host, "Authorization: Bearer " + TOKEN]
            if refusal == "authorization":
                headers.append("Authorization: Bearer " + TOKEN)
            headers += ["Content-Type: application/json", "Content-Length: " + str(len(body))]
            peer.sendall(("\r\n".join(headers) + "\r\n\r\n").encode("ascii"))
            with peer.makefile("rb") as incoming:
                # The server must decide and send a refusal before it reads an
                # unauthenticated body. The client sends it only after headers.
                response_head = []
                while True:
                    line = incoming.readline()
                    assert line
                    response_head.append(line)
                    if line == b"\r\n":
                        break
                assert response_head[0].startswith(("HTTP/1.1 " + str(status)).encode("ascii"))
                peer.sendall(body)
                peer.shutdown(socket.SHUT_WR)
                remaining = incoming.read()
            length = next(int(line.split(b":", 1)[1]) for line in response_head
                          if line.lower().startswith(b"content-length:"))
            assert len(remaining) == length
            assert "error" in json.loads(remaining)
    assert server.calls == []


@pytest.mark.parametrize("value", ["", "too-short", "x" * 31, "\u00e9" * 40, "x" * 32 + "\nembedded"])
def test_empty_short_or_invalid_token_file_is_refused_before_binding(tmp_path, value):
    module = importlib.import_module("agent_kit.http_transport")
    token_file = tmp_path / "synthetic-invalid-token.txt"
    token_file.write_text(value, encoding="utf-8")
    with pytest.raises(ValueError, match="token"):
        module.create_http_server(FakeMcp(), port=0, token=token_file)


def test_missing_token_file_error_does_not_echo_path(tmp_path):
    module = importlib.import_module("agent_kit.http_transport")
    with pytest.raises(ValueError) as error:
        module.create_http_server(FakeMcp(), port=0, token=tmp_path / "synthetic-private-path")
    assert "synthetic-private-path" not in str(error.value)


def test_mutating_handler_failure_is_not_retried_and_does_not_log_payload(tmp_path, capsys, caplog):
    class Failing(FakeMcp):
        def handle(self, message):
            self.calls.append(message)
            raise RuntimeError("synthetic-private-payload")

    server = Failing()
    with running(tmp_path, server) as (listener, _):
        status, _, body = request(listener, modern("tools/call", name="act", arguments={}))
    assert status == 500 and len(server.calls) == 1
    captured = capsys.readouterr()
    assert "synthetic-private-payload" not in body.decode() + captured.out + captured.err + caplog.text
    assert TOKEN not in captured.out + captured.err + caplog.text


def test_requests_are_threaded_without_serializing_the_handler(tmp_path):
    started, finish = threading.Event(), threading.Event()

    class Concurrent(FakeMcp):
        def handle(self, message):
            if message["id"] == "slow":
                started.set()
                assert finish.wait(3)
            return super().handle(message)

    responses = []
    with running(tmp_path, Concurrent()) as (listener, server):
        thread = threading.Thread(target=lambda: responses.append(request(listener, modern(request_id="slow"))))
        thread.start()
        try:
            assert started.wait(2)
            assert request(listener, modern(request_id="fast"))[0] == 200
            assert not finish.is_set()
        finally:
            finish.set()
            thread.join(timeout=3)
        assert responses[0][0] == 200
    assert sorted(message["id"] for message in server.calls) == ["fast", "slow"]


def test_real_handler_preserves_2026_metadata_and_rejects_missing_metadata(tmp_path):
    from agent_kit.mcp_server import McpServer

    class StatusOnlyClient:
        def status(self):
            return {"agent": {"control_epoch": "synthetic-epoch"}}

    with running(tmp_path, McpServer(StatusOnlyClient())) as (listener, _):
        status, _, body = request(listener, modern("tools/call", name="status", arguments={}))
        invalid = json.loads(request(listener, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})[2])
    result = json.loads(body)["result"]
    assert status == 200 and result["resultType"] == "complete"
    assert PREFIX + "serverInfo" in result["_meta"]
    assert result["structuredContent"]["agent"]["control_epoch"] == "synthetic-epoch"
    assert invalid["error"]["code"] == -32602


def test_serve_is_foreground_and_closes_on_ctrl_c(tmp_path, monkeypatch):
    module = importlib.import_module("agent_kit.http_transport")
    events = []

    class Listener:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            events.append("closed")

        def serve_forever(self):
            events.append("serving")
            raise KeyboardInterrupt

    def factory(server, *, bind, port, token):
        assert bind == "127.0.0.1" and port == 8767 and token == tmp_path / "unused"
        return Listener()

    monkeypatch.setattr(module, "create_http_server", factory)
    module.serve(FakeMcp(), port=8767, token=tmp_path / "unused")
    assert events == ["serving", "closed"]


def test_cli_uses_injected_server_and_foreground_listener_only(tmp_path, monkeypatch):
    module = importlib.import_module("agent_kit.http_transport")
    server = FakeMcp()
    events = []

    class Listener:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            events.append("closed")

        def serve_forever(self):
            assert self.mcp_server is server
            events.append("served")

    monkeypatch.setattr(module, "create_http_server", lambda *args, **kwargs: Listener())
    assert module.main(["--http-token-file", str(tmp_path / "unused")], server=server) == 0
    assert events == ["served", "closed"]


@pytest.mark.parametrize("port", [-1, 65536, True, "8767"])
def test_invalid_ports_are_rejected_before_binding(tmp_path, port):
    module = importlib.import_module("agent_kit.http_transport")
    token_file = tmp_path / "synthetic-token.txt"
    token_file.write_text(TOKEN, encoding="ascii")
    with pytest.raises(ValueError, match="port"):
        module.create_http_server(FakeMcp(), port=port, token=token_file)


def test_extra_host_is_allowed_only_on_the_listening_port(tmp_path):
    with running(tmp_path, allow_hosts=["100.64.0.10"]) as (listener, server):
        port = str(listener.server_port)
        assert listener.server_address[0] == "127.0.0.1"
        assert request(listener, headers={"Host": "100.64.0.10:" + port})[0] == 200
        assert request(listener, headers={"Host": "127.0.0.1:" + port})[0] == 200
        assert request(listener, headers={"Host": "100.64.0.10:1"})[0] == 403
        assert request(listener, headers={"Host": "100.64.0.10"})[0] == 403
        assert request(listener, headers={"Host": "100.64.0.11:" + port})[0] == 403
    assert len(server.calls) == 2


def test_extra_host_also_extends_the_origin_allowlist_exactly(tmp_path):
    with running(tmp_path, allow_hosts=["100.64.0.10"]) as (listener, server):
        port = str(listener.server_port)
        assert request(listener, headers={"Origin": "http://100.64.0.10:" + port})[0] == 200
        assert request(listener, headers={"Origin": "https://100.64.0.10:" + port})[0] == 200
        assert request(listener, headers={"Origin": "http://100.64.0.10"})[0] == 403
        assert request(listener, headers={"Origin": "http://100.64.0.10.attacker.invalid:" + port})[0] == 403
    assert len(server.calls) == 2


def test_extra_dns_name_is_matched_case_insensitively(tmp_path):
    with running(tmp_path, allow_hosts=["Pocket-Phone.Example.ts.net"]) as (listener, _):
        port = str(listener.server_port)
        assert request(listener, headers={"Host": "pocket-phone.example.ts.net:" + port})[0] == 200
        assert request(listener, headers={"Host": "POCKET-PHONE.example.ts.net:" + port})[0] == 200
        assert request(listener, headers={"Host": "phone.example.ts.net:" + port})[0] == 403


def test_extra_ipv6_literal_is_bracketed_in_the_authority(tmp_path):
    with running(tmp_path, allow_hosts=["fd7a:115c:a1e0::1"]) as (listener, _):
        port = str(listener.server_port)
        assert request(listener, headers={"Host": "[fd7a:115c:a1e0::1]:" + port})[0] == 200
        assert request(listener, headers={"Host": "fd7a:115c:a1e0::1:" + port})[0] == 403


@pytest.mark.parametrize("value", [
    "", " ", "*", "*.example.ts.net", "0.0.0.0", "::", "100.64.0.10:8767", "http://100.64.0.10",
    "host/path", "user@host", "a b", "exa_mple", "-bad.example", "bad-.example", "a..b", ".example",
    "example.", "[fd7a::1]", "fe80::1%eth0", "x" * 64, ".".join(["a" * 60] * 5), "hôte", 7, None])
def test_invalid_extra_host_is_refused_before_binding(tmp_path, monkeypatch, value):
    module = importlib.import_module("agent_kit.http_transport")
    token_file = tmp_path / "synthetic-token.txt"
    token_file.write_text(TOKEN, encoding="ascii")

    def no_bind(*args, **kwargs):
        raise AssertionError("listener created before the extra host was validated")

    monkeypatch.setattr(module, "_HttpServer", no_bind)
    with pytest.raises(ValueError, match="allow-host"):
        module.create_http_server(FakeMcp(), port=0, token=token_file, allow_hosts=[value])


@pytest.mark.parametrize("value", ["100.64.0.10", ["h%d.example" % index for index in range(9)]])
def test_extra_hosts_must_be_a_short_list(tmp_path, value):
    module = importlib.import_module("agent_kit.http_transport")
    token_file = tmp_path / "synthetic-token.txt"
    token_file.write_text(TOKEN, encoding="ascii")
    with pytest.raises(ValueError, match="allow-host"):
        module.create_http_server(FakeMcp(), port=0, token=token_file, allow_hosts=value)


def test_cli_passes_repeated_allow_host_and_keeps_the_default_empty(tmp_path, monkeypatch):
    module = importlib.import_module("agent_kit.http_transport")
    seen = []

    class Listener:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def serve_forever(self):
            pass

    def factory(server, **kwargs):
        seen.append(kwargs)
        return Listener()

    monkeypatch.setattr(module, "create_http_server", factory)
    token = str(tmp_path / "unused")
    assert module.main(["--http-token-file", token], server=FakeMcp()) == 0
    assert module.main(["--http-token-file", token, "--allow-host", "100.64.0.10",
                        "--allow-host", "phone.example.ts.net"], server=FakeMcp()) == 0
    assert seen[0]["allow_hosts"] == []
    assert seen[1]["allow_hosts"] == ["100.64.0.10", "phone.example.ts.net"]
    assert seen[1]["bind"] == "127.0.0.1"
