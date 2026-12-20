"""Synthetic TypeSafe transports; never contacts the real service."""
from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def reply(answers=None):
    return {
        "model": "jev-test",
        "answers": answers if answers is not None else {"visible": {"type": "noul", "noul": 0.9}},
        "usage": {"input_tokens": 10, "output_tokens": 2},
    }


class FakeTransport:
    def __init__(self, *responses, clock=None, duration=0):
        self.responses = list(responses) or [(200, reply())]
        self.calls = []
        self.clock = clock
        self.duration = duration

    def __call__(self, method, url, headers, body, timeout_s):
        self.calls.append((method, url, headers, body, timeout_s))
        if self.clock is not None:
            self.clock.advance(self.duration)
        result = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(result, BaseException):
            raise result
        status, data = result
        return status, data if isinstance(data, bytes) else json.dumps(data).encode()


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@contextmanager
def loopback_server():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            calls.append((self.path, dict(self.headers), json.loads(body)))
            data = json.dumps(reply()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1/systemone", calls
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
