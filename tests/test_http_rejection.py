"""Unread rejected POST bodies must never become requests or erase the denial response."""
import http.client
import socket
import threading
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from types import SimpleNamespace

import pytest

import kvm.server as server_module
from kvm.server import Handler


@contextmanager
def rejection_server():
    observed = SimpleNamespace(paths=[], parsed=0, errors=[], finished=threading.Event())

    class SyntheticHandler(Handler):
        def do_GET(self):
            observed.paths.append(self.path)
            return super().do_GET()

        def _read_json(self):
            observed.parsed += 1
            return super()._read_json()

        def _agent_body(self):
            observed.parsed += 1
            return super()._agent_body()

        def log_message(self, *args):
            pass

        def finish(self):
            try:
                super().finish()
            finally:
                observed.finished.set()

    class SyntheticServer(ThreadingHTTPServer):
        def handle_error(self, *args):
            observed.errors.append('handler error')

    server = SyntheticServer(('127.0.0.1', 0), SyntheticHandler)
    port = server.server_port
    SyntheticHandler.app = SimpleNamespace(
        token='synthetic-page-token', hosts=lambda: {f'127.0.0.1:{port}'},
        origins=lambda: {f'http://127.0.0.1:{port}'},
        agent=SimpleNamespace(token_ok=lambda value: value == 'synthetic-agent-token', touch=lambda: None))
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
    thread.start()
    try:
        yield port, observed
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)


def request_head(port, path, size, extra=''):
    return (f'POST {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n'
            f'Content-Length: {size}\r\n{extra}\r\n').encode()


def embedded_request(port):
    return (f'GET /api/hello HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n'
            'Connection: close\r\n\r\n').encode()


def read_until_closed(sock):
    data = bytearray()
    while True:
        chunk = sock.recv(65536)
        if not chunk:
            return bytes(data)
        data.extend(chunk)


@pytest.mark.parametrize('path,extra,status', [
    ('/api/config', '', 403),
    ('/api/config', 'X-KVM-Token: synthetic-page-token\r\nOrigin: http://invalid.example\r\n', 403),
    ('/api/agent/v1/wait', '', 401),
    ('/api/agent/v1/wait', 'Authorization: Bearer synthetic-agent-token\r\nOrigin: http://invalid.example\r\n', 403),
])
def test_denied_post_body_is_not_executed_as_a_pipelined_request(path, extra, status):
    with rejection_server() as (port, observed):
        body = embedded_request(port)
        with socket.create_connection(('127.0.0.1', port), timeout=2) as sock:
            sock.sendall(request_head(port, path, len(body), extra) + body)
            sock.shutdown(socket.SHUT_WR)
            raw = read_until_closed(sock)
        assert raw.startswith(f'HTTP/1.1 {status} '.encode())
        assert raw.count(b'HTTP/1.1 ') == 1
        assert observed.paths == []
        assert observed.parsed == 0
        assert observed.errors == []


@pytest.mark.parametrize('connection', ['', 'Connection: close\r\n'])
def test_split_rejected_body_arrives_after_complete_denial_without_reset(connection):
    with rejection_server() as (port, observed):
        body = embedded_request(port)
        with socket.create_connection(('127.0.0.1', port), timeout=2) as sock:
            sock.sendall(request_head(port, '/api/config', len(body), connection))
            response = http.client.HTTPResponse(sock)
            response.begin()
            assert response.status == 403
            assert response.getheader('Connection') == 'close'
            assert response.read()
            # The server must still accept/discard incoming bytes after sending its denial.
            sock.sendall(body)
            sock.shutdown(socket.SHUT_WR)
            assert read_until_closed(sock) == b''
        assert observed.paths == []
        assert observed.parsed == 0
        assert observed.errors == []


def test_wrong_host_denial_does_not_execute_its_body():
    with rejection_server() as (port, observed):
        body = embedded_request(port)
        head = request_head(port, '/api/config', len(body)).replace(
            f'Host: 127.0.0.1:{port}'.encode(), b'Host: invalid.example')
        with socket.create_connection(('127.0.0.1', port), timeout=2) as sock:
            sock.sendall(head + body)
            sock.shutdown(socket.SHUT_WR)
            raw = read_until_closed(sock)
        assert raw.startswith(b'HTTP/1.1 421 ')
        assert raw.count(b'HTTP/1.1 ') == 1
        assert observed.paths == []
        assert observed.parsed == 0


