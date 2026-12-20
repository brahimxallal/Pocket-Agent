"""End-to-end TLS through a synthetic loopback CONNECT proxy; no real devices."""
import argparse
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import select
import socket
import ssl
import threading
from urllib.parse import urlsplit

import pytest

from agent_kit import mcp_server
from agent_kit.wireless_client import WirelessAgentClient
from wireless_kvm.bridge import Bridge, Device
from wireless_fixture import fake_device


@contextmanager
def connect_proxy(upstream, *, reject=False):
    """Forward encrypted bytes only; retain synthetic wire data to check privacy."""
    target = urlsplit(upstream)
    records = []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def do_CONNECT(self):
            record = {"target": self.path, "headers": dict(self.headers), "wire": bytearray()}
            records.append(record)
            self.close_connection = True
            if reject:
                self.send_error(403)
                return
            with socket.create_connection((target.hostname, target.port), timeout=2) as remote:
                self.send_response(200, "Connection Established")
                self.end_headers()
                self.wfile.flush()
                while True:
                    ready, _, _ = select.select([self.connection, remote], [], [], 3)
                    if not ready:
                        return
                    for source in ready:
                        try:
                            chunk = source.recv(65536)
                            if not chunk:
                                return
                            record["wire"].extend(chunk)
                            (remote if source is self.connection else self.connection).sendall(chunk)
                        except OSError:
                            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", records
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def test_proxy_preserves_inner_tls_and_two_persistent_channels(tmp_path):
    with fake_device(tmp_path) as (url, token, ca, state, _), connect_proxy(url) as (proxy, records):
        client = WirelessAgentClient.from_device(url, token, ca, layout="fr", tailscale_proxy=proxy)
        bridge = client.bridge
        try:
            bridge.connect()
            bridge.screenshot()
            assert bridge.action("key", {"key": "KeyA"}, "proxy-key")["outcome"] == "acknowledged"
            bridge.status()
            assert len(records) == 2
            assert len(state["reports"]) == 2
            assert all(r["target"] == urlsplit(url).netloc for r in records)
            assert all("Authorization" not in r["headers"] for r in records)
            assert all(b"Bearer " not in r["wire"] and b"/command" not in r["wire"] for r in records)
            assert bridge.device._control_conn.sock.version().startswith("TLS")
        finally:
            bridge.close()


@pytest.mark.parametrize("pinned", [False, True])
def test_proxy_never_disables_certificate_validation(tmp_path, pinned):
    with fake_device(tmp_path / "target") as (url, token, _, _, _):
        with fake_device(tmp_path / "other") as (_, _, wrong_ca, _, _), connect_proxy(url) as (proxy, _):
            device = Device(url, token, wrong_ca, pin_certificate=pinned, tailscale_proxy=proxy)
            try:
                with pytest.raises(ssl.SSLCertVerificationError):
                    device.request("GET", "/status")
            finally:
                device.close_control()


def test_explicit_device_certificate_pin_works_at_tailnet_address(tmp_path):
    with fake_device(tmp_path) as (url, token, ca, _, _), connect_proxy(url) as (proxy, records):
        device = Device("https://100.64.0.9", token, ca, pin_certificate=True, tailscale_proxy=proxy)
        try:
            status, _, _ = device.request("GET", "/status")
            assert status["video"]["streaming"] and records[0]["target"] == "100.64.0.9:443"
            assert device.context.verify_mode == ssl.CERT_REQUIRED
        finally:
            device.close_control()


def test_proxy_checks_target_hostname_not_proxy_hostname(tmp_path):
    with fake_device(tmp_path) as (url, token, ca, _, _), connect_proxy(url) as (proxy, records):
        device = Device("https://100.64.0.9", token, ca, tailscale_proxy=proxy)
        try:
            with pytest.raises(ssl.SSLCertVerificationError, match="IP address mismatch"):
                device.request("GET", "/status")
            assert records and all(r["target"] == "100.64.0.9:443" for r in records)
        finally:
            device.close_control()


def test_rejected_proxy_never_falls_back_to_direct_connection(tmp_path):
    with fake_device(tmp_path) as (url, token, ca, state, _), connect_proxy(url, reject=True) as (proxy, records):
        bridge = Bridge(Device(url, token, ca, tailscale_proxy=proxy))
        try:
            with pytest.raises(OSError, match="Tunnel connection failed"):
                bridge.connect()
            assert len(records) == 1  # /connect is never retried.
            assert state["session"] == "" and not state["reports"]
        finally:
            bridge.device.close_control()


@pytest.mark.parametrize("proxy", [
    "http://192.168.1.1:1055", "https://127.0.0.1:1055", "http://localhost:1055",
    "http://127.0.0.1", "http://127.0.0.1:0", "http://127.0.0.1:65536",
    "http://user:secret@127.0.0.1:1055", "http://127.0.0.1:1055/path",
    "http://127.0.0.1:1055?x=y", "http://127.0.0.1:1055#fragment",
    "http://[::1%scope]:1055", " http://127.0.0.1:1055", "http://127.0.0.1:\n1055",
    "", 7,
])
def test_proxy_rejected_before_credential_file_access(proxy, monkeypatch):
    monkeypatch.setattr(ssl, "create_default_context", lambda **_: pytest.fail("credential access"))
    with pytest.raises(ValueError, match="loopback HTTP proxy"):
        Device("https://100.64.0.9", "unread-token", "unread-cert", tailscale_proxy=proxy)


def server_options(*extra):
    parser = argparse.ArgumentParser()
    mcp_server.add_arguments(parser)
    return parser.parse_args(extra)


def test_proxy_startup_rejects_non_wireless_backend():
    opts = server_options("--tailscale-proxy", "http://127.0.0.1:1055")
    with pytest.raises(ValueError, match="requires --backend wireless"):
        mcp_server._validate_server_options(opts)


def test_proxy_startup_passes_explicit_route_without_opening_connection(monkeypatch):
    calls = []

    def factory(*args, **kwargs):
        calls.append(kwargs)
        raise RuntimeError("construction reached")

    monkeypatch.setattr(WirelessAgentClient, "from_device", factory)
    opts = server_options("--backend", "wireless", "--url", "https://100.64.0.9",
                          "--token-file", "synthetic-token", "--ca-file", "synthetic-cert",
                          "--keyboard-layout", "fr", "--tailscale-proxy", "http://127.0.0.1:1055")
    with pytest.raises(RuntimeError, match="construction reached"):
        mcp_server.build_server(opts)
    assert calls == [{"layout": "fr", "tailscale_proxy": "http://127.0.0.1:1055"}]
