"""Release controls report queued cleanup without claiming physical HID acknowledgement."""
import asyncio
import pytest

from agent_kit.mcp_server import McpServer
from test_action_observe import build_browser
from test_adapter_safety import FakeObservationClient, call, initialize


CONTROL_RESULT = {'ok': True, 'agent': {'control_epoch': 'cleanup-queued', 'paused': False}}


class QueuedReleaseClient(FakeObservationClient):
    def release(self):
        self.events.append('release-request')
        return CONTROL_RESULT


@pytest.mark.parametrize('name', ['release_all', 'cancel'])
def test_mcp_release_control_reports_request_without_device_confirmation(name):
    client = QueuedReleaseClient()
    server = McpServer(client)
    initialize(server)
    result = call(server, name)
    assert result['isError'] is False
    assert result['structuredContent'] == CONTROL_RESULT
    text = ' '.join(item['text'] for item in result['content'] if item['type'] == 'text').lower()
    assert 'release requested' in text
    assert 'physical release is not confirmed' in text
    assert 'released' not in text
    assert 'acknowledged' not in text
    assert client.events == ['release-request']


@pytest.mark.parametrize('name', ['kvm_release_all', 'kvm_cancel'])
def test_browser_release_control_reports_request_without_device_confirmation(name):
    async def scenario():
        client = QueuedReleaseClient()
        tools = build_browser(client)
        result = await tools.registry[name][1]()
        assert result.error is None
        text = result.extracted_content.lower()
        assert 'release requested' in text
        assert 'physical release is not confirmed' in text
        assert 'released' not in text
        assert 'acknowledged' not in text
        assert 'cleanup-queued' in text
        assert client.events == ['release-request']
    asyncio.run(scenario())
