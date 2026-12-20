"""Synthetic adapter contracts for acknowledged input followed by observation."""
import asyncio
import io
import json
import os
import sys
import threading
from dataclasses import replace
from email.message import Message
from unittest import mock

import pytest

from agent_kit.kvm_client import LocalKVMClient, LocalKVMError
from agent_kit.mcp_server import McpServer, serve
from test_adapter_safety import FakeObservationClient, call, initialize
from test_agent_kit import fake_browser_use


class ObserveClient(FakeObservationClient):
    def __init__(self):
        super().__init__()
        self.capture_options = []
        self.capture_error = None
        self.action_result = None

    def screenshot(self, **kwargs):
        self.capture_options.append(kwargs)
        if self.capture_error:
            raise self.capture_error
        shot = super().screenshot(**kwargs)
        if kwargs.get('roi'):
            x, y, width, height = kwargs['roi']
            shot = replace(shot, crop_x=x, crop_y=y, crop_w=width, crop_h=height)
        return shot

    def click(self, x, y, **kwargs):
        result = super().click(x, y, **kwargs)
        result['request_id'] = kwargs['request_id']
        return self.action_result or result


def ready_server(client=None):
    client = client or ObserveClient()
    server = McpServer(client)
    initialize(server)
    assert not call(server, 'screenshot')['isError']
    return server, client


def test_mcp_action_observe_returns_ack_and_fresh_image_with_inherited_crop():
    server, client = ready_server()
    result = call(server, 'click', x=49.5, y=24.5,
                  observation_id='obs-1', request_id='request-one', observe={})
    assert result['isError'] is False
    assert [event if isinstance(event, str) else event[0] for event in client.events] == [
        'status', 'screenshot', 'click', 'status', 'screenshot']
    assert client.capture_options[-1]['fresh'] is True
    assert tuple(client.capture_options[-1]['roi']) == (200, 100, 400, 200)
    combined = result['structuredContent']
    assert combined['action']['request_id'] == 'request-one'
    assert combined['action']['ticket'] == 1
    assert combined['observation']['observation_id'] == 'obs-2'
    assert any(item['type'] == 'image' for item in result['content'])
    assert 'obs-2' in server.observations
    assert not call(server, 'click', x=49.5, y=24.5, observation_id='obs-2')['isError']


def test_mcp_action_observe_explicit_options_override_crop():
    server, client = ready_server()
    options = {'roi': [0, 0, 800, 400], 'max_width': 800, 'quality': 0.65,
               'format': 'jpeg', 'grid': True}
    result = call(server, 'click', x=1, y=1, observation_id='obs-1', observe=options)
    assert result['isError'] is False
    assert all(client.capture_options[-1][key] == value for key, value in options.items())


@pytest.mark.parametrize('roi', [[900, 0, 101, 100], [0, 450, 100, 51], [1000, 0, 1, 1]])
def test_mcp_observe_out_of_bounds_roi_rejected_before_input(roi):
    server, client = ready_server()
    result = call(server, 'click', x=1, y=1, observation_id='obs-1', observe={'roi': roi})
    assert result['isError'] is True
    assert not any(isinstance(event, tuple) for event in client.events)


def test_mcp_full_frame_reference_keeps_grid_without_implicit_roi():
    class FullFrameClient(ObserveClient):
        def screenshot(self, **kwargs):
            return replace(super().screenshot(**kwargs), crop_x=0, crop_y=0,
                           crop_w=1000, crop_h=500)
    server, client = ready_server(FullFrameClient())
    result = call(server, 'click', x=1, y=1, observation_id='obs-1', observe={'grid': True})
    assert result['isError'] is False
    assert client.capture_options[-1]['grid'] is True
    assert 'roi' not in client.capture_options[-1]


@pytest.mark.parametrize('options', [False, None, {'quality': 0.01}, {'quality': True},
                                    {'max_width': 12}, {'roi': [0, 0, 0, 50]},
                                    {'roi': [0, 0, 50]}, {'fresh': False}])
def test_mcp_invalid_observe_options_fail_before_input(options):
    server, client = ready_server()
    result = call(server, 'click', x=1, y=1, observation_id='obs-1', observe=options)
    assert result['isError'] is True
    assert not any(isinstance(event, tuple) for event in client.events)


