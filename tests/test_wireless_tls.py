import json
import http.client
import socket
import time
import subprocess
import sys
from pathlib import Path

import pytest

from wireless_kvm.bridge import Bridge, Device
from wireless_fixture import fake_device


def test_key_press_and_release_share_control_tls_without_video_contention(tmp_path, monkeypatch):
    with fake_device(tmp_path) as (url, token, ca, state, _):
        opened = []
        original = http.client.HTTPSConnection.connect

        def track_connect(conn):
            opened.append(conn)
            original(conn)

        monkeypatch.setattr(http.client.HTTPSConnection, "connect", track_connect)
        b = Bridge(Device(url, token, ca))
        try:
            b.connect()
            assert b.action("key", {"key": "KeyA"}, "first")["outcome"] == "acknowledged"
            assert len(opened) == 1  # No handshake between key press and release.
            b.screenshot()
            assert len(opened) == 2  # Video retains its own connection.
            assert b.action("key", {"key": "KeyB"}, "second")["outcome"] == "acknowledged"
            assert len(opened) == 2
            assert len(state["reports"]) == 4
            # Replace a broken socket and resend identical bytes once. The
            # failed attempt must not allocate another network sequence.
            attempts = []
            original_request = b.device._request_once
            def record_attempt(method, path, body):
                if path == "/command":
                    attempts.append(body)
                return original_request(method, path, body)
            monkeypatch.setattr(b.device, "_request_once", record_attempt)
            opened[0].sock.shutdown(socket.SHUT_RDWR)
            result = b.action("key", {"key": "KeyC"}, "broken")
            assert result["outcome"] == "acknowledged"
            assert len(opened) == 3  # One replacement control connection.
            assert len(attempts) == 3 and attempts[0] == attempts[1]
            assert [json.loads(payload)["seq"] for payload in attempts] == [5, 5, 6]
            assert b.seq == state["seq"] == 6
            assert len(state["reports"]) == 6  # KeyC press and release each execute once.
            assert state["reports"][4:] == [json.loads(payload)["report"] for payload in attempts[1:]]
            assert not state.get("released", False)  # No failure cleanup on success.
            assert b.action("key", {"key": "KeyC"}, "broken") == result
            assert len(opened) == 3
            assert len(state["reports"]) == 6 and len(attempts) == 3
            assert b.seq == state["seq"] == 6
        finally:
            b.close()
        assert state["released"]
        assert all(conn.sock is None for conn in opened)


def test_status_reuses_control_socket_and_recovers_closed_reads_without_input_retry(tmp_path, monkeypatch):
    with fake_device(tmp_path) as (url, token, ca, state, _):
        opened = []
        original = http.client.HTTPSConnection.connect
        def track(conn):
            opened.append(conn)
            original(conn)
        monkeypatch.setattr(http.client.HTTPSConnection, "connect", track)
        b = Bridge(Device(url, token, ca))
        try:
            b.connect()
            b.screenshot()
            b.status()
            assert len(opened) == 2  # The S3 has only two TLS client slots.
            opened[0].sock.shutdown(socket.SHUT_RDWR)
            b.status()  # Safe status GET can reconnect; it sends no input.
            assert len(opened) == 3 and not state["reports"]
            assert b.action("key", {"key": "KeyA"}, "first")["outcome"] == "acknowledged"
            assert len(opened) == 3
        finally:
            b.close()


def test_idle_control_socket_is_replaced_before_new_input(tmp_path, monkeypatch):
    with fake_device(tmp_path) as (url, token, ca, state, _):
        b = Bridge(Device(url, token, ca))
        try:
            b.connect()
            old = b.device._control_conn
            old.sock.shutdown(socket.SHUT_RDWR)
            # Simulate idle time without delaying the test or changing hardware state.
            b.device._control_used_at = time.monotonic() - 2
            result = b.action("key", {"key": "KeyA"}, "after-idle")
            assert result["outcome"] == "acknowledged"
            assert b.device._control_conn is not old and len(state["reports"]) == 2
        finally:
            b.close()


def test_fresh_video_reuses_tls_and_excludes_handshake_time(tmp_path, monkeypatch):
    with fake_device(tmp_path) as (url, token, ca, state, _):
        opened = []
        original = http.client.HTTPSConnection.connect

        def slow_connect(conn):
            opened.append(conn)
            time.sleep(0.8)
            original(conn)

        monkeypatch.setattr(http.client.HTTPSConnection, "connect", slow_connect)
        b = Bridge(Device(url, token, ca))
        try:
            first = b.screenshot()
            second = b.screenshot()
            assert second["frame_id"] > first["frame_id"]
            assert len(opened) == 1
            opened[0].sock.shutdown(socket.SHUT_RDWR)
            third = b.screenshot()
            assert third["frame_id"] > second["frame_id"]
            assert len(opened) == 2
            b.status()
            assert len(opened) == 3
            state["stale"] = True
            with pytest.raises(ValueError, match="stale"):
                b.screenshot()
        finally:
            b.close()
        assert all(conn.sock is None for conn in opened)


