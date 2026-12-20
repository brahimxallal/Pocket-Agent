import asyncio
import io
import json
import os
import sys
import threading
from unittest import mock

import pytest

from agent_kit.kvm_client import LocalKVMClient, LocalKVMError, Screenshot
from agent_kit.mcp_server import McpServer, serve
from test_agent_kit import StubTestCase, TOKEN, fake_browser_use


@pytest.mark.parametrize('url', [
    'http://example.com', 'http://192.168.1.1', 'http://127.0.0.1@evil.test',
    'http://user:password@localhost', 'http://localhost/path',
    'http://localhost?query=1', 'http://localhost#fragment', 'http://127.1',
])
def test_client_rejects_nonlocal_or_ambiguous_urls(url):
    with pytest.raises(ValueError):
        LocalKVMClient(url, token='synthetic')


@pytest.mark.parametrize('url', ['http://127.0.0.1:8766', 'http://127.12.1.9', 'http://[::1]', 'http://localhost'])
def test_loopback_urls_allowed(url):
    assert LocalKVMClient(url, token='synthetic').base_url == url.replace('localhost', '127.0.0.1')


def test_error_description_preserves_uncertain_outcome():
    error = LocalKVMError('timeout', 'no acknowledgement', 504, {
        'ticket': 12, 'status': 'pending', 'outcome_known': False,
        'retryable': False, 'request_id': 'req-one',
    })
    description = error.describe()
    for value in ('12', 'pending', 'outcome_known=false', 'retryable=false', 'req-one'):
        assert value in description
    assert 'retrying' not in description


class ClientSafetyTests(StubTestCase):
    def test_action_context_transmitted(self):
        self.client.click(1, 2, control_epoch="epoch-7", observation_id='obs-one', request_id='req-one')
        assert self.last()['body']['control_epoch'] == 'epoch-7'
        assert self.last()['body']['observation_id'] == 'obs-one'
        assert self.last()['body']['request_id'] == 'req-one'

    def test_request_lookup_retains_failed_result(self):
        body = {'ok': False, 'request_id': 'req-one', 'outcome_known': False, 'status': 'pending'}
        self.state.fail_next = (409, body)
        assert self.client.request_status('req-one') == body

    def test_screenshot_observation_headers_and_query(self):
        shot = self.client.screenshot(roi=(10, 20, 300, 100), fresh=True)
        assert shot.observation_id == shot.image_id == 'stub-observation'
        assert shot.control_epoch == 'stub-epoch'
        assert shot.source_generation == 'stub-source-generation'
        assert shot.freshness == 'fresh'
        assert shot.source_age_ms == 12.0
        assert shot.roi == (0, 0, 1920, 1080)
        assert self.last()['query']['roi'] == '10,20,300,100'
        assert self.last()['query']['fresh'] == '1'

    def test_transport_timeout_reports_request_identity_and_uncertainty(self):
        with mock.patch.object(self.client, '_json', side_effect=LocalKVMError('timeout', 'synthetic')):
            with pytest.raises(LocalKVMError) as error:
                self.client.key('enter', control_epoch='epoch', observation_id='obs', request_id='req')
        assert error.value.body == {'request_id': 'req', 'outcome_known': False, 'retryable': False}

    def test_redirect_is_not_followed(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        class Redirect(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_GET(self):
                self.send_response(302)
                self.send_header('Location', self.server.destination)
                self.end_headers()
        server = ThreadingHTTPServer(('127.0.0.1', 0), Redirect)
        server.destination = self.url + '/api/agent/v1/status'
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with pytest.raises(LocalKVMError):
                LocalKVMClient('http://127.0.0.1:{}'.format(server.server_port), token=TOKEN).status()
            assert self.state.requests == []
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


def test_crop_coordinates_use_captured_geometry():
    shot = Screenshot(b'x', 'image/png', 100, 50, 1000, 500, 1,
                      observation_id='one', control_epoch="epoch-3", source_generation="source-8",
                      crop_x=200, crop_y=100, crop_w=400, crop_h=200)
    assert shot.to_norm(49.5, 24.5) == (0.4, 0.4)
    with pytest.raises(ValueError):
        shot.to_norm(100, 0)


def test_browser_controls_refuse_unsafe_prior_import():
    from agent_kit.browser_use_tools import build_tools
    with mock.patch.dict(sys.modules, {'browser_use': fake_browser_use()}), mock.patch.dict(os.environ, {
        'ANONYMIZED_TELEMETRY': 'true', 'BROWSER_USE_CLOUD_SYNC': 'true',
    }):
        with pytest.raises(RuntimeError, match='already imported'):
            build_tools(client=mock.Mock())


class FakeObservationClient:
    def __init__(self):
        self.events = []
        self.control_epoch = "epoch-4"
        self.counter = 0
    def status(self):
        self.events.append('status')
        return {'agent': {'control_epoch': self.control_epoch}}
    def screenshot(self, **kwargs):
        self.events.append('screenshot')
        self.counter += 1
        return Screenshot(b'x', 'image/png', 100, 50, 1000, 500, 1,
            observation_id='obs-{}'.format(self.counter), control_epoch=self.control_epoch,
            source_generation="source-8", crop_x=200, crop_y=100, crop_w=400, crop_h=200,
            freshness='fresh')
    def click(self, x, y, **kwargs):
        self.events.append(('click', x, y, kwargs))
        return {'ok': True, 'ticket': 1, 'status': 'done', 'outcome_known': True}
    def resume(self):
        self.events.append('resume')
        self.control_epoch = 'epoch-resumed'
        return {'ok': True, 'agent': {'paused': False, 'control_epoch': self.control_epoch}}
    def release(self):
        self.events.append('release')
        self.control_epoch = "epoch-released"
        return {'ok': True}


def initialize(server, version='2025-06-18'):
    # These fixtures exercise the retained legacy wire contract explicitly.
    server.protocol_compatibility = True
    reply = server.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
        'protocolVersion': version, 'capabilities': {}, 'clientInfo': {'name': 'test', 'version': '1'},
    }})
    assert 'result' in reply
    server.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'})