def test_mcp_capture_failure_preserves_action_identity_and_prevents_replay_advice():
    server, client = ready_server()
    client.capture_error = LocalKVMError('no_screen', 'synthetic capture unavailable', 503)
    result = call(server, 'click', x=1, y=1, observation_id='obs-1',
                  request_id='request-one', observe={})
    assert result['isError'] is False
    combined = result['structuredContent']
    assert combined['action']['status'] == 'done'
    assert combined['action']['request_id'] == 'request-one'
    assert combined['observation_error']['code'] == 'no_screen'
    assert 'never replay' in combined['observation_error']['recovery'].lower()
    assert not any(item['type'] == 'image' for item in result['content'])
    assert len([event for event in client.events if isinstance(event, tuple)]) == 1


@pytest.mark.parametrize('error_type', [ValueError, TypeError, RuntimeError, OSError])
def test_mcp_observation_failure_does_not_echo_arbitrary_exception_data(error_type):
    server, client = ready_server()
    client.capture_error = error_type('synthetic private exception payload')
    result = call(server, 'click', x=1, y=1, observation_id='obs-1', observe={})
    assert result['structuredContent']['action']['status'] == 'done'
    assert 'synthetic private exception payload' not in json.dumps(result)


@pytest.mark.parametrize('error_type', [ValueError, TypeError, RuntimeError, OSError])
def test_browser_observation_failure_does_not_echo_arbitrary_exception_data(error_type):
    async def scenario():
        client = ObserveClient()
        tools = build_browser(client)
        await tools.registry['kvm_observe'][1]()
        client.capture_error = error_type('synthetic private exception payload')
        result = await tools.registry['kvm_click'][1](1, 2, observation_id='obs-1', observe={})
        assert result.error is None
        combined = json.loads(result.extracted_content)
        assert combined['action']['status'] == 'done'
        assert 'synthetic private exception payload' not in result.extracted_content
    asyncio.run(scenario())


@pytest.mark.parametrize('field,value', [('control_epoch', 'changed'),
                                       ('source_generation', 'changed'),
                                       ('observation_id', 'obs-1'),
                                       ('freshness', 'stale'),
                                       ('screen_w', 2000)])
def test_mcp_post_action_state_change_preserves_ack_and_discards_image(field, value):
    class ChangedClient(ObserveClient):
        def screenshot(self, **kwargs):
            shot = super().screenshot(**kwargs)
            if self.counter > 1:
                shot = replace(shot, **{field: value})
            return shot
    server, client = ready_server(ChangedClient())
    result = call(server, 'click', x=1, y=1, observation_id='obs-1', observe={})
    assert result['isError'] is False
    assert result['structuredContent']['action']['status'] == 'done'
    assert 'observation_error' in result['structuredContent']
    assert 'obs-2' not in server.observations
    assert not any(item['type'] == 'image' for item in result['content'])


def test_mcp_pending_action_does_not_capture_or_claim_verification():
    server, client = ready_server()
    client.action_result = {'ok': False, 'status': 'pending', 'ticket': 9,
                            'request_id': 'uncertain', 'outcome_known': False}
    result = call(server, 'click', x=1, y=1, observation_id='obs-1', observe={})
    assert client.counter == 1
    assert result['structuredContent']['action']['outcome_known'] is False
    assert 'observation_error' in result['structuredContent']


def test_screenshot_client_preserves_timing_headers_and_missing_values():
    client = LocalKVMClient(token='synthetic')
    headers = Message()
    headers['Content-Type'] = 'image/jpeg'
    headers['X-Capture-Ms'] = '2.5'
    headers['X-Encode-Ms'] = '1.25'
    headers['X-Source-Seq'] = '42'
    headers['X-Source-Mode'] = 'track_processor'
    headers['X-Source-Age-Basis'] = 'track_timeline'
    with mock.patch.object(client, '_request', return_value=(200, headers, b'synthetic')):
        shot = client.screenshot()
    assert (shot.capture_ms, shot.encode_ms, shot.source_seq) == (2.5, 1.25, 42)
    assert shot.metadata()['capture_ms'] == 2.5
    assert shot.metadata()['source_age_basis'] == 'track_timeline'
    assert shot.metadata()['source_mode'] == 'track_processor'
    with mock.patch.object(client, '_request', return_value=(200, Message(), b'synthetic')):
        missing = client.screenshot()
    assert (missing.capture_ms, missing.encode_ms, missing.source_seq) == (None, None, None)
    assert missing.metadata()['source_age_basis'] == 'unknown'


