"""Native perception must initialize before Windows blocks reading stdio."""
import importlib.util
import json
import queue
import subprocess
import sys
import threading
from pathlib import Path

import pytest


@pytest.mark.skipif(importlib.util.find_spec('numpy') is None, reason='optional NumPy not installed')
def test_first_observation_loads_native_detector_without_stdin_deadlock(tmp_path):
    root = Path(__file__).resolve().parents[1]
    script = '''
import sys
sys.path.insert(0, "tests")
from test_agentic_server import FakeClient
from agent_kit import mcp_server, perception
class NativeDetector:
    name = "synthetic_native_detector"
    def __init__(self):
        import numpy
    def __call__(self, image):
        return []
perception.RapidOCRDetector = NativeDetector
client = FakeClient()
client.base_url = "synthetic"
mcp_server.LocalKVMClient = lambda **kwargs: client
raise SystemExit(mcp_server.main(["--protocol-compatibility", "--approval-db", sys.argv[1]]))
'''
    process = subprocess.Popen([sys.executable, '-B', '-c', script, str(tmp_path / 'approvals.sqlite3')],
                               cwd=root, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True, encoding='utf-8')
    replies = queue.Queue()
    reader = threading.Thread(target=lambda: [replies.put(line) for line in process.stdout], daemon=True)
    reader.start()

    def request(request_id, method, params):
        process.stdin.write(json.dumps(dict(jsonrpc='2.0', id=request_id, method=method, params=params)) + '\n')
        process.stdin.flush()
        try:
            return json.loads(replies.get(timeout=10))
        except queue.Empty:
            pytest.fail('MCP worker stalled while main thread waited for stdin')

    try:
        assert 'result' in request(1, 'initialize', dict(protocolVersion='2025-06-18', capabilities={},
                                                        clientInfo=dict(name='synthetic', version='1')))
        process.stdin.write(json.dumps(dict(jsonrpc='2.0', method='notifications/initialized')) + '\n')
        process.stdin.flush()
        result = request(2, 'tools/call', dict(name='observe', arguments={}))['result']
        assert not result['isError']
        assert result['structuredContent']['detector'] == 'synthetic_native_detector'
        assert result['structuredContent']['observation_id'] == 'obs-1'
    finally:
        process.kill()
        process.wait(timeout=5)
        reader.join(timeout=5)
        process.stdin.close()
        process.stdout.close()