def call(server, name, **arguments):
    return server.call_tool({'name': name, 'arguments': arguments})


def test_mcp_requires_lifecycle_and_safe_tools():
    server = McpServer(FakeObservationClient())
    reply = server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
    assert 'error' in reply
    initialize(server)
    result = server.handle({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'})
    names = {tool['name'] for tool in result['result']['tools']}
    assert not names.intersection({'key_down', 'key_up'})
    assert 'resume' in names
    assert {'ticket_status', 'request_status', 'cancel'}.issubset(names)
    duplicate = server.handle({'jsonrpc': '2.0', 'id': 4, 'method': 'initialize'})
    assert 'error' in duplicate


def test_mcp_pins_each_observation_and_requires_explicit_id():
    client = FakeObservationClient()
    server = McpServer(client)
    initialize(server)
    assert call(server, 'screenshot')['isError'] is False
    assert client.events[:2] == ['status', 'screenshot']
    client.control_epoch = "epoch-5"
    call(server, 'screenshot')
    missing = call(server, 'click', x=49.5, y=24.5)
    assert missing['isError'] is True
    result = call(server, 'click', x=49.5, y=24.5, observation_id='obs-1', request_id='r1')
    assert result['isError'] is False
    event = client.events[-1]
    assert event[1:3] == (0.4, 0.4)
    assert event[3]['control_epoch'] == 'epoch-4'
    assert event[3]['observation_id'] == 'obs-1'
    assert result['structuredContent']['ticket'] == 1


def test_mcp_rejects_unknown_and_wrongly_typed_arguments():
    client = FakeObservationClient()
    server = McpServer(client)
    initialize(server)
    call(server, 'screenshot')
    for args in ({'x': '2', 'y': 2}, {'x': 2, 'y': 2, 'surprise': True}, {'x': True, 'y': 2}):
        assert call(server, 'click', observation_id='obs-1', **args)['isError']
    assert not any(isinstance(event, tuple) for event in client.events)


def test_mcp_cancel_releases_and_latches():
    client = FakeObservationClient()
    server = McpServer(client)
    initialize(server)
    call(server, 'screenshot')
    assert not call(server, 'cancel')['isError']
    assert client.events[-1] == 'release'
    assert call(server, 'click', x=1, y=1, observation_id='obs-1')['isError']
    assert call(server, 'resume')['isError']
    assert 'resume' not in client.events


def test_mcp_default_resume_requires_new_observation():
    client = FakeObservationClient()
    server = McpServer(client)
    initialize(server)
    assert not call(server, 'screenshot')['isError']
    assert 'resume' not in client.events
    assert not call(server, 'resume')['isError']
    assert client.events[-1] == 'resume'
    assert call(server, 'click', x=1, y=1, observation_id='obs-1')['isError']
    assert not call(server, 'screenshot')['isError']
    assert not call(server, 'click', x=1, y=1, observation_id='obs-2')['isError']
    assert client.events[-1][3]['control_epoch'] == 'epoch-resumed'


def test_browser_default_image_and_context():
    from agent_kit.browser_use_tools import build_tools
    fake = fake_browser_use()
    client = FakeObservationClient()
    with mock.patch.dict(sys.modules, {'browser_use': fake}), mock.patch.dict(os.environ, {
        'ANONYMIZED_TELEMETRY': 'false', 'BROWSER_USE_CLOUD_SYNC': 'false',
    }):
        tools = build_tools(client=client)
    async def scenario():
        observed = await tools.registry['kvm_observe'][1]()
        assert observed.images[0]['data'] == 'eA=='
        assert 'obs-1' in observed.extracted_content
        missing = await tools.registry['kvm_click'][1](1, 2)
        assert missing.error
        clicked = await tools.registry['kvm_click'][1](1, 2, observation_id='obs-1', request_id='req')
        assert clicked.error is None
        assert client.events[-1][3]['control_epoch'] == 'epoch-4'
        await tools.registry['kvm_cancel'][1]()
        assert client.events[-1] == 'release'
        assert (await tools.registry['kvm_click'][1](1, 2, observation_id='obs-1')).error
        assert (await tools.registry['kvm_resume'][1]()).error
        assert 'resume' not in client.events
    asyncio.run(scenario())


def test_browser_explicit_resume_requires_new_observation():
    from agent_kit.browser_use_tools import build_tools
    client = FakeObservationClient()
    with mock.patch.dict(sys.modules, {'browser_use': fake_browser_use()}), mock.patch.dict(os.environ, {
        'ANONYMIZED_TELEMETRY': 'false', 'BROWSER_USE_CLOUD_SYNC': 'false',
    }):
        tools = build_tools(client=client)
    async def scenario():
        assert 'resume' not in client.events
        assert not (await tools.registry['kvm_observe'][1]()).error
        assert not (await tools.registry['kvm_resume'][1]()).error
        assert client.events[-1] == 'resume'
        assert (await tools.registry['kvm_click'][1](1, 2, observation_id='obs-1')).error
        assert not (await tools.registry['kvm_observe'][1]()).error
        assert not (await tools.registry['kvm_click'][1](1, 2, observation_id='obs-2')).error
        assert client.events[-1][3]['control_epoch'] == 'epoch-resumed'
    asyncio.run(scenario())


@pytest.mark.parametrize('disconnect', [False, True])
def test_mcp_reader_can_cancel_blocked_action_and_eof(disconnect):
    class BlockingClient(FakeObservationClient):
        def __init__(self):
            super().__init__()
            self.started = threading.Event()
            self.released = threading.Event()
        def click(self, x, y, **kwargs):
            self.started.set()
            assert self.released.wait(3), 'reader blocked behind action'
            return super().click(x, y, **kwargs)
        def release(self):
            result = super().release()
            self.released.set()
            return result
    client = BlockingClient()
    server = McpServer(client)
    initialize(server)
    call(server, 'screenshot')
    reader_fd, writer_fd = os.pipe()
    reader, writer = os.fdopen(reader_fd, 'rb'), os.fdopen(writer_fd, 'wb')
    output = io.BytesIO()
    thread = threading.Thread(target=serve, args=(server, reader, output), daemon=True)
    thread.start()
    try:
        writer.write(json.dumps({'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
            'params': {'name': 'click', 'arguments': {'x': 1, 'y': 1, 'observation_id': 'obs-1'}}}).encode() + b'\n')
        writer.flush()
        assert client.started.wait(2)
        if disconnect:
            writer.close()
        else:
            writer.write(json.dumps({'jsonrpc': '2.0', 'method': 'notifications/cancelled',
                'params': {'requestId': 5}}).encode() + b'\n')
            writer.flush()
        assert client.released.wait(2)
        assert server.cancelled.is_set()
        assert call(server, 'click', x=1, y=1, observation_id='obs-1')['isError']
    finally:
        writer.close()
        thread.join(3)
        reader.close()
    assert not thread.is_alive()


def test_mcp_supported_protocols_and_validation():
    from agent_kit.mcp_server import LEGACY_PROTOCOLS, SUPPORTED_PROTOCOLS
    assert SUPPORTED_PROTOCOLS == ('2026-07-28',)
    assert LEGACY_PROTOCOLS == ('2025-06-18', '2025-03-26', '2024-11-05')
    for version in LEGACY_PROTOCOLS:
        server = McpServer(FakeObservationClient())
        initialize(server, version)
        result = call(server, 'screenshot')
        assert ('structuredContent' in result) == (version == '2025-06-18')
        invalid = server.handle({'jsonrpc': '1.0', 'id': 2, 'method': 'ping'})
        assert invalid['error']['code'] == -32600


def test_action_context_does_not_reduce_the_normal_batch_limit():
    client = LocalKVMClient(token='synthetic')
    with mock.patch.object(client, '_json', return_value={'ok': True, 'status': 'done'}) as send:
        client.actions([{'type': 'wait', 'ms': 0}] * 11,
                       control_epoch='epoch', observation_id='obs', request_id='req')
    payload = send.call_args.args[2]
    assert len(payload['actions']) == 11
    assert payload['control_epoch'] == 'epoch'


def test_browser_controls_are_forced_off_before_import():
    from agent_kit.browser_use_tools import enforce_privacy_controls
    with mock.patch.dict(sys.modules, {'browser_use': None}), mock.patch.dict(os.environ, {
        'ANONYMIZED_TELEMETRY': 'true', 'BROWSER_USE_CLOUD_SYNC': 'true',
    }):
        enforce_privacy_controls()
        assert os.environ['ANONYMIZED_TELEMETRY'] == 'false'
        assert os.environ['BROWSER_USE_CLOUD_SYNC'] == 'false'


def test_mcp_does_not_capture_changed_epoch():
    class ChangedEpochClient(FakeObservationClient):
        def screenshot(self, **kwargs):
            self.control_epoch = 'changed'
            return super().screenshot(**kwargs)
    server = McpServer(ChangedEpochClient())
    initialize(server)
    assert call(server, 'screenshot')['isError']
    assert server.observations == {}


def test_mcp_ignores_cancellation_for_a_different_request():
    client = FakeObservationClient()
    server = McpServer(client)
    initialize(server)
    server.handle({'jsonrpc': '2.0', 'method': 'notifications/cancelled', 'params': {'requestId': 'unknown'}})
    assert not server.cancelled.is_set()
    assert 'release' not in client.events


@pytest.mark.parametrize('version', ['2024-11-05', '2025-03-26'])
def test_mcp_receives_bounded_batches_for_older_versions(version):
    server = McpServer(FakeObservationClient())
    initialize(server, version)
    batch = [{'jsonrpc': '2.0', 'id': i, 'method': 'ping'} for i in (10, 11)]
    output = io.BytesIO()
    serve(server, io.BytesIO(json.dumps(batch).encode() + b'\n'), output)
    replies = json.loads(output.getvalue())
    assert [reply['id'] for reply in replies] == [10, 11]
    assert all(reply['result'] == {} for reply in replies)


def test_mcp_rejects_reused_request_ids_and_malformed_messages():
    server = McpServer(FakeObservationClient())
    initialize(server)
    assert server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'ping'})['result'] == {}
    assert server.handle({'jsonrpc': '2.0', 'id': 2, 'method': 'ping'})['error']['code'] == -32600
    assert server.handle({'jsonrpc': '2.0', 'id': 3})['error']['code'] == -32600
    specs = server.handle({'jsonrpc': '2.0', 'id': 4, 'method': 'tools/list'})['result']['tools']
    click = next(tool for tool in specs if tool['name'] == 'click')
    assert 'observation_id' in click['inputSchema']['required']