def build_browser(client):
    from agent_kit.browser_use_tools import build_tools
    with mock.patch.dict(sys.modules, {'browser_use': fake_browser_use()}), mock.patch.dict(
            os.environ, {'ANONYMIZED_TELEMETRY': 'false', 'BROWSER_USE_CLOUD_SYNC': 'false'}):
        return build_tools(client=client)


def test_browser_action_observe_returns_image_and_preserves_crop():
    async def scenario():
        client = ObserveClient()
        tools = build_browser(client)
        await tools.registry['kvm_observe'][1]()
        result = await tools.registry['kvm_click'][1](1, 2, observation_id='obs-1',
                                                     request_id='request-one', observe={})
        assert result.error is None
        assert result.images
        combined = json.loads(result.extracted_content)
        assert combined['action']['request_id'] == 'request-one'
        assert combined['observation']['observation_id'] == 'obs-2'
        assert tuple(client.capture_options[-1]['roi']) == (200, 100, 400, 200)
    asyncio.run(scenario())


def test_browser_capture_failure_preserves_action_identity():
    async def scenario():
        client = ObserveClient()
        tools = build_browser(client)
        await tools.registry['kvm_observe'][1]()
        client.capture_error = LocalKVMError('no_screen', 'synthetic', 503)
        result = await tools.registry['kvm_click'][1](1, 2, observation_id='obs-1',
                                                     request_id='request-one', observe={})
        assert result.error is None
        combined = json.loads(result.extracted_content)
        assert combined['action']['request_id'] == 'request-one'
        assert combined['observation_error']['code'] == 'no_screen'
        assert result.images is None
    asyncio.run(scenario())


@pytest.mark.parametrize('disconnect', [False, True])
def test_mcp_action_admission_and_cancel_remain_live_during_post_action_capture(disconnect):
    class BlockedClient(ObserveClient):
        def __init__(self):
            super().__init__()
            self.started = threading.Event()
            self.finish = threading.Event()
            self.released = threading.Event()

        def screenshot(self, **kwargs):
            if self.counter:
                self.started.set()
                assert self.finish.wait(5)
            return super().screenshot(**kwargs)

        def release(self):
            result = super().release()
            self.released.set()
            return result

    client = BlockedClient()
    server, _ = ready_server(client)
    read_fd, write_fd = os.pipe()
    reader, writer = os.fdopen(read_fd, 'rb'), os.fdopen(write_fd, 'wb')
    output = io.BytesIO()
    thread = threading.Thread(target=serve, args=(server, reader, output), daemon=True)
    thread.start()

    def send(value):
        writer.write(json.dumps(value).encode() + b'\n')
        writer.flush()

    try:
        send({'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call', 'params': {
            'name': 'click', 'arguments': {'x': 1, 'y': 1, 'observation_id': 'obs-1', 'observe': {}}}})
        assert client.started.wait(2)
        send({'jsonrpc': '2.0', 'id': 6, 'method': 'tools/call', 'params': {
            'name': 'click', 'arguments': {'x': 1, 'y': 1, 'observation_id': 'obs-1'}}})
        if disconnect:
            writer.close()
        else:
            send({'jsonrpc': '2.0', 'method': 'notifications/cancelled', 'params': {'requestId': 5}})
        assert client.released.wait(1), 'capture blocked cancellation or EOF'
        assert not client.finish.is_set()
        assert server.cancelled.is_set()
    finally:
        client.finish.set()
        writer.close()
        thread.join(4)
        reader.close()
    assert not thread.is_alive()
    assert len([event for event in client.events if isinstance(event, tuple)]) == 1
    assert 'obs-2' not in server.observations
    replies = [json.loads(line) for line in output.getvalue().splitlines()]
    assert any(item.get('id') == 6 and 'error' in item for item in replies)
    result = next(item['result'] for item in replies if item.get('id') == 5)
    assert result['structuredContent']['action']['status'] == 'done'
    assert 'observation_error' in result['structuredContent']