@pytest.mark.parametrize('path,credentials', [
    ('/api/unknown', 'X-KVM-Token: synthetic-page-token\r\n'),
    ('/api/agent/v1/unknown', 'Authorization: Bearer synthetic-agent-token\r\n'),
])
def test_consumed_post_retains_keepalive_and_next_rejection_resets_body_state(path, credentials):
    with rejection_server() as (port, observed):
        extra = credentials + f'Origin: http://127.0.0.1:{port}\r\n'
        with socket.create_connection(('127.0.0.1', port), timeout=2) as sock:
            sock.sendall(request_head(port, path, 2, extra) + b'{}')
            response = http.client.HTTPResponse(sock)
            response.begin()
            assert response.status == 404
            assert response.getheader('Connection') != 'close'
            response.read()
            body = embedded_request(port)
            sock.sendall(request_head(port, '/api/config', len(body)) + body)
            sock.shutdown(socket.SHUT_WR)
            raw = read_until_closed(sock)
        assert raw.startswith(b'HTTP/1.1 403 ')
        assert raw.count(b'HTTP/1.1 ') == 1
        assert observed.paths == []
        assert observed.parsed == 1
        assert observed.errors == []


def test_missing_oversized_rejected_body_does_not_hold_handler_open():
    with rejection_server() as (port, observed):
        with socket.create_connection(('127.0.0.1', port), timeout=2) as sock:
            sock.sendall(request_head(port, '/api/config', 10**12))
            response = http.client.HTTPResponse(sock)
            response.begin()
            assert response.status == 403
            response.read()
            assert observed.finished.wait(.75), 'incomplete rejected body kept a server thread alive'
        assert observed.parsed == 0
        assert observed.errors == []


@pytest.mark.parametrize('path,credentials', [
    ('/api/unknown', 'X-KVM-Token: synthetic-page-token\r\n'),
    ('/api/agent/v1/unknown', 'Authorization: Bearer synthetic-agent-token\r\n'),
])
@pytest.mark.parametrize('length', ['invalid', '-1', '1000000000000'])
def test_invalid_body_length_closes_without_parsing_trailing_request(path, credentials, length):
    with rejection_server() as (port, observed):
        extra = credentials + f'Origin: http://127.0.0.1:{port}\r\n'
        with socket.create_connection(('127.0.0.1', port), timeout=2) as sock:
            sock.sendall(request_head(port, path, length, extra) + embedded_request(port))
            sock.shutdown(socket.SHUT_WR)
            raw = read_until_closed(sock)
        assert raw.startswith(b'HTTP/1.1 400 ')
        assert raw.count(b'HTTP/1.1 ') == 1
        assert observed.paths == []
        assert observed.errors == []


@pytest.mark.parametrize('per_read_seconds', [0, .11])
def test_rejection_discard_has_total_byte_and_time_bounds_and_half_closes_first(monkeypatch, per_read_seconds):
    state = SimpleNamespace(now=0.0, sizes=[], timeouts=[], events=[])
    handler = Handler.__new__(Handler)
    handler.wfile = SimpleNamespace(flush=lambda: state.events.append('flush'))
    handler.connection = SimpleNamespace(
        shutdown=lambda direction: state.events.append(('shutdown', direction)),
        settimeout=lambda timeout: state.timeouts.append(timeout))

    def read1(size):
        assert state.events == ['flush', ('shutdown', socket.SHUT_WR)]
        state.sizes.append(size)
        state.now += per_read_seconds
        return b'x' * size

    handler.rfile = SimpleNamespace(read1=read1)
    monkeypatch.setattr(server_module, 'time', SimpleNamespace(monotonic=lambda: state.now))
    handler._close_rejected_body()
    assert handler.close_connection is True
    assert max(state.sizes) <= 8192
    assert sum(state.sizes) <= server_module.MAX_BODY
    if per_read_seconds:
        assert len(state.sizes) == 2
        assert state.timeouts == pytest.approx([server_module.REJECT_DRAIN_S,
                                                server_module.REJECT_DRAIN_S - per_read_seconds])
    else:
        assert sum(state.sizes) == server_module.MAX_BODY


@pytest.mark.parametrize('path,credentials', [
    ('/api/unknown', 'X-KVM-Token: synthetic-page-token\r\n'),
    ('/api/agent/v1/unknown', 'Authorization: Bearer synthetic-agent-token\r\n'),
])
@pytest.mark.parametrize('length', [None, 0, 2])
def test_unsupported_transfer_encoding_is_rejected_before_body_is_marked_consumed(path, credentials, length):
    with rejection_server() as (port, observed):
        extra = credentials + f'Origin: http://127.0.0.1:{port}\r\nTransfer-Encoding: chunked\r\n'
        head = request_head(port, path, length, extra)
        if length is None:
            head = head.replace(b'Content-Length: None\r\n', b'')
        with socket.create_connection(('127.0.0.1', port), timeout=2) as sock:
            sock.sendall(head + b'2\r\n{}\r\n0\r\n\r\n')
            sock.shutdown(socket.SHUT_WR)
            response = http.client.HTTPResponse(sock)
            response.begin()
            assert response.status == 400
            assert response.getheader('Connection') == 'close'
            assert b'Transfer-Encoding' in response.read()
            assert read_until_closed(sock) == b''
        assert observed.paths == []
        assert observed.errors == []