def test_tls_authentication_and_stale_frames(tmp_path):
    with fake_device(tmp_path) as (url, token, ca, state, _):
        b = Bridge(Device(url, token, ca))
        assert b.status()["device"]["video"]["streaming"]
        b.connect()
        assert b.action("click", {}, "id-1")["outcome"] == "acknowledged"
        assert len(state["reports"]) == 2
        b.action("click", {}, "id-1")
        assert len(state["reports"]) == 2
        state["stale"] = True
        with pytest.raises(ValueError, match="stale"):
            b.screenshot()
        bad = tmp_path/"bad-token"
        bad.write_text("0"*64)
        with pytest.raises(ValueError, match="401"):
            Device(url, bad, ca).request("GET", "/status")
        b.close()


def test_real_stdio_subprocess_and_unknown_delivery(tmp_path):
    with fake_device(tmp_path) as (url, token, ca, state, _):
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "connect"}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "screenshot"}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "move", "arguments": {"dx": 5, "dy": 0, "request_id": "same"}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "move", "arguments": {"dx": 5, "dy": 0, "request_id": "same"}}},
        ]
        state["fail_ack"] = True
        script = Path(__file__).resolve().parents[1]/"wireless_kvm/mcp.py"
        process = subprocess.Popen([sys.executable, str(script), "--url", url, "--token-file", str(token), "--ca-file", str(ca)],
                                   cwd=tmp_path, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        replies = []
        try:
            for msg in messages:
                process.stdin.write(json.dumps(msg)+"\n")
                process.stdin.flush()
                if "id" in msg:
                    replies.append(json.loads(process.stdout.readline()))
            process.stdin.close()
            assert process.wait(timeout=10) == 0
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        assert len(replies) == 5
        assert replies[2]["result"]["content"][0]["type"] == "image"
        assert replies[3]["result"]["isError"]
        assert replies[3]["result"] == replies[4]["result"]
        assert len(state["reports"]) == 1


def test_tls_certificate_validation_cannot_be_disabled(tmp_path):
    with fake_device(tmp_path/"device") as (url, token, ca, state, _):
        with fake_device(tmp_path/"other") as (_, _, wrong_ca, _, _):
            import ssl
            with pytest.raises(ssl.SSLCertVerificationError):
                Device(url, token, wrong_ca).request("GET", "/status")


def test_reboot_requires_new_session_and_frame_generation(tmp_path):
    with fake_device(tmp_path) as (url, token, ca, state, _):
        import time
        b = Bridge(Device(url, token, ca))
        b.connect()
        b.screenshot()
        state.update(boot="c"*32, session="", seq=0, start=time.monotonic())
        assert not b.status()["control_connected"]
        with pytest.raises(ValueError, match="disconnected"):
            b.action("click", {}, "no-replay")
        b.connect()
        assert b.screenshot()["frame_id"] >= 1


def test_provisioning_creates_private_config_without_touching_baseline(tmp_path, monkeypatch):
    import tomllib
    from wireless_kvm import provision
    old = tmp_path/"firmware/esp32s3_hid/include/wifi_config.local.h"
    old.parent.mkdir(parents=True)
    old.write_text('#define WIFI_SSID "SYNTHÉTIQUE"\n#define WIFI_PASS "SYNTHETIC-PASSWORD"\n', encoding="utf-8")
    (tmp_path/"firmware/esp32s3_capture/src").mkdir(parents=True)
    monkeypatch.setattr(provision, "ROOT", tmp_path)
    monkeypatch.setattr(sys, "argv", ["provision", "--device-ip", "192.0.2.20", "--reuse-hid-settings"])
    before = old.read_bytes()
    provision.main()
    assert old.read_bytes() == before
    assert '"SYNTHÉTIQUE"' in (tmp_path/"firmware/esp32s3_capture/src/settings.local.h").read_text(encoding="utf-8")
    config = tomllib.loads((tmp_path/"wireless.private/codex-mcp.toml").read_text())
    assert config["mcp_servers"]["wireless-kvm"]["enabled"] is False
    assert "192.0.2.20" in " ".join(config["mcp_servers"]["wireless-kvm"]["args"])
    assert len((tmp_path/"wireless.private/device-token").read_text().strip()) == 64
    with pytest.raises(SystemExit):
        provision.main()  # refuses to overwrite any prior provisioning
