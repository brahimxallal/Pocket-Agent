"""Regression tests for kvm-core hardening & audit fixes (C1, C2, H13-H17, H19-H20, H26, M1-M3, M7, M9-M11, L2, L4).

Uses only synthetic frames, temp configs, and fake loopback/in-memory devices.
"""

from __future__ import annotations

import copy
import io
import json
import logging
import os
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from fake_esp32 import CommandHistory, FakeEsp32, frame as raw_frame, names_from_map  # noqa: E402
from test_agent_api import FakePage, Harness, JPEG, wait_for  # noqa: E402
from test_link_reliability import MemoryConfig, MemoryTransport, drain, enqueue, make_link, make_service  # noqa: E402
from test_server import AppFixture, WsClient  # noqa: E402

from kvm.agent import (  # noqa: E402
    FRAME_HEADER,
    AgentError,
    FrameBroker,
    build_openapi,
    load_or_create_token,
)
from kvm.config import APP_DIR, DEFAULTS, Config, ConfigError, validate_link  # noqa: E402
from kvm.drivers import pockethid  # noqa: E402
from kvm.drivers.pockethid import (  # noqa: E402
    PocketHidDriver,
    build_frame,
    load_map,
    write_verified,
)
from kvm.drivers.ch9329 import Ch9329Driver, build_frame as ch_frame  # noqa: E402
from kvm.link import MAX_QUEUE, AgentRefused, Item, Link  # noqa: E402
from kvm.server import MAX_STEPS, Hub  # noqa: E402
from kvm.ws import OP_BINARY, OP_CLOSE, WebSocket, WSClosed, encode_frame, set_send_timeout  # noqa: E402

MAP_PATH = HERE / "test_map.json"
MAP_DATA = load_map(MAP_PATH)
NAMES = names_from_map(MAP_PATH)


def _raw_http(port: int, request_bytes: bytes) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=3) as sock:
        sock.sendall(request_bytes)
        sock.settimeout(2)
        chunks = []
        while True:
            try:
                data = sock.recv(4096)
            except socket.timeout:
                break
            if not data:
                break
            chunks.append(data)
            if b"\r\n\r\n" in b"".join(chunks):
                break
        return b"".join(chunks)


# ---------------------------------------------------------------------------
# 1. [C1] /agent token isolation
# ---------------------------------------------------------------------------
def test_c1_agent_page_injects_console_token_not_host_token():
    f = AppFixture()
    try:
        assert wait_for(lambda: f.app.link.status()["state"] == "up")
        assert f.app.console_token != f.app.token
        status, index_html, _ = f.request("/", token=False)
        assert status == 200
        assert f.app.token.encode() in index_html
        assert f.app.console_token.encode() not in index_html
        for route in ("/agent", "/agent/", "/agent.html"):
            status, agent_html, _ = f.request(route, token=False)
            assert status == 200, route
            assert f.app.console_token.encode() in agent_html, route
            assert f.app.token.encode() not in agent_html, route
    finally:
        f.close()


def test_c1_console_token_rejected_on_host_only_endpoints():
    f = AppFixture()
    try:
        assert wait_for(lambda: f.app.link.status()["state"] == "up")
        headers = {"X-KVM-Token": f.app.console_token, "Origin": f.origin, "Content-Type": "application/json"}

        def call(method: str, path: str, body=None) -> int:
            data = json.dumps(body).encode() if body is not None else None
            req = urllib.request.Request(f.base + path, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=3) as res:
                    return res.status
            except urllib.error.HTTPError as err:
                return err.code

        assert call("GET", "/api/state") == 403
        assert call("POST", "/api/config", {"link": {"udp_host": "10.0.0.9"}}) == 403
        assert call("POST", "/api/map/verified", {"verified": False}) == 403
        assert call("POST", "/api/quit", {}) == 403
        assert f.app.config.link()["udp_host"] == "127.0.0.1"
        assert json.loads(f.map_path.read_text(encoding="utf-8"))["verified"] is True
        assert not f.app._quit.is_set()
    finally:
        f.close()


def test_c1_console_token_allowed_on_agent_api_and_ws_restricted():
    h = Harness()
    try:
        # Console token works on /api/agent/v1/* (same-origin for POST)
        console_hdrs = {"X-KVM-Token": h.app.console_token}
        status, body = h.api("GET", "status", bearer=None, headers=console_hdrs)
        assert status == 200 and body["ok"]
        status, body = h.api("POST", "wait", {"ms": 0}, bearer=None, headers=console_hdrs)
        assert (status, body["code"]) == (403, "bad_origin")
        console_hdrs["Origin"] = f"http://127.0.0.1:{h.port}"
        status, body = h.api("POST", "wait", {"ms": 0}, bearer=None, headers=console_hdrs)
        assert status == 200 and body["ok"]
        # Console token is NOT accepted as Bearer token
        status, _ = h.api("GET", "status", bearer=h.app.console_token)
        assert status == 401

        # Console WebSocket: allowed control & frame messages work, raw HID frames are rejected
        origin = f"http://127.0.0.1:{h.port}"
        ws = WsClient(h.port, h.app.console_token, origin)
        try:
            assert ws.status == 101
            ws.recv_json("hello")
            # Claiming viewer role must be coerced to console
            ws.send({"t": "hello", "role": "viewer", "caps": ["frames", "frame_meta_v1"]})
            ws.send({"t": "video", "ok": True, "w": 1280, "h": 720, "label": "Console Cap", "visible": True})
            assert wait_for(lambda: h.app.agent.frames.size() == (1280, 720))
            with h.app.agent.frames._lock:
                roles = [c.role for c in h.app.agent.frames._conns.values()]
            assert roles == ["console"]

            # Pause & resume over console WS work
            ws.send({"t": "agent", "action": "pause", "reason": "console test"})
            assert wait_for(lambda: h.app.link.agent_paused)
            ws.send({"t": "agent", "action": "resume"})
            assert wait_for(lambda: not h.app.link.agent_paused)

            # Frame relay (binary frame reply + frame_meta) works on console WS
            shot_result = {}

            def fetch_shot():
                shot_result["r"] = h.call("GET", "/api/agent/v1/screenshot")

            t = threading.Thread(target=fetch_shot)
            t.start()
            req = ws.recv_json("frame_req")
            ws.send({"t": "frame_meta", "id": req["id"], "freshness": "fresh", "source_mode": "video",
                     "source_age_basis": "video_presentation", "source_age_ms": 5, "source_seq": 1})
            ws.send_raw(OP_BINARY, FRAME_HEADER.pack(req["id"], 1280, 720, 1280, 720, 1) + JPEG)
            t.join(5)
            assert shot_result["r"][0] == 200 and shot_result["r"][2] == JPEG

            # All raw human HID frames must be rejected on console WS
            h.device.clear_history()
            forbidden = [
                {"t": "kb", "m": 0, "k": [4]},
                {"t": "ma", "x": 0.5, "y": 0.5, "b": 1},
                {"t": "mr", "dx": 10, "dy": 5, "b": 0},
                {"t": "wh", "v": -3, "h": 0, "b": 0},
                {"t": "steps", "s": [[0, [4], 10]]},
                {"t": "rel"},
                {"t": "stop"},
                {"t": "ping"},
                {"t": "cancel"},
            ]
            for msg in forbidden:
                ws.send(msg)
                err = ws.recv_json("error")
                assert err["code"] == "forbidden", (msg, err)
            time.sleep(0.15)
            hid_cmds = [n for n, _ in h.device.commands() if n != "ping"]
            assert hid_cmds == [], hid_cmds
            assert not h.device.killed
            assert not h.app.link.agent_paused
        finally:
            ws.close()
    finally:
        h.close()