@pytest.mark.parametrize('disconnect', [False, True])
def test_mcp_cancellation_bypasses_stalled_screenshot_and_action(disconnect):
    class BlockedClient(FakeObservationClient):
        def __init__(self):
            super().__init__()
            self.action_calls = 0
            self.action_started = threading.Event()
            self.read_started = threading.Event()
            self.finish_read = threading.Event()
            self.released = threading.Event()
        def click(self, x, y, **kwargs):
            self.action_calls += 1
            self.action_started.set()
            assert self.released.wait(5), 'cancellation did not reach action'
            return super().click(x, y, **kwargs)
        def screenshot(self, **kwargs):
            if self.counter:
                self.read_started.set()
                assert self.finish_read.wait(5), 'test failed to release read'
            return super().screenshot(**kwargs)
        def release(self):
            result = super().release()
            self.released.set()
            return result
    client = BlockedClient()
    server = McpServer(client)
    initialize(server)
    call(server, 'screenshot')
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, 'rb'), os.fdopen(write_fd, 'wb')
    output = io.BytesIO()
    thread = threading.Thread(target=serve, args=(server, reader, output), daemon=True)
    thread.start()
    def send(message):
        writer.write(json.dumps(message).encode() + b'\n')
        writer.flush()
    try:
        send({'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': {
            'name': 'click', 'arguments': {'x': 1, 'y': 1, 'observation_id': 'obs-1'}}})
        assert client.action_started.wait(2)
        send({'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call', 'params': {'name': 'screenshot'}})
        assert client.read_started.wait(2)
        send({'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call', 'params': {'name': 'status'}})
        send({'jsonrpc': '2.0', 'id': 8, 'method': 'tools/call', 'params': {
            'name': 'click', 'arguments': {'x': 1, 'y': 1, 'observation_id': 'obs-1'}}})
        if disconnect:
            writer.close()
        else:
            send({'jsonrpc': '2.0', 'method': 'notifications/cancelled', 'params': {'requestId': 5}})
        assert client.released.wait(1), 'screenshot blocked cancellation/EOF input'
        assert not client.finish_read.is_set()
        assert server.cancelled.is_set()
    finally:
        client.finish_read.set()
        writer.close()
        thread.join(4)
        reader.close()
    assert not thread.is_alive()
    replies = [json.loads(line) for line in output.getvalue().splitlines()]
    extra_read = next(reply for reply in replies if reply.get('id') == 7)
    assert extra_read['error']['code'] == -32600
    assert 'read' in extra_read['error']['message']
    extra_action = next(reply for reply in replies if reply.get('id') == 8)
    assert extra_action['error']['code'] == -32600
    assert 'action' in extra_action['error']['message']
    assert client.action_calls == 1