def test_browser_action_lock_and_cancellation_cover_post_action_capture():
    class BlockedClient(ObserveClient):
        def __init__(self):
            super().__init__()
            self.started = threading.Event()
            self.finish = threading.Event()
            self.released = threading.Event()

        def screenshot(self, **kwargs):
            if self.counter:
                self.started.set()
                assert self.finish.wait(5)
            return super().screenshot(**kwargs)

        def release(self):
            result = super().release()
            self.released.set()
            return result

    async def scenario():
        client = BlockedClient()
        tools = build_browser(client)
        await tools.registry['kvm_observe'][1]()
        action = asyncio.create_task(tools.registry['kvm_click'][1](
            1, 2, observation_id='obs-1', observe={}))
        try:
            assert await asyncio.to_thread(client.started.wait, 2)
            rejected = await tools.registry['kvm_click'][1](1, 2, observation_id='obs-1')
            assert 'executing' in rejected.error
            action.cancel()
            with pytest.raises(asyncio.CancelledError):
                await action
            assert client.released.is_set()
            stopped = await tools.registry['kvm_click'][1](1, 2, observation_id='obs-1')
            assert 'cancelled' in stopped.error
        finally:
            client.finish.set()
            if not action.done():
                await action
    asyncio.run(scenario())


def test_mcp_older_protocol_preserves_combined_metadata_in_text():
    client = ObserveClient()
    server = McpServer(client)
    initialize(server, '2025-03-26')
    call(server, 'screenshot')
    result = call(server, 'click', x=1, y=1, observation_id='obs-1', observe={})
    assert result['isError'] is False
    assert 'structuredContent' not in result
    text = ' '.join(item['text'] for item in result['content'] if item['type'] == 'text')
    assert '"action"' in text and '"observation_id":"obs-2"' in text


def test_browser_standalone_observe_accepts_crop_and_encoding_options():
    async def scenario():
        client = ObserveClient()
        tools = build_browser(client)
        result = await tools.registry['kvm_observe'][1](
            max_width=800, roi=[20, 10, 200, 100], format='png', quality=0.6)
        assert result.error is None
        assert client.capture_options[-1] == {'max_width': 800, 'roi': [20, 10, 200, 100],
                                               'format': 'png', 'quality': 0.6, 'fresh': True}
    asyncio.run(scenario())


class ExpandedCropClient(ObserveClient):
    def screenshot(self, **kwargs):
        shot = super().screenshot(**kwargs)
        if kwargs.get('roi'):
            return replace(shot, crop_x=0, crop_y=0, crop_w=1000, crop_h=500)
        return shot


def test_mcp_rejects_backend_crop_expansion_before_publishing_image():
    server, client = ready_server(ExpandedCropClient())
    result = call(server, 'click', x=1, y=1, observation_id='obs-1', observe={})
    assert result['isError'] is False
    assert result['structuredContent']['action']['status'] == 'done'
    assert result['structuredContent']['observation_error']['code'] == 'stale_observation'
    assert not any(item['type'] == 'image' for item in result['content'])
    assert 'obs-2' not in server.observations
    standalone = call(server, 'screenshot', roi=[200, 100, 400, 200])
    assert standalone['isError'] is True
    assert not any(item['type'] == 'image' for item in standalone['content'])


def test_browser_rejects_backend_crop_expansion_before_publishing_image():
    async def scenario():
        client = ExpandedCropClient()
        tools = build_browser(client)
        await tools.registry['kvm_observe'][1]()
        result = await tools.registry['kvm_click'][1](1, 2, observation_id='obs-1', observe={})
        assert result.error is None
        combined = json.loads(result.extracted_content)
        assert combined['action']['status'] == 'done'
        assert combined['observation_error']['code'] == 'stale_observation'
        assert result.images is None
        standalone = await tools.registry['kvm_observe'][1](roi=[200, 100, 400, 200])
        assert standalone.error is not None
        assert standalone.images is None
    asyncio.run(scenario())