# ---------------------------------------------------------------------------
# 2. [C2] Path confinement + write_verified hardening
# ---------------------------------------------------------------------------
def test_c2_validate_link_confines_map_file_and_firmware_dir(tmp_path):
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    outside_map = outside / "evil.json"
    outside_map.write_text(json.dumps(MAP_DATA), encoding="utf-8")
    inside_map = cfg_dir / "map.json"
    inside_map.write_text(json.dumps(MAP_DATA), encoding="utf-8")

    # Direct validate_link rejects traversal outside APP_DIR
    for bad_map in (
        "../outside.json",
        "../../etc/passwd",
        str(outside_map),
        r"\\evil-server\share\map.json",
        "protocol/pockethid_map.json\x00.txt",
        "config.json",
        "state.json",
        "README.md",
    ):
        with pytest.raises(ConfigError, match="Command map file"):
            validate_link({"map_file": bad_map}, DEFAULTS["link"])

    for bad_fw in (
        "../outside",
        str(outside),
        r"\\evil-server\share\fw",
        "firmware\x00bad",
    ):
        with pytest.raises(ConfigError, match="Firmware folder"):
            validate_link({"firmware_dir": bad_fw}, DEFAULTS["link"])

    # Valid defaults and repo paths succeed
    ok = validate_link({"map_file": "protocol/pockethid_map.json", "firmware_dir": ""}, DEFAULTS["link"])
    assert ok["map_file"] == "protocol/pockethid_map.json"
    assert ok["firmware_dir"] == ""

    # Config with temp config dir allows files inside its own config dir and rejects outside
    cfg = Config(cfg_dir / "config.json")
    cfg.update({"map_file": str(inside_map), "firmware_dir": str(cfg_dir)})
    assert cfg.link()["map_file"] == str(inside_map)
    with pytest.raises(ConfigError):
        cfg.update({"map_file": str(outside_map)})
    with pytest.raises(ConfigError):
        cfg.update({"firmware_dir": str(outside)})

    # Symlink escaping allowed root is rejected (using mocked resolve to work without Windows admin privileges)
    escaped = cfg_dir / "link_map.json"
    orig_resolve = Path.resolve

    def fake_resolve(self, *args, **kwargs):
        if os.path.normcase(str(self)) == os.path.normcase(str(escaped)):
            return outside_map
        return orig_resolve(self, *args, **kwargs)

    with mock.patch.object(Path, "resolve", fake_resolve):
        with pytest.raises(ConfigError):
            cfg.update({"map_file": str(escaped)})

    # HTTP /api/config rejects path traversal with 400
    f = AppFixture()
    try:
        assert wait_for(lambda: f.app.link.status()["state"] == "up")
        status, _, _ = f.request("/api/config", {"link": {"map_file": str(outside_map)}})
        assert status == 400
        status, _, _ = f.request("/api/config", {"link": {"firmware_dir": str(outside)}})
        assert status == 400
    finally:
        f.close()