@pytest.mark.parametrize('kind', ['read', 'action', 'batch'])
def test_mcp_accepts_next_request_as_soon_as_response_is_published(kind):
    second_started = threading.Event()

    class SequentialClient(FakeObservationClient):
        requests = 0
        def record_request(self):
            self.requests += 1
            if self.requests == 2:
                second_started.set()
        def status(self):
            if kind == 'read':
                self.record_request()
            return super().status()
        def click(self, x, y, **kwargs):
            self.record_request()
            return super().click(x, y, **kwargs)

    class PublishedOutput(io.BytesIO):
        def __init__(self):
            super().__init__()
            self.published = threading.Event()
            self.finish_flush = threading.Event()
        def flush(self):
            if not self.published.is_set():
                # The peer can consume the response before the publishing thread returns.
                self.published.set()
                assert self.finish_flush.wait(5), 'test failed to release response publisher'

    client = SequentialClient()
    server = McpServer(client)
    initialize(server, '2025-03-26' if kind == 'batch' else '2025-06-18')
    if kind != 'read':
        call(server, 'screenshot')
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, 'rb'), os.fdopen(write_fd, 'wb')
    output = PublishedOutput()
    thread = threading.Thread(target=serve, args=(server, reader, output), daemon=True)
    thread.start()

    def send(request_id):
        params = {'name': 'status'} if kind == 'read' else {
            'name': 'click', 'arguments': {'x': 1, 'y': 1, 'observation_id': 'obs-1'}}
        message = {'jsonrpc': '2.0', 'id': request_id, 'method': 'tools/call', 'params': params}
        writer.write(json.dumps([message] if kind == 'batch' else message).encode() + b'\n')
        writer.flush()

    try:
        send(10)
        assert output.published.wait(2)
        assert server.active_request is None
        send(11)
        assert second_started.wait(2), 'completed request still occupies its worker slot'
    finally:
        output.finish_flush.set()
        writer.close()
        thread.join(3)
        reader.close()
    assert not thread.is_alive()
    replies = [json.loads(line) for line in output.getvalue().splitlines()]
    if kind == 'batch':
        replies = [reply for batch in replies for reply in batch]
    assert [reply['id'] for reply in replies] == [10, 11]
    assert all(not reply['result']['isError'] for reply in replies)
    assert client.requests == 2