def test_c2_write_verified_validates_command_map_and_atomic_concurrent(tmp_path):
    # Invalid JSON objects must be refused without altering the file
    for name, payload in (
        ("list.json", "[1, 2, 3]"),
        ("config_like.json", json.dumps({"version": 1, "link": {}, "timing": {}})),
        ("empty_fw.json", json.dumps({"verified": False, "firmware": {}})),
        ("bogus_fw.json", json.dumps({"verified": False, "firmware": {"not_a_cmd": 1}})),
        ("bad_verified.json", json.dumps({"verified": "yes", "firmware": {"ping": "0x01"}})),
    ):
        p = tmp_path / name
        p.write_text(payload, encoding="utf-8")
        with pytest.raises(ValueError):
            write_verified(p, True)
        assert p.read_text(encoding="utf-8") == payload

    # Valid command map updated concurrently stays valid JSON with zero leftover .tmp files
    good = tmp_path / "good_map.json"
    good.write_text(json.dumps(dict(MAP_DATA, verified=False)), encoding="utf-8")
    errors = []

    def toggle(val: bool):
        try:
            for _ in range(15):
                write_verified(good, val)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=toggle, args=(i % 2 == 0,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert not errors
    final = json.loads(good.read_text(encoding="utf-8"))
    assert isinstance(final["verified"], bool)
    assert final["firmware"] == MAP_DATA["firmware"]
    assert not list(tmp_path.glob("*.tmp"))


# ---------------------------------------------------------------------------
# 3. [H13] MAX_QUEUE reconciliation
# ---------------------------------------------------------------------------
def test_h13_max_queue_handles_max_text_chars_and_viewer_steps(monkeypatch):
    assert MAX_QUEUE >= 20_000 * 4
    assert MAX_QUEUE >= MAX_STEPS

    agent, link, _ = make_service(monkeypatch)
    # Default 5000 French dead-key chars = 20,000 items must be admitted cleanly
    status, body = agent.run([{"type": "type", "text": "â" * 5000, "layout": "fr", "speed": "fast"}],
                             timeout_ms=0, control_epoch=link.control_epoch)
    assert status == 504  # queued and pending (NOT 503 busy!)
    assert len(link._queue) == 20_000
    agent.release()
    drain(link)

    # Configured maximum 20,000 French dead-key chars + Enter = 80,002 items must be admitted cleanly
    agent.config = SimpleNamespace(
        agent=lambda: dict(DEFAULTS["agent"], max_text_chars=20_000),
        path=HERE / "unused-memory-config.json",
    )
    status, _ = agent.run(
        [{"type": "type", "text": "â" * 20_000, "layout": "fr", "speed": "fast"},
         {"type": "key", "keys": "enter"}],
        timeout_ms=0, control_epoch=link.control_epoch,
    )
    assert status == 504
    assert len(link._queue) == 80_002
    agent.release()
    drain(link)

    # Viewer MAX_STEPS typing must not trigger overflow cleanup
    steps = [(0, [4], 5)] * MAX_STEPS
    link.submit({"op": "steps", "steps": steps})
    assert len(link._queue) == MAX_STEPS
    assert link._queue[0].op == "key_report"  # not wiped by release_all cleanup

    # Overflow above MAX_QUEUE still refuses with busy
    link._queue.clear()
    with pytest.raises(AgentRefused) as exc:
        enqueue(link, *[Item("noop") for _ in range(MAX_QUEUE + 1)])
    assert exc.value.code == "busy"


# ---------------------------------------------------------------------------
# 4. [H14] Duplicate-suppressed coalesced MOUSE_CLICK & multi-frame non-replay
# ---------------------------------------------------------------------------
def test_h14_coalesced_mouse_click_survives_first_dup(monkeypatch):
    agent, link, device = make_service(monkeypatch)
    # Move cursor first so click press emits 0 frames (deferred pending=1) and click release emits [mouse_click]
    agent.run([{"type": "move", "x": 0.25, "y": 0.75}], space="norm", timeout_ms=0,
              control_epoch=link.control_epoch)
    drain(link)
    # Next wire frame will use seq = driver.seq + 1
    next_seq = (link.driver.seq + 1) & 0xFFFF or 1
    device.prime_dedup([next_seq])
    _, res = agent.run([{"type": "click", "x": 0.25, "y": 0.75}], space="norm", timeout_ms=0,
                       control_epoch=link.control_epoch)
    drain(link)
    ticket = agent._tickets[res["ticket"]]
    assert ticket.state == "done"
    assert link.counters["seq_jumps"] >= 1
    assert device.count("DUPLICATE_SUPPRESSED") >= 1
    assert len(device.clicks) == 1
    assert device.clicks[0] == (round(0.25 * 32767), round(0.75 * 32767), 1)


def test_h14_multiframe_item_does_not_replay_frame_zero_on_second_frame_dup():
    link, device = make_link()
    # mouse_rel(dx=200, dy=0) encodes to 2 frames: (127, 0) at seq S1 and (73, 0) at seq S2
    s1 = (link.driver.seq + 1) & 0xFFFF or 1
    s2 = (s1 + 1) & 0xFFFF or 1
    device.prime_dedup([s2])  # ONLY frame 2 collides!
    ticket = enqueue(link, Item("mouse_rel", {"dx": 200, "dy": 0, "buttons": 0}))
    drain(link)
    assert ticket.state == "done"
    assert link.counters["seq_jumps"] == 1
    # Frame 0 (127, 0) must NOT be replayed; total dx must be exactly 200 (not 327!)
    assert device.rel_moves == [(127, 0), (73, 0)]
    assert sum(dx for dx, _ in device.rel_moves) == 200


def test_h14_second_dup_fails_ticket_instead_of_item_ok():
    link, device = make_link()
    # Prime BOTH the initial seq AND the jumped seq (+16384 then +1 from next_seq)
    s1 = (link.driver.seq + 1) & 0xFFFF or 1
    # After encoding s1, driver.seq == s1; jump_seq adds 16384; resequence calls next_seq (+1)
    s2 = (((s1 + 16384) & 0xFFFF or 1) + 1) & 0xFFFF or 1
    # Inject a custom transport that returns DUPLICATE_SUPPRESSED for both s1 and s2
    device.prime_dedup([s1])
    orig_handle = device.handle

    def always_dup(data):
        seq = (data[2] << 8) | data[3]
        cmd = data[4]
        if seq in (s1, s2):
            return [raw_frame(seq, 0x80 | cmd, b"DUPLICATE_SUPPRESSED")]
        return orig_handle(data)

    device.handle = always_dup
    ticket = enqueue(link, Item("key_report", {"mods": 0, "keys": [4]}))
    drain(link)
    assert ticket.state == "failed"
    assert ticket.results[0]["status"] == "failed"
    assert ticket.results[0]["ok"] is False
    assert ("press", 4) not in device.key_events


# ---------------------------------------------------------------------------
# 5. [H15 & M10] FrameBroker cache epoch binding, monotonic freshness & waiter isolation
# ---------------------------------------------------------------------------
class _ControlledRelay:
    def __init__(self, broker: FrameBroker):
        self.broker = broker
        self.conn = broker.register(self)
        self.requests = []
        self.auto_reply = True
        self.payload = JPEG
        broker.hello(self.conn, "viewer", ["frames", "frame_meta_v1"])
        broker.video(self.conn, {"ok": True, "w": 1920, "h": 1080, "source_track_id": "trk-1"})

    def send_text(self, data: str):
        req = json.loads(data)
        self.requests.append(req)
        if self.auto_reply:
            self.deliver(req["id"], self.payload)

    def deliver(self, req_id: int, body: bytes = JPEG, seq: int = 1):
        self.broker.deliver_metadata(self.conn, {
            "id": req_id, "freshness": "fresh", "source_mode": "video",
            "source_track_id": "trk-1", "source_seq": seq, "source_age_ms": 5,
            "capture_ms": 1.0, "encode_ms": 1.0,
            "roi": {"x": 0, "y": 0, "width": 1920, "height": 1080},
        })
        self.broker.deliver_binary(self.conn, FRAME_HEADER.pack(req_id, 640, 360, 1920, 1080, 1) + body)


def test_h15_cache_not_reused_across_control_epoch(monkeypatch):
    agent, link, _ = make_service(monkeypatch)
    relay = _ControlledRelay(agent.frames)
    relay.payload = b"\xff\xd8\xffframe-epoch-1"
    f1, m1 = agent.observe()
    assert f1.data == b"\xff\xd8\xffframe-epoch-1"
    assert len(relay.requests) == 1

    # Same epoch within FRAME_REUSE_S reuses cache
    f1b, _ = agent.observe()
    assert f1b.data == b"\xff\xd8\xffframe-epoch-1"
    assert len(relay.requests) == 1

    # Rotate control_epoch (e.g. pause + resume): MUST NOT reuse pre-epoch frame!
    agent.pause("takeover")
    agent.resume()
    relay.payload = b"\xff\xd8\xffframe-epoch-2"
    f2, m2 = agent.observe()
    assert m2["control_epoch"] != m1["control_epoch"]
    assert len(relay.requests) == 2
    assert f2.data == b"\xff\xd8\xffframe-epoch-2"


def test_h15_older_settle_does_not_overwrite_newer_cached_frame():
    broker = FrameBroker()
    relay = _ControlledRelay(broker)
    relay.auto_reply = False

    res1, res2 = {}, {}
    t1 = threading.Thread(target=lambda: res1.setdefault("f", broker.grab(timeout=2.0)))
    t1.start()
    assert wait_for(lambda: len(relay.requests) == 1)
    id1 = relay.requests[0]["id"]

    t2 = threading.Thread(target=lambda: res2.setdefault("f", broker.grab(timeout=2.0, fresh=True)))
    t2.start()
    assert wait_for(lambda: len(relay.requests) == 2)
    id2 = relay.requests[1]["id"]

    # Deliver NEWER request (#2) first, then OLDER request (#1) late
    relay.deliver(id2, b"\xff\xd8\xffnewer-frame", seq=20)
    t2.join(2)
    relay.deliver(id1, b"\xff\xd8\xffolder-frame", seq=10)
    t1.join(2)
    assert res2["f"].data == b"\xff\xd8\xffnewer-frame"
    assert res1["f"].data == b"\xff\xd8\xffolder-frame"

    # Cached frame must remain the NEWER frame (not overwritten by late #1)
    cached = broker.grab(timeout=0.5)
    assert cached.data == b"\xff\xd8\xffnewer-frame"
    assert len(relay.requests) == 2


def test_m10_short_timeout_coalesced_caller_does_not_abort_longer_waiter():
    broker = FrameBroker()
    relay = _ControlledRelay(broker)
    relay.auto_reply = False

    long_res = {}
    short_err = []

    def long_caller():
        try:
            long_res["frame"] = broker.grab(timeout=2.0)
        except Exception as exc:
            long_res["err"] = exc

    def short_caller():
        try:
            broker.grab(timeout=0.05)
        except AgentError as exc:
            short_err.append(exc)

    t_long = threading.Thread(target=long_caller)
    t_long.start()
    assert wait_for(lambda: len(relay.requests) == 1)
    t_short = threading.Thread(target=short_caller)
    t_short.start()
    t_short.join(2)

    # Short caller timed out, but request must stay alive for long caller
    assert len(short_err) == 1 and short_err[0].code == "no_screen"
    assert len(broker._pending) == 1
    assert len(broker._inflight) == 1

    # Now deliver the frame: long caller succeeds!
    relay.deliver(relay.requests[0]["id"], b"\xff\xd8\xffdelivered-for-long")
    t_long.join(2)
    assert "err" not in long_res
    assert long_res["frame"].data == b"\xff\xd8\xffdelivered-for-long"
    assert not broker._pending and not broker._inflight

    # When the SOLE waiter times out, _pending and _inflight are cleanly evicted
    with pytest.raises(AgentError):
        broker.grab(timeout=0.04, fresh=True)
    assert not broker._pending and not broker._inflight


# ---------------------------------------------------------------------------
# 6. [H16] Auto-pause while busy >30s, stop epoch+pause, human release clears _held, atomic epochs
# ---------------------------------------------------------------------------
def test_h16_auto_pause_triggers_while_busy_after_30s(monkeypatch):
    agent, link, _ = make_service(monkeypatch)
    agent.run([{"type": "wait", "ms": 5000}], timeout_ms=0, control_epoch=link.control_epoch)
    assert link.agent_busy()
    # Pretend submission happened 60s ago (> AGENT_ACTIVE_S = 30s) while still busy
    link.last_agent_at = time.monotonic() - 60.0
    st = link.agent_state()
    assert st["busy"] is True
    assert st["active"] is True
    agent.note_human({"op": "kb", "mods": 0, "keys": [4]})
    assert link.agent_paused is True
    assert "operator" in link.pause_reason


def test_h16_stop_rotates_epoch_and_pauses_agent():
    link, _ = make_link()
    old_epoch = link.control_epoch
    t_queued = enqueue(link, Item("noop"), Item("noop"))
    item_in_flight = link._take()
    new_epoch = link.submit({"op": "stop"})
    assert new_epoch and new_epoch != old_epoch
    assert link.control_epoch == new_epoch
    assert link.agent_paused is True
    assert link.pause_reason == "emergency stop"
    assert t_queued.state == "cancelled"
    link._process(item_in_flight)
    drain(link)


def test_h16_human_release_clears_agent_held(monkeypatch):
    agent, link, device = make_service(monkeypatch)
    agent.run([{"type": "key_down", "key": "ctrl"}], timeout_ms=0, control_epoch=link.control_epoch)
    drain(link)
    assert device.keys == {0xE0}
    assert agent._held.mods != 0

    # Human hits release: both note_human and link.submit("release")
    old_epoch = link.control_epoch
    agent.note_human({"op": "release"})
    link.submit({"op": "release"})
    drain(link)
    assert link.control_epoch != old_epoch
    assert device.keys == set()
    assert agent._held.mods == 0 and agent._held.keys == [] and agent._held.buttons == 0

    # Subsequent agent key("a") must NOT re-inject stale Ctrl
    start = len(device.key_events)
    agent.run([{"type": "key", "keys": "a"}], timeout_ms=0, control_epoch=link.control_epoch)
    drain(link)
    assert ("press", 0xE0) not in device.key_events[start:]
    assert ("press", 4) in device.key_events[start:]


def test_h16_atomic_returned_epochs_and_human_buttons_sync(monkeypatch):
    agent, link, _ = make_service(monkeypatch)
    e1 = link.pause_agent("p")
    e2 = link.resume_agent()
    e3 = link.release_agent()
    assert isinstance(e1, str) and isinstance(e2, str) and isinstance(e3, str)
    assert len({e1, e2, e3}) == 3
    assert link.control_epoch == e3

    # Concurrent _human_buttons updates do not race or raise
    errors = []

    def move_spam(btn: int):
        try:
            for _ in range(50):
                agent.note_human({"op": "ma", "x": 0.5, "y": 0.5, "buttons": btn})
        except Exception as exc:
            errors.append(exc)

    t1 = threading.Thread(target=move_spam, args=(0,))
    t2 = threading.Thread(target=move_spam, args=(1,))
    t1.start()
    t2.start()
    t1.join(3)
    t2.join(3)
    assert not errors


# ---------------------------------------------------------------------------
# 7. [H17] WebSocket send timeout & FrameBroker._inflight cleanup
# ---------------------------------------------------------------------------
def test_h17_ws_send_timeout_and_inflight_cleanup():
    # Verify set_send_timeout bounds stalled TCP sends without breaking idle recv
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    cli = socket.create_connection(srv.getsockname(), timeout=2)
    acc, _ = srv.accept()
    try:
        set_send_timeout(acc, 0.15)
        acc.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        cli.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        ws = WebSocket(acc.makefile("rb"), acc.makefile("wb", buffering=0), sock=acc)
        t0 = time.monotonic()
        with pytest.raises(WSClosed):
            for _ in range(500):
                ws.send_binary(b"X" * 65536)
        elapsed = time.monotonic() - t0
        assert elapsed < 2.0, elapsed
        assert ws.closed is True
    finally:
        acc.close()
        cli.close()
        srv.close()

    # Verify FrameBroker.grab() cleans _inflight and _pending on ANY send failure
    for exc_type in (WSClosed, OSError, RuntimeError):
        broker = FrameBroker()

        class _FailingWs:
            def send_text(self, _text):
                raise exc_type("boom")

        cid = broker.register(_FailingWs())
        broker.hello(cid, "viewer", ["frames"])
        broker.video(cid, {"ok": True, "w": 640, "h": 480})
        if exc_type is RuntimeError:
            with pytest.raises(RuntimeError):
                broker.grab(timeout=0.5)
        else:
            with pytest.raises(AgentError) as exc:
                broker.grab(timeout=0.5)
            assert exc.value.code == "no_screen"
        assert not broker._inflight
        assert not broker._pending

    # Verify Hub drops a failed WS without wedging delivery to healthy tabs
    hub = Hub()
    received = []

    class _BadWs:
        def __init__(self):
            self.closed_called = False

        def send_text(self, _text):
            raise WSClosed("send timeout")

        def close(self):
            self.closed_called = True

    class _GoodWs:
        def send_text(self, text):
            received.append(text)

        def close(self):
            pass

    bad, good = _BadWs(), _GoodWs()
    hub.add(bad)
    hub.add(good)
    hub.publish({"t": "notice", "text": "hello"})
    assert wait_for(lambda: len(received) == 1)
    assert bad.closed_called
    assert hub.count() == 1


# ---------------------------------------------------------------------------
# 8. [H19] Respect transport.stream (UDP standalone datagrams)
# ---------------------------------------------------------------------------
def test_h19_udp_datagram_does_not_corrupt_next_packet():
    # PocketHidDriver / FrameParser: truncated length=200 UDP datagram must NOT swallow next datagram
    d = PocketHidDriver(MAP_DATA, {}, 1)
    bad_dgram = bytearray(build_frame(1, 0x90, b"OK"))
    bad_dgram[5] = 200  # truncated: claims 200 bytes
    assert d.feed(bytes(bad_dgram), datagram=True) == []
    assert len(d.parser.buf) == 0
    # Trailing lone sync byte 0xAA in a UDP datagram must NOT stick around
    assert d.feed(b"\x01\x02\xaa", datagram=True) == []
    assert len(d.parser.buf) == 0
    good = build_frame(2, 0x90, b"OK")
    replies = d.feed(good, datagram=True)
    assert [(r.key, r.ok, r.status) for r in replies] == [(2, True, "OK")]

    # Ch9329Driver: truncated length=50 UDP datagram must NOT swallow next datagram
    ch = Ch9329Driver()
    bad_ch = bytes([0x57, 0xAB, 0x00, 0x82, 50, 0x00])  # claims 50 payload bytes
    assert ch.feed(bad_ch, datagram=True) == []
    assert len(ch.buf) == 0
    ok_ch = ch_frame(0x82, b"\x00")
    ch_replies = ch.feed(ok_ch, datagram=True)
    assert [(r.key, r.ok, r.status) for r in ch_replies] == [(2, True, "OK")]

    # End-to-end through Link with stream=False transport
    link, device = make_link()

    class _DatagramTransport(MemoryTransport):
        stream = False

        def __init__(self, dev):
            super().__init__(dev)
            self.injected_garbage = False

        def send(self, data):
            if not self.injected_garbage:
                self.injected_garbage = True
                # Deliver a truncated UDP packet claiming 200 bytes BEFORE the real ACK
                self.replies.append(bytes(bad_dgram))
            super().send(data)

    link.transport = _DatagramTransport(device)
    ticket = enqueue(link, Item("key_report", {"mods": 0, "keys": [4]}))
    drain(link)
    assert ticket.state == "done"
    assert device.keys == {4}


# ---------------------------------------------------------------------------
# 9. [H20] Redact token= in logs & atomic agent-token permissions
# ---------------------------------------------------------------------------
def test_h20_log_message_redacts_token_query_param():
    f = AppFixture()
    records = []

    class _Cap(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("localkvm")
    old_level = logger.level
    cap = _Cap()
    logger.setLevel(logging.DEBUG)
    logger.addHandler(cap)
    try:
        assert wait_for(lambda: f.app.link.status()["state"] == "up")
        ws = f.ws()
        ws.recv_json("hello")
        ws.close()
        # Also test a failed WS upgrade with a token= param
        ws2 = WsClient(f.port, "super_secret_probe_token_123", f.origin)
        ws2.close()
        assert wait_for(lambda: any("token=REDACTED" in r for r in records))
        assert all(f.app.token not in r for r in records)
        assert all("super_secret_probe_token_123" not in r for r in records)
    finally:
        logger.removeHandler(cap)
        logger.setLevel(old_level)
        f.close()


def test_h20_agent_token_atomic_and_owner_only_permissions(tmp_path):
    tok_path = tmp_path / "agent-token"
    tok = load_or_create_token(tok_path)
    assert len(tok) >= 32
    assert load_or_create_token(tok_path) == tok
    assert not list(tmp_path.glob("*.tmp"))
    if os.name == "nt":
        out = subprocess.run(["icacls", str(tok_path)], capture_output=True, text=True, check=True).stdout
        # Must NOT have inherited ACEs "(I)" and must grant access to owner only
        ace_lines = [line.strip() for line in out.splitlines() if ":" in line and "Successfully" not in line]
        assert len(ace_lines) == 1, ace_lines
        assert "(I)" not in ace_lines[0], ace_lines
    else:
        assert stat.S_IMODE(tok_path.stat().st_mode) == 0o600


# ---------------------------------------------------------------------------
# 10. [H26] CommandHistory statuses (ERR_PENDING, ERR_SEQ_COLLISION, ERR_BUSY)
# ---------------------------------------------------------------------------
def test_h26_command_history_statuses_and_fake_parity():
    # Direct CommandHistory parity checks
    hist = CommandHistory(capacity=2)
    peer_a = (1, "127.0.0.1", 5000)
    peer_b = (1, "127.0.0.1", 5001)
    ok1, tok1, _ = hist.begin(peer_a, 10, 0x10, b"\x04")
    assert ok1 and tok1 is not None
    # Exact retry while in-flight -> ERR_PENDING
    assert hist.begin(peer_a, 10, 0x10, b"\x04") == (False, None, "ERR_PENDING")
    # Different cmd/payload on same seq -> ERR_SEQ_COLLISION
    assert hist.begin(peer_a, 10, 0x11, b"\x04") == (False, None, "ERR_SEQ_COLLISION")
    assert hist.begin(peer_a, 10, 0x10, b"\x05") == (False, None, "ERR_SEQ_COLLISION")
    # Different peer has independent history
    ok2, tok2, _ = hist.begin(peer_b, 10, 0x10, b"\x04")
    assert ok2 and tok2 is not None
    # Capacity 2 both pending -> ERR_HISTORY_FULL
    assert hist.begin(peer_a, 11, 0x10, b"\x05") == (False, None, "ERR_HISTORY_FULL")
    # Release slot (ERR_BUSY) frees it without poisoning
    assert hist.release(tok2) is True
    ok3, tok3, _ = hist.begin(peer_b, 10, 0x10, b"\x04")
    assert ok3 and tok3 is not None
    # Cancel pending marks ERR_CANCELLED
    hist.cancel_pending()
    assert hist.finish(tok1, "OK") is False
    assert hist.begin(peer_a, 10, 0x10, b"\x04") == (False, None, "ERR_CANCELLED")


def test_h26_link_err_pending_retries_same_seq():
    class _RetryConfig(MemoryConfig):
        def timing(self):
            return dict(DEFAULTS["timing"], max_retries=3, ack_timeout_ms=200)

    link = Link(_RetryConfig(), lambda _: None)
    device = FakeEsp32(NAMES, use_history=True)
    link.driver = PocketHidDriver(copy.deepcopy(MAP_DATA), {}, 100)
    link.agent_enabled = True

    next_seq = 101
    # Seed seq 101 as currently in-flight pending for KEY_PRESS(0x04)
    tok = device.prime_history(next_seq, 0x10, b"\x04", pending=True)
    seen_seqs = []

    class _PendingTransport(MemoryTransport):
        def send(self, data):
            seq = (data[2] << 8) | data[3]
            seen_seqs.append(seq)
            if len(seen_seqs) == 2:
                # Command completes between attempt 0 (ERR_PENDING) and attempt 1
                device.cmd_history.finish(tok, "OK")
            super().send(data)

    link.transport = _PendingTransport(device)
    ticket = enqueue(link, Item("key_report", {"mods": 0, "keys": [4]}))
    drain(link)
    assert ticket.state == "done"
    assert seen_seqs == [101, 101]  # retried exact SAME seq, did NOT jump_seq
    assert link.counters["seq_jumps"] == 0
    assert link.counters["retransmits"] == 1
    assert device.count("ERR_PENDING") == 1


def test_h26_link_err_seq_collision_triggers_jump_seq():
    link, _ = make_link()
    device = FakeEsp32(NAMES, use_history=True)
    link.transport = MemoryTransport(device)
    next_seq = (link.driver.seq + 1) & 0xFFFF or 1
    # Earlier session used next_seq for a DIFFERENT command (PING)
    device.prime_history(next_seq, 0x01, b"", status="OK", pending=False)

    ticket = enqueue(link, Item("key_report", {"mods": 0, "keys": [4]}))
    drain(link)
    assert ticket.state == "done"
    assert device.count("ERR_SEQ_COLLISION") == 1
    assert link.counters["seq_jumps"] == 1
    assert device.keys == {4}


def test_h26_link_err_busy_releases_slot_and_retry_succeeds():
    class _RetryConfig(MemoryConfig):
        def timing(self):
            return dict(DEFAULTS["timing"], max_retries=4, ack_timeout_ms=200)

    link = Link(_RetryConfig(), lambda _: None)
    device = FakeEsp32(NAMES, use_history=True)
    device.busy_remaining = 2  # first 2 attempts return ERR_BUSY and release the history slot
    link.driver = PocketHidDriver(copy.deepcopy(MAP_DATA), {}, 200)
    link.transport = MemoryTransport(device)
    link.agent_enabled = True

    ticket = enqueue(link, Item("key_report", {"mods": 0, "keys": [4]}))
    drain(link)
    assert ticket.state == "done"
    assert device.count("ERR_BUSY") == 2
    assert link.counters["seq_jumps"] == 0  # retried same seq, not jumped
    assert device.keys == {4}
    assert device.seqs == [201]


# ---------------------------------------------------------------------------
# 11. [Mediums & Lows] M1, M2, M3, M7, M9, M11, L2, L4, protocol/_readme
# ---------------------------------------------------------------------------
def test_m1_concurrent_apply_config_status_and_describe(tmp_path):
    map_p = tmp_path / "map.json"
    map_p.write_text(json.dumps(MAP_DATA), encoding="utf-8")
    cfg = Config(tmp_path / "config.json")
    cfg.update({"map_file": str(map_p), "firmware_dir": ""})
    link = Link(cfg, lambda _: None, tmp_path / "state.json")
    stop = threading.Event()
    errors = []

    def writer():
        try:
            for _ in range(40):
                with link._cv:
                    link.rtts.append(1.5)
                link._apply_config()
        except Exception as exc:
            errors.append(exc)
        finally:
            stop.set()

    def reader():
        try:
            while not stop.is_set():
                link.status()
                link.describe()
        except Exception as exc:
            errors.append(exc)

    t_w = threading.Thread(target=writer)
    readers = [threading.Thread(target=reader) for _ in range(3)]
    for r in readers:
        r.start()
    t_w.start()
    t_w.join(10)
    for r in readers:
        r.join(5)
    assert not errors


def test_m2_refresh_held_checks_exchange_return(monkeypatch):
    link, device = make_link()
    enqueue(link, Item("key_report", {"mods": 0, "keys": [4]}))
    drain(link)
    assert device.keys == {4}
    item = Item("key_report", source="agent", control_epoch=link.control_epoch)

    # Timeout: must NOT advance last_hid_send and MUST flag _resync_needed
    link.driver.last_feed = 0.0
    link.last_hid_send = 123.0
    link._resync_needed = False
    monkeypatch.setattr(link, "_exchange", lambda frame, it: ("timeout", ""))
    assert link._refresh_held(item) is False
    assert link.last_hid_send == 123.0
    assert link._resync_needed is True

    # Rejected (KILLED): must clear held state, forget driver state, and return False
    link.driver.last_feed = 0.0
    link.last_hid_send = 123.0
    monkeypatch.setattr(link, "_exchange", lambda frame, it: ("rejected", "KILLED"))
    assert link._refresh_held(item) is False
    assert link.last_hid_send == 123.0
    assert link.held_kb == {"mods": 0, "keys": []}
    assert link.held_mouse["buttons"] == 0
    assert link.driver.kb == set()


def test_m3_pockethid_flushes_pending_before_key_report_and_wheel():
    clock = [1000.0]
    with mock.patch.object(pockethid, "time", types.SimpleNamespace(monotonic=lambda: clock[0])):
        # Pending press flushed before key_report
        d1 = PocketHidDriver(MAP_DATA, {}, 1)
        d1.encode("mouse_abs", x=0.5, y=0.5, buttons=0)
        assert d1.encode("mouse_abs", x=0.5, y=0.5, buttons=1) == []
        assert d1.pending == 1
        frames = d1.encode("key_report", mods=0, keys=[4])
        assert [(f.data[4], f.data[6:-4]) for f in frames] == [(0x21, b"\x01\x01"), (0x10, b"\x04")]
        assert d1.pending == 0 and d1.btn == 1

        # Pending press flushed before wheel
        d2 = PocketHidDriver(MAP_DATA, {}, 1)
        d2.encode("mouse_abs", x=0.5, y=0.5, buttons=0)
        assert d2.encode("mouse_abs", x=0.5, y=0.5, buttons=2) == []
        assert d2.pending == 2
        frames = d2.encode("wheel", v=-3, h=0, buttons=2)
        assert [(f.data[4], f.data[6:-4]) for f in frames] == [(0x21, b"\x02\x01"), (0x23, b"\xfd")]
        assert d2.pending == 0 and d2.btn == 2


def test_m7_take_sets_current_atomically_closing_busy_gap():
    link, _ = make_link()
    enqueue(link, Item("noop"))
    item = link._take()
    # Immediately after _take() and BEFORE _process(), agent_busy() must STILL be True!
    assert item is not None
    assert link._current is item
    assert link.agent_busy() is True
    link._process(item)
    assert link._current is None
    assert link.agent_busy() is False

    # Pre-cancelled item early-return in _process() must ALSO clear _current!
    t2 = enqueue(link, Item("noop"))
    item2 = link._take()
    assert link._current is item2
    t2.item_failed(0, "cancelled", "cancelled early", state="cancelled")
    link._process(item2)
    assert link._current is None
    assert link.agent_busy() is False


def test_m9_pockethid_populates_unresolved():
    # No header ints: CMD_* names fall back and are listed in unresolved
    d_no_hdr = PocketHidDriver(MAP_DATA, {}, 1)
    assert "ping (CMD_PING)" in d_no_hdr.unresolved
    assert "ping (CMD_PING)" in d_no_hdr.describe()["unresolved"]
    # Explicit hex entry "release_all": "0x02" is resolved and NOT in unresolved
    assert not any(u.startswith("release_all ") for u in d_no_hdr.unresolved)

    # Full header ints resolve everything -> unresolved is empty
    full_hdr = {
        "CMD_PING": 0x01, "CMD_RELEASE_ALL": 0x02, "CMD_KEY_PRESS": 0x10, "CMD_KEY_RELEASE": 0x11,
        "CMD_MOUSE_MOVE_ABS": 0x20, "CMD_MOUSE_BUTTON": 0x21, "CMD_MOUSE_CLICK": 0x22,
        "CMD_MOUSE_SCROLL": 0x23, "CMD_MOUSE_MOVE_REL": 0x24, "CMD_EMERGENCY_STOP": 0xFF,
    }
    d_ok = PocketHidDriver(MAP_DATA, full_hdr, 1)
    assert d_ok.unresolved == []

    # Bad override is recorded even when fallback succeeds
    d_bad = PocketHidDriver({"firmware": {"ping": "CMD_MISSING", "mouse_click": "0x1FF"}}, full_hdr, 1)
    assert "ping (CMD_MISSING)" in d_bad.unresolved
    assert "mouse_click (0x1FF)" in d_bad.unresolved


def test_m11_head_ws_head_screenshot_and_state_origin():
    h = Harness()
    page = FakePage(h)
    try:
        assert wait_for(lambda: h.app.agent.frames.size() == (1920, 1080))
        # 1) HEAD /ws must be rejected with 405 (never 101 Switching Protocols)
        raw = _raw_http(
            h.port,
            (
                f"HEAD /ws?token={h.app.token} HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{h.port}\r\n"
                f"Origin: http://127.0.0.1:{h.port}\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                "Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii"),
        )
        assert raw.startswith(b"HTTP/1.1 405 "), raw[:120]

        # 2) HEAD /api/agent/v1/screenshot must return 405 without triggering capture or adding observations
        reqs_before = len(page.requests)
        obs_before = len(h.app.agent.observations._items)
        status, headers, body = h.call("HEAD", "/api/agent/v1/screenshot")
        assert status == 405
        assert headers.get("Allow") == "GET"
        assert body == b""
        assert len(page.requests) == reqs_before
        assert len(h.app.agent.observations._items) == obs_before

        # 3) GET /api/state rejects foreign Origin (403) while allowing same-origin & no-Origin
        status, _, _ = h.call("GET", "/api/state", bearer=None,
                              headers={"X-KVM-Token": h.app.token, "Origin": "http://evil.example"})
        assert status == 403
        status, _, _ = h.call("GET", "/api/state", bearer=None,
                              headers={"X-KVM-Token": h.app.token, "Origin": f"http://127.0.0.1:{h.port}"})
        assert status == 200
        status, _, _ = h.call("GET", "/api/state", bearer=None,
                              headers={"X-KVM-Token": h.app.token})
        assert status == 200
    finally:
        page.close()
        h.close()


def test_l2_atomic_state_json_and_threadsafe_ws_close(tmp_path):
    # Atomic state.json write leaves no .tmp files and valid JSON
    state_p = tmp_path / "state.json"
    link = Link(MemoryConfig(), lambda _: None, state_path=state_p)
    link.driver = PocketHidDriver(MAP_DATA, {}, 42)
    link._save_seq(force=True)
    assert json.loads(state_p.read_text(encoding="utf-8")) == {"pockethid_seq": 42}
    assert not list(tmp_path.glob("*.tmp"))

    # Concurrent WebSocket.close() writes exactly ONE OP_CLOSE frame
    buf = io.BytesIO()
    ws = WebSocket(io.BytesIO(), buf)
    barrier = threading.Barrier(8)

    def closer():
        barrier.wait()
        ws.close(1000)

    threads = [threading.Thread(target=closer) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(3)
    expected_close = encode_frame(OP_CLOSE, struct.pack("!H", 1000))
    assert buf.getvalue() == expected_close


def test_l4_openapi_gaps_and_readme_path():
    spec = build_openapi("http://127.0.0.1:8766/")
    # drag from/to on both /actions and /drag
    action_props = spec["paths"]["/actions"]["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]["actions"]["items"]["properties"]
    drag_props = spec["paths"]["/drag"]["post"]["requestBody"]["content"]["application/json"]["schema"]["properties"]
    for props in (action_props, drag_props):
        assert "from" in props and "to" in props
        assert props["from"]["minItems"] == 2 and props["to"]["maxItems"] == 2

    # pause reason
    pause_schema = spec["paths"]["/pause"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert "reason" in pause_schema["properties"]

    # max_width minimum: 0
    params = {p["name"]: p for p in spec["paths"]["/screenshot"]["get"]["parameters"]}
    assert params["max_width"]["schema"]["minimum"] == 0

    # 409 response includes result schema via anyOf
    r409 = spec["paths"]["/actions"]["post"]["responses"]["409"]["content"]["application/json"]["schema"]
    assert "anyOf" in r409 and len(r409["anyOf"]) == 2
    assert any("ticket" in branch.get("properties", {}) for branch in r409["anyOf"])

    # protocol/pockethid_map.json _readme path fixed
    shipped = json.loads((APP_DIR / "protocol" / "pockethid_map.json").read_text(encoding="utf-8"))
    readme_text = "\n".join(shipped["_readme"])
    assert "C:\\POCKETHID\\" not in readme_text
    assert "firmware/esp32s3_hid" in readme_text
