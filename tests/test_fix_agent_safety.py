"""Regression tests for agent-safety fixes (H1-H6, H10, H12, MED-1..14, LOW-3/6).

Uses synthetic fixtures, loopback sockets, and fake clients only: no real screen
capture, no hardware HID input, no external network calls, and no credential reads.
"""
from __future__ import annotations

import asyncio
from collections import deque
import csv
import ctypes
import importlib
import io
import json
import os
import socket
import sqlite3
import struct
import subprocess
import sys
import threading
import urllib.request
from types import SimpleNamespace

import pytest
from PIL import Image

from agent_kit import (
    action_safety,
    agentic_server,
    approval_review,
    autopilot as autopilot_mod,
    diagnose,
    driver as driver_mod,
    http_transport,
    kvm_client,
    mcp_server,
    memory,
    observation,
    overlay_review,
    typing_secrets,
)
from agent_kit.grounding_client import GroundingClient, GroundingConfig
from agent_kit.kvm_client import LocalKVMError, Screenshot
from agent_kit.mcp_server import McpServer
from agent_kit.perception import Detection, PerceptionEngine


# --------------------------------------------------------------------------- helpers
def _png_bytes(size=(40, 30)):
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, format="PNG")
    return buf.getvalue()


def _shot(*, obs_id="obs-1", epoch="ep-1", gen="gen-1", freshness="fresh", size=(40, 30)):
    data = _png_bytes(size)
    return Screenshot(
        data=data,
        mime="image/png",
        image_w=size[0],
        image_h=size[1],
        screen_w=size[0],
        screen_h=size[1],
        age_ms=5.0,
        observation_id=obs_id,
        control_epoch=epoch,
        source_generation=gen,
        freshness=freshness,
    )


class _StubClient:
    layout = "us"

    def __init__(self, *, epoch="ep-1", freshness="fresh"):
        self.epoch = epoch
        self.freshness = freshness
        self.obs_counter = 0
        self.calls = []
        self.paused = False

    def status(self):
        return {
            "ok": True,
            "agent": {"enabled": True, "paused": self.paused, "killed": False, "control_epoch": self.epoch},
            "link": {"state": "up", "hid": True, "killed": False},
            "screen": {"available": True, "width": 40, "height": 30},
            "limits": {"max_text_chars": 10000},
            "typing": {"default_layout": "us", "layouts": ["us", "fr"]},
            "capabilities": {"observations": True, "regions": True, "request_lookup": True},
        }

    def local_state(self):
        return self.status()

    def screenshot(self, **kwargs):
        self.obs_counter += 1
        return _shot(obs_id=f"obs-{self.obs_counter}", epoch=self.epoch, freshness=self.freshness)

    def click(self, *args, **kwargs):
        self.calls.append(("click", args, kwargs))
        return {"ok": True, "status": "done", "ticket": 1, "outcome_known": True,
                "input_acknowledged": True, "request_id": kwargs.get("request_id", "req-1")}

    def type_text(self, text, **kwargs):
        self.calls.append(("type_text", text, kwargs))
        return {"ok": True, "status": "done", "ticket": 2, "outcome_known": True,
                "input_acknowledged": True, "request_id": kwargs.get("request_id", "req-2")}

    def pause(self, reason=""):
        self.paused = True
        self.calls.append(("pause", reason))
        return self.status()

    def resume(self):
        self.paused = False
        self.calls.append(("resume",))
        return self.status()

    def release(self):
        self.calls.append(("release",))
        return self.status()


def _fixed_perception():
    return PerceptionEngine(detector=lambda img: [Detection("Save", (4, 4, 24, 16), 0.99)])


def _http_post(port, token, payload, *, timeout=5.0, raw_body=None):
    body = raw_body if raw_body is not None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/mcp",
        data=body,
        headers={
            "Host": f"127.0.0.1:{port}",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Content-Length": str(len(body)),
        },
        method="POST",
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        raw = resp.read()
        return resp.status, (json.loads(raw.decode("utf-8")) if raw else None)


def _token_file(tmp_path, value="t" * 40):
    path = tmp_path / "http.token"
    path.write_text(value + "\n", encoding="ascii")
    return path, value


# --------------------------------------------------------------------------- 1. H1 / MED-14 (HTTP + MCP)
def test_http_single_flight_action_and_read_slots(tmp_path):
    token_path, token = _token_file(tmp_path)
    action_entered = threading.Event()
    action_release = threading.Event()
    read_entered = threading.Event()
    read_release = threading.Event()
    handled = []

    class FakeMcp:
        def __init__(self):
            self._state_lock = threading.Lock()
            self.active_request = None

        def is_action_request(self, msg):
            return msg.get("method") == "tools/call" and msg.get("params", {}).get("name") == "act"

        def is_read_request(self, msg):
            return msg.get("method") == "tools/call" and msg.get("params", {}).get("name") == "observe"

        def handle(self, msg):
            handled.append(msg["id"])
            name = msg.get("params", {}).get("name")
            if name == "act":
                action_entered.set()
                action_release.wait(5)
            elif name == "observe":
                read_entered.set()
                read_release.wait(5)
            return {"jsonrpc": "2.0", "id": msg["id"], "result": {"ok": True}}

    listener = http_transport.create_http_server(FakeMcp(), bind="127.0.0.1", port=0, token=token_path)
    port = listener.server_port
    thread = threading.Thread(target=listener.serve_forever, daemon=True)
    thread.start()
    try:
        out = {}
        t1 = threading.Thread(
            target=lambda: out.setdefault("a1", _http_post(port, token, {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "act"}}))
        )
        t1.start()
        assert action_entered.wait(2.0)

        # Second concurrent action is rejected with -32600 without invoking handle().
        status, body = _http_post(port, token, {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "act"}})
        assert status == 200
        assert body["id"] == 2
        assert body["error"]["code"] == -32600
        assert "Another action" in body["error"]["message"]
        assert 2 not in handled

        # A read can run concurrently with an action, but a second read is rejected.
        t_read = threading.Thread(
            target=lambda: out.setdefault("r1", _http_post(port, token, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "observe"}}))
        )
        t_read.start()
        assert read_entered.wait(2.0)

        status, body = _http_post(port, token, {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "observe"}})
        assert status == 200
        assert body["error"]["code"] == -32600
        assert "Another read" in body["error"]["message"]
        assert 4 not in handled

        # Non-action/non-read request (tools/list) succeeds concurrently.
        status, body = _http_post(port, token, {"jsonrpc": "2.0", "id": 5, "method": "tools/list"})
        assert status == 200 and body["result"] == {"ok": True}

        action_release.set()
        read_release.set()
        t1.join(3)
        t_read.join(3)
        assert out["a1"][1]["result"] == {"ok": True}
        assert out["r1"][1]["result"] == {"ok": True}

        # Sequential action succeeds once slot is released.
        status, body = _http_post(port, token, {"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "act"}})
        assert status == 200 and body["result"] == {"ok": True}
    finally:
        action_release.set()
        read_release.set()
        listener.shutdown()
        listener.server_close()
        thread.join(2)


def test_http_notifications_cancelled_triggers_server_cancel(tmp_path):
    token_path, token = _token_file(tmp_path)
    entered = threading.Event()
    cancelled = threading.Event()
    client = _StubClient()
    server = McpServer(client, legacy=True, protocol_compatibility=True)
    server.protocol = "2025-03-26"
    server.initialized = True
    server.ready = True

    orig_click = client.click

    def blocking_click(*args, **kwargs):
        entered.set()
        cancelled.wait(3.0)
        return orig_click(*args, **kwargs)

    client.click = blocking_click
    cancel_calls = []

    def track_cancel():
        cancel_calls.append(1)
        cancelled.set()
        return McpServer.cancel(server)

    server.cancel = track_cancel
    listener = http_transport.create_http_server(server, bind="127.0.0.1", port=0, token=token_path)
    port = listener.server_port
    thread = threading.Thread(target=listener.serve_forever, daemon=True)
    thread.start()
    try:
        t1 = threading.Thread(
            target=lambda: _http_post(
                port, token,
                {"jsonrpc": "2.0", "id": 77, "method": "tools/call",
                 "params": {"name": "click", "arguments": {"x": 10, "y": 10, "space": "percent"}}},
            )
        )
        t1.start()
        assert entered.wait(2.0)

        # Wrong type/value must NOT trigger cancel.
        status, body = _http_post(
            port, token,
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": "77"}},
        )
        assert status == 204 and body is None
        assert cancel_calls == []

        # Exact active requestId triggers cancel.
        status, body = _http_post(
            port, token,
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 77}},
        )
        assert status == 204 and body is None
        assert cancelled.wait(2.0)
        assert cancel_calls == [1]
        t1.join(3)
    finally:
        cancelled.set()
        listener.shutdown()
        listener.server_close()
        thread.join(2)


def test_http_shutdown_calls_cancel_and_handles_missing_client(tmp_path, monkeypatch):
    token_path, _ = _token_file(tmp_path)
    cancelled = []

    class ClientlessServer:
        def cancel(self):
            cancelled.append(True)

    monkeypatch.setattr(http_transport._HttpServer, "serve_forever", lambda self: (_ for _ in ()).throw(KeyboardInterrupt()))
    code = http_transport.main(
        ["--bind", "127.0.0.1", "--port", "0", "--http-token-file", str(token_path)],
        server=ClientlessServer(),
    )
    assert code == 130
    assert cancelled == [True]

    cancelled.clear()
    http_transport.serve(ClientlessServer(), bind="127.0.0.1", port=0, token=token_path)
    assert cancelled == [True]


def test_http_wildcard_bind_rejected_and_windows_exclusive_bind(tmp_path):
    token_path, _ = _token_file(tmp_path)
    for bad in ("0.0.0.0", "::", "224.0.0.1"):
        with pytest.raises(ValueError, match="wildcard"):
            http_transport.create_http_server(SimpleNamespace(), bind=bad, port=0, token=token_path)

    if os.name == "nt":
        assert http_transport._HttpServer.allow_reuse_address is False
        first = http_transport.create_http_server(SimpleNamespace(), bind="127.0.0.1", port=0, token=token_path)
        try:
            with pytest.raises(OSError):
                http_transport.create_http_server(SimpleNamespace(), bind="127.0.0.1", port=first.server_port, token=token_path)
        finally:
            first.server_close()


def test_http_single_json_dumps_per_post(tmp_path, monkeypatch):
    token_path, token = _token_file(tmp_path)
    dumps_count = 0
    real_dumps = json.dumps

    def counting_dumps(*args, **kwargs):
        nonlocal dumps_count
        dumps_count += 1
        return real_dumps(*args, **kwargs)

    class EchoMcp:
        def handle(self, msg):
            return {"jsonrpc": "2.0", "id": msg["id"], "result": {"pong": True}}

    raw_req = real_dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}).encode("utf-8")
    listener = http_transport.create_http_server(EchoMcp(), bind="127.0.0.1", port=0, token=token_path)
    port = listener.server_port
    thread = threading.Thread(target=listener.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(http_transport.json, "dumps", counting_dumps)
        status, body = _http_post(port, token, None, raw_body=raw_req)
        assert status == 200 and body["result"] == {"pong": True}
        assert dumps_count == 1
    finally:
        listener.shutdown()
        listener.server_close()
        thread.join(2)


def test_http_bounded_concurrency_returns_503(tmp_path, monkeypatch):
    token_path, token = _token_file(tmp_path)
    entered = threading.Event()
    release = threading.Event()

    class SlowMcp:
        def handle(self, msg):
            entered.set()
            release.wait(3)
            return {"jsonrpc": "2.0", "id": msg["id"], "result": {}}

    monkeypatch.setattr(http_transport, "MAX_CONCURRENT_REQUESTS", 1)
    listener = http_transport.create_http_server(SlowMcp(), bind="127.0.0.1", port=0, token=token_path)
    port = listener.server_port
    thread = threading.Thread(target=listener.serve_forever, daemon=True)
    thread.start()
    try:
        t1 = threading.Thread(target=lambda: _http_post(port, token, {"jsonrpc": "2.0", "id": 1, "method": "ping"}))
        t1.start()
        assert entered.wait(2.0)

        with socket.create_connection(("127.0.0.1", port), timeout=2.0) as sock:
            sock.sendall(b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 2\r\n\r\n{}")
            raw = sock.recv(4096)
        assert raw.startswith(b"HTTP/1.1 503 ")
        header_part, _, body_part = raw.partition(b"\r\n\r\n")
        assert f"Content-Length: {len(body_part)}".encode("ascii") in header_part
        assert json.loads(body_part.decode("utf-8"))["error"] == "Too many concurrent requests"

        release.set()
        t1.join(3)
    finally:
        release.set()
        listener.shutdown()
        listener.server_close()
        thread.join(2)


def test_control_resume_serialized_against_input_busy(tmp_path):
    client = _StubClient()
    server = agentic_server.AgenticMcpServer(
        client,
        perception=_fixed_perception(),
        approvals=action_safety.ApprovalStore(tmp_path / "approvals.sqlite"),
    )
    with server._marks_lock:
        server._input_busy = True
    try:
        res = server.call_tool({"name": "control", "arguments": {"command": "resume"}})
        assert res["isError"] is True
        assert "input is executing" in res["content"][0]["text"]
        assert ("resume",) not in client.calls

        # Priority pause is still permitted while input is busy.
        pause_res = server.call_tool({"name": "control", "arguments": {"command": "pause"}})
        assert pause_res["isError"] is False
    finally:
        with server._marks_lock:
            server._input_busy = False


# --------------------------------------------------------------------------- 2. H2 / MED-4 / MED-5 (action_safety)
def test_expired_approval_cannot_resurrect_on_wall_clock_rollback(tmp_path):
    now = [100.0]
    store = action_safety.ApprovalStore(tmp_path / "approvals.sqlite", clock=lambda: now[0], ttl_seconds=10)
    cmd = {"action": "click", "mark_id": 1}
    req = store.request(cmd, ["risk"])
    aid, digest = req["approval_id"], req["action_digest"]

    # Expire and scrub.
    now[0] = 120.0
    assert store.inspect(aid)["status"] == "expired"
    with sqlite3.connect(store.path) as db:
        row = db.execute(
            "SELECT status, action, reasons, review_image, review_metadata FROM approvals WHERE id = ?",
            (aid,),
        ).fetchone()
    assert row == ("expired", "null", "[]", None, None)

    # Roll wall clock backward before original expires timestamp.
    now[0] = 105.0
    with pytest.raises(action_safety.SafetyError, match="expired"):
        store.approve(aid, digest)
    with pytest.raises(action_safety.SafetyError, match="expired"):
        store.consume(aid, cmd)

    # Same check for an already-approved record that expires and gets scrubbed.
    cmd2 = {"action": "click", "mark_id": 2}
    req2 = store.request(cmd2, ["risk"])
    aid2, digest2 = req2["approval_id"], req2["action_digest"]
    store.approve(aid2, digest2)
    now[0] = 125.0
    assert store.inspect(aid2)["status"] == "expired"
    now[0] = 108.0
    with pytest.raises(action_safety.SafetyError, match="expired"):
        store.consume(aid2, cmd2)


def test_readonly_approval_store_safe_on_expired_rows_and_no_unneeded_updates(tmp_path):
    now = [100.0]
    db_path = tmp_path / "ro.sqlite"
    store = action_safety.ApprovalStore(db_path, clock=lambda: now[0], ttl_seconds=10)
    req = store.request({"action": "click", "mark_id": 1}, ["risk"])
    aid = req["approval_id"]

    # Index on expires exists.
    with sqlite3.connect(db_path) as db:
        indexes = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert "idx_approvals_expires" in indexes

    # Non-expired review_status() poll executes zero UPDATE statements.
    from contextlib import contextmanager
    sql_log = []
    orig_connect = store._connect

    @contextmanager
    def tracing_connect():
        with orig_connect() as conn:
            conn.set_trace_callback(sql_log.append)
            yield conn

    store._connect = tracing_connect
    assert store.review_status(aid)["status"] == "pending"
    assert not any(stmt.strip().upper().startswith("UPDATE") for stmt in sql_log)

    # Read-only store reading an expired row never attempts UPDATE/commit.
    ro = action_safety.ApprovalStore(db_path, read_only=True, clock=lambda: 200.0)
    info = ro.inspect(aid)
    assert info["status"] == "expired"
    assert info["action"] is None and info["reasons"] == []
    assert ro.review_status(aid)["status"] == "expired"
    with pytest.raises(action_safety.SafetyError, match="expired"):
        ro.review(aid)


def test_begin_autonomous_invalid_metadata_maps_to_audit_begin_failed(tmp_path):
    store = action_safety.ApprovalStore(tmp_path / "audit.sqlite")
    with pytest.raises(action_safety.SafetyError, match="^audit_begin_failed$"):
        store.begin_autonomous({"action": "click"}, {"bad": object()})
    with pytest.raises(action_safety.SafetyError, match="^audit_begin_failed$"):
        store.begin_autonomous("not-a-dict", {"session_id": "s", "record_type": "action", "action": "click"})


# --------------------------------------------------------------------------- 3. H3 / MED-7 (_run_goal)
def test_run_goal_records_done_and_finalizes_on_exception_and_clears_proposals(tmp_path, monkeypatch):
    db_path = tmp_path / "goal.sqlite"
    client = _StubClient()
    approvals = action_safety.ApprovalStore(db_path)
    server = agentic_server.AgenticMcpServer(
        client,
        perception=_fixed_perception(),
        approvals=approvals,
        autonomy="full",
        autonomy_max_actions=5,
        autonomy_max_seconds=60,
        engine=True,
        jev=SimpleNamespace(),
    )

    # 1) _invalidate() clears _jev_proposals.
    with server._marks_lock:
        server._jev_proposals["abc"] = ("digest", {"action": "click"}, 0.0)
    server._invalidate()
    assert server._jev_proposals == {}

    # 1b) Missing plan returns structured invalid_plan without KeyError.
    missing_plan = server.call_tool({"name": "run", "arguments": {"goal": "click Save"}})
    assert missing_plan["isError"] is True
    assert missing_plan["structuredContent"]["code"] == "invalid_plan"

    # 2) Successful goal records status="done" (not "failed") in autonomous_actions.
    class DonePilot:
        def __init__(self, *args, **kwargs):
            pass

        def run(self, goal, plan, *, max_steps=8, profile=None, cancelled=None, admit=None, mode="execute"):
            assert plan == ["click Save"]
            assert admit(1) is None
            return {"ok": True, "state": "done", "reason": "done", "steps": [], "inputs": 1,
                    "reports": 1, "blockers": []}

    monkeypatch.setattr(autopilot_mod, "Autopilot", DonePilot)
    res = server.call_tool({"name": "run", "arguments": {"goal": "click Save", "plan": ["click Save"]}})
    assert res["isError"] is False
    assert res["structuredContent"]["state"] == "done"
    with sqlite3.connect(db_path) as db:
        rows = db.execute("SELECT status, outcome FROM autonomous_actions WHERE record_type='action'").fetchall()
    assert rows == [("done", "input_acknowledged")]

    # 3) Unexpected exception inside pilot finalizes the audit row (never left in_flight).
    class CrashPilot:
        def __init__(self, *args, **kwargs):
            pass

        def run(self, goal, plan, **kwargs):
            raise RuntimeError("synthetic-pilot-crash")

    monkeypatch.setattr(autopilot_mod, "Autopilot", CrashPilot)
    res2 = server.call_tool({"name": "run", "arguments": {"goal": "click Crash", "plan": ["click Crash"]}})
    assert res2["isError"] is True
    with sqlite3.connect(db_path) as db:
        rows = db.execute(
            "SELECT status, outcome FROM autonomous_actions WHERE record_type='action' ORDER BY id"
        ).fetchall()
    assert rows[-1] == ("failed", "aborted_before_dispatch")
    assert all(status != "in_flight" for status, _ in rows)


def test_run_goal_budget_latch_and_audit_finalize_failed_propagation(tmp_path, monkeypatch):
    db_path = tmp_path / "goal_budget.sqlite"
    client = _StubClient()
    approvals = action_safety.ApprovalStore(db_path)
    server = agentic_server.AgenticMcpServer(
        client,
        perception=_fixed_perception(),
        approvals=approvals,
        autonomy="full",
        autonomy_max_actions=1,
        autonomy_max_seconds=60,
        engine=True,
        jev=SimpleNamespace(),
    )
    server._autonomy_actions_admitted = 1

    # Force record_autonomy_event failure to check audit_finalize_failed propagation.
    monkeypatch.setattr(
        approvals,
        "record_autonomy_event",
        lambda *a, **kw: (_ for _ in ()).throw(action_safety.SafetyError("audit_finalize_failed")),
    )

    class NoopPilot:
        def __init__(self, *args, **kwargs):
            pass

        def run(self, *args, **kwargs):
            raise AssertionError("pilot should not run when pre-check fails")

    monkeypatch.setattr(autopilot_mod, "Autopilot", NoopPilot)
    res = server.call_tool({"name": "run", "arguments": {"goal": "click Save", "plan": ["click Save"]}})
    assert res["isError"] is True
    structured = res["structuredContent"]
    assert structured["code"] == "autonomy_budget_exhausted"
    assert {"code": "audit_finalize_failed"} in structured.get("blockers", [])


def test_run_goal_holds_input_busy_across_proposal_and_admit_latches_pause(tmp_path, monkeypatch):
    # 1) Review mode holds _input_busy across _register_jev_proposal and releases afterward.
    client = _StubClient()
    approvals = action_safety.ApprovalStore(tmp_path / "goal_prop.sqlite")
    server = agentic_server.AgenticMcpServer(
        client,
        perception=_fixed_perception(),
        approvals=approvals,
        engine=True,
        jev=SimpleNamespace(),
    )
    observed_busy = []
    orig_register = server._register_jev_proposal

    def spy_register(*args, **kwargs):
        observed_busy.append(server._input_busy)
        return orig_register(*args, **kwargs)

    monkeypatch.setattr(server, "_register_jev_proposal", spy_register)

    class ProposePilot:
        def __init__(self, adapter, *args, **kwargs):
            self.adapter = adapter

        def run(self, goal, plan, **kwargs):
            self.adapter.frame()
            return {
                "ok": False, "state": "handed_back", "reason": "proposal",
                "proposal": {"operation": "KEY", "combo": "enter"},
                "observation": {"observation_id": self.adapter.shot.observation_id},
                "steps": [], "inputs": 0, "reports": 0, "blockers": [],
            }

    monkeypatch.setattr(autopilot_mod, "Autopilot", ProposePilot)
    res = server.call_tool({"name": "run", "arguments": {"goal": "press enter", "plan": ["press enter"]}})
    assert observed_busy == [True]
    assert server._input_busy is False
    assert res["structuredContent"]["code"] == "approval_required"
    assert len(server._jev_proposals) == 1

    # 2) Full mode admit() with count > remaining latches autonomy pause.
    client2 = _StubClient()
    approvals2 = action_safety.ApprovalStore(tmp_path / "goal_admit.sqlite")
    server2 = agentic_server.AgenticMcpServer(
        client2,
        perception=_fixed_perception(),
        approvals=approvals2,
        autonomy="full",
        autonomy_max_actions=2,
        engine=True,
        jev=SimpleNamespace(),
    )
    admit_returns = []

    class GreedyPilot:
        def __init__(self, *args, **kwargs):
            pass

        def run(self, goal, plan, *, admit=None, **kwargs):
            admit_returns.append(admit(5))
            return {"ok": False, "state": "failed", "reason": "autonomy_budget_exhausted",
                    "steps": [], "inputs": 0, "reports": 0, "blockers": [{"code": "autonomy_budget_exhausted"}]}

    monkeypatch.setattr(autopilot_mod, "Autopilot", GreedyPilot)
    res2 = server2.call_tool({"name": "run", "arguments": {"goal": "big", "plan": ["step"]}})
    assert admit_returns == ["autonomy_budget_exhausted"]
    assert server2._autonomy_stop_reason == "max_actions"
    assert any(call[0] == "pause" for call in client2.calls)
    assert res2["structuredContent"]["stop_reason"] == "max_actions"


# --------------------------------------------------------------------------- 4. H4 / MED-6 / MED-8 (agentic_server)
def test_mistyped_or_premature_approval_id_preserves_observation(tmp_path):
    client = _StubClient()
    store = action_safety.ApprovalStore(tmp_path / "keep_obs.sqlite")
    server = agentic_server.AgenticMcpServer(client, perception=_fixed_perception(), approvals=store)

    obs = server.call_tool({"name": "observe", "arguments": {}})
    assert obs["isError"] is False
    obs_id = obs["structuredContent"]["observation_id"]

    # Propose action -> pending approval.
    prop = server.call_tool({
        "name": "act",
        "arguments": {"observation_id": obs_id, "action": "click", "mark_id": 1},
    })
    assert "approval" in prop["structuredContent"]
    aid = prop["structuredContent"]["approval"]["approval_id"]
    digest = prop["structuredContent"]["approval"]["action_digest"]

    # 1) Mistyped approval_id fails without invalidating the observation.
    bad = server.call_tool({
        "name": "act",
        "arguments": {"observation_id": obs_id, "action": "click", "mark_id": 1, "approval_id": "f" * 32},
    })
    assert bad["isError"] is True

    # 2) Premature (not yet approved) approval_id fails without invalidating the observation.
    premature = server.call_tool({
        "name": "act",
        "arguments": {"observation_id": obs_id, "action": "click", "mark_id": 1, "approval_id": aid},
    })
    assert premature["isError"] is True

    # 3) Approve and execute with the SAME observation_id — succeeds without re-observing!
    store.approve(aid, digest)
    ok = server.call_tool({
        "name": "act",
        "arguments": {"observation_id": obs_id, "action": "click", "mark_id": 1, "approval_id": aid},
    })
    assert ok["isError"] is False
    assert ok["structuredContent"]["ok"] is True


def test_run_program_save_error_and_missing_optional_keys_preserve_execution(tmp_path, monkeypatch):
    client = _StubClient()
    store = action_safety.ApprovalStore(tmp_path / "prog.sqlite")
    save_dir = tmp_path / "saved"
    save_dir.mkdir()
    server = agentic_server.AgenticMcpServer(
        client,
        perception=_fixed_perception(),
        approvals=store,
        autonomy="full",
        engine=True,
        workflow_save_dir=save_dir,
    )

    def stub_run(program, **kwargs):
        # Intentionally omit "timings" and "text_fast_path" keys.
        return {
            "ok": True, "state": "done", "statements": 1, "executed": 1, "inputs": 1,
            "reports": 2, "transport": "fake", "elapsed_ms": 1.0, "reads": {},
            "checkpoints": [], "replay_permitted": False, "application_success": "unverified",
            "failed_line": 0, "code": None, "needs_model": False, "screen_text": [], "blockers": [],
        }

    monkeypatch.setattr(server.engine, "run", stub_run)

    # 1) Missing optional keys ("timings", "text_fast_path") with summary=True do not raise KeyError.
    res_ok = server.call_tool({
        "name": "run",
        "arguments": {"script": "KEY enter", "summary": True},
    })
    assert res_ok["isError"] is False
    assert res_ok["structuredContent"]["ok"] is True
    assert res_ok["structuredContent"]["inputs"] == 1

    # 2) OSError in save_as maps to workflow_save_failed while preserving committed execution counts.
    monkeypatch.setattr(server.engine.library, "save_as", lambda **kw: (_ for _ in ()).throw(OSError("disk full")))
    res_err = server.call_tool({
        "name": "run",
        "arguments": {"script": "KEY enter", "save_as": "demo", "summary": True},
    })
    assert res_err["isError"] is True
    structured = res_err["structuredContent"]
    assert structured["code"] == "workflow_save_failed"
    assert structured["executed"] == 1 and structured["inputs"] == 1 and structured["reports"] == 2


def test_call_tool_secret_warning_not_duplicated_and_legacy_omits_structured_content(tmp_path):
    client = _StubClient()
    store = action_safety.ApprovalStore(tmp_path / "secret_warn.sqlite")

    class FakeResolver:
        def version(self, name):
            return "0123456789abcdef"

        def resolve(self, name):
            return typing_secrets.SecretSnapshot("synthetic-pw", "0123456789abcdef")

    server = agentic_server.AgenticMcpServer(
        client,
        perception=_fixed_perception(),
        approvals=store,
        autonomy="full",
        typing_secret_names=frozenset(["demo"]),
        secret_resolver=FakeResolver(),
    )
    obs = server.call_tool({"name": "observe", "arguments": {}})
    obs_id = obs["structuredContent"]["observation_id"]

    # Modern protocol: includes structuredContent and emits warning text block ONCE (no duplicate).
    server.protocol = mcp_server.LATEST_PROTOCOL
    modern = server.call_tool({
        "name": "act",
        "arguments": {"observation_id": obs_id, "action": "type_text", "text": "{{secret:demo}}"},
    })
    assert modern["isError"] is False
    assert "structuredContent" in modern
    warn_msg = typing_secrets.OBSERVATION_WARNING["message"]
    assert sum(warn_msg in b.get("text", "") for b in modern["content"]) == 1

    # Legacy 2025-03-26 protocol: omits structuredContent and still includes warning once.
    obs2 = server.call_tool({"name": "observe", "arguments": {}})
    obs2_id = obs2["structuredContent"]["observation_id"]
    server.protocol = "2025-03-26"
    legacy = server.call_tool({
        "name": "act",
        "arguments": {"observation_id": obs2_id, "action": "type_text", "text": "{{secret:demo}}"},
    })
    assert legacy["isError"] is False
    assert "structuredContent" not in legacy
    assert sum(warn_msg in b.get("text", "") for b in legacy["content"]) == 1


def test_capture_autonomy_stop_does_not_conflate_with_grounding_expired(tmp_path):
    client = _StubClient()
    store = action_safety.ApprovalStore(tmp_path / "ground.sqlite")
    config = GroundingConfig(endpoint_url="http://localhost:8080/v1/chat/completions", model="synthetic-model")
    grounding = GroundingClient(
        config,
        transport=lambda req, timeout: json.dumps(
            {"choices": [{"finish_reason": "stop", "message": {"content": '{"point_2d":[400,400],"label":"Save"}'}}]}
        ).encode(),
    )
    server = agentic_server.AgenticMcpServer(
        client,
        perception=_fixed_perception(),
        approvals=store,
        autonomy="full",
        grounding=grounding,
    )
    server._autonomy_stop_reason = "max_actions"
    server._autonomy_budget_reason = "max_actions"
    res = server.call_tool({"name": "observe", "arguments": {"find": "Save button"}})
    data = res["structuredContent"]
    assert data["observation_actionable"] is False
    assert data["grounding"].get("code") != "grounding_observation_expired"
    assert server._marked == {}


def test_check_autonomy_limits_simultaneous_max_actions_and_max_seconds(tmp_path):
    now = [100.0]
    client = _StubClient()
    store = action_safety.ApprovalStore(tmp_path / "limits.sqlite")
    server = agentic_server.AgenticMcpServer(
        client,
        perception=_fixed_perception(),
        approvals=store,
        autonomy="full",
        autonomy_max_actions=1,
        autonomy_max_seconds=5,
    )
    server.clock = lambda: now[0]
    server._autonomy_actions_admitted = 1
    server._autonomy_first_admitted_at = 100.0
    now[0] = 200.0  # Both max_actions AND max_seconds exceeded simultaneously.
    code, event_failed = server._check_autonomy_limits()
    assert code == "autonomy_budget_exhausted"
    assert server._autonomy_stop_reason == "max_actions"
    assert event_failed is False


# --------------------------------------------------------------------------- 5. H5 / H10 (driver.py)
def test_driver_rejects_cleartext_non_loopback_and_pins_localhost(monkeypatch):
    for bad in ("http://192.0.2.1/v1", "http://provider.invalid/v1", "http://[fe80::1%eth0]:8080/v1"):
        with pytest.raises(ValueError):
            driver_mod.validate_endpoint(bad, allow_data_route=bad.split("/")[2])

    assert driver_mod.validate_endpoint("https://192.0.2.1/v1", allow_data_route="192.0.2.1").hostname == "192.0.2.1"

    parts = driver_mod.validate_endpoint("http://localhost:8080/v1")
    assert parts.hostname == "127.0.0.1"
    assert parts.port == 8080

    seen_hosts = []

    class FakeConn:
        def __init__(self, host, port=None, timeout=None):
            seen_hosts.append((host, port))

        def request(self, *args, **kwargs):
            raise TimeoutError("stop")

        def close(self):
            pass

    monkeypatch.setattr(driver_mod.http.client, "HTTPConnection", FakeConn)
    fake_server = SimpleNamespace(specs=[], instructions="")
    drv = driver_mod.Driver(
        fake_server, "http://localhost:8080/v1", "m",
        api_key="k", vision=False, max_steps=1, max_tokens=10000, keep_full=1,
    )
    drv.run("hi")
    assert seen_hosts == [("127.0.0.1", 8080)]


def test_driver_cancels_server_on_ctrl_c_and_stops_same_turn_after_error(monkeypatch):
    cancel_calls = []

    class CancelServer:
        specs = [{"name": "act", "description": "act", "inputSchema": {"type": "object", "properties": {}}}]
        instructions = "sys"

        def __init__(self):
            self.calls = []

        def cancel(self):
            cancel_calls.append(True)

        def call_tool(self, params):
            self.calls.append(params)
            return {"content": [{"type": "text", "text": "failed"}], "isError": True}

    class InterruptConn:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args, **kwargs):
            raise KeyboardInterrupt()

        def close(self):
            pass

    monkeypatch.setattr(driver_mod.http.client, "HTTPConnection", InterruptConn)
    srv = CancelServer()
    drv = driver_mod.Driver(
        srv, "http://127.0.0.1:9/v1", "m",
        api_key="k", vision=False, max_steps=2, max_tokens=10000, keep_full=2,
    )
    out = drv.run("task")
    assert out["state"] == "cancelled"
    assert cancel_calls == [True]

    # Same-turn failure stops dispatching remaining calls while emitting skipped tool replies.
    srv2 = CancelServer()
    drv2 = driver_mod.Driver(
        srv2, "http://127.0.0.1:9/v1", "m",
        api_key="k", vision=False, max_steps=2, max_tokens=10000, keep_full=5,
    )
    calls = [
        {"id": "c1", "type": "function", "function": {"name": "act", "arguments": "{}"}},
        {"id": "c2", "type": "function", "function": {"name": "act", "arguments": "{}"}},
        {"id": "c3", "type": "function", "function": {"name": "act", "arguments": "{}"}},
    ]
    drv2._append_results(calls, deque())
    assert len(srv2.calls) == 1
    assert [m["tool_call_id"] for m in drv2.messages] == ["c1", "c2", "c3"]
    for skipped_msg in drv2.messages[1:]:
        payload = json.loads(skipped_msg["content"])
        assert payload["isError"] is True
        assert "Skipped" in payload["content"][0]["text"]


# --------------------------------------------------------------------------- 6. H6 (typing_secrets)
@pytest.mark.parametrize("bad_secret", ["a\rb", "a\nb", "a\r\nb", "a\ufeffb", "a\ufffeb", "a\0b"])
def test_windows_credential_resolver_rejects_newlines_and_control_chars(bad_secret):
    def make_api(secret_text):
        encoded = secret_text.encode("utf-16-le")
        buf = (ctypes.c_ubyte * len(encoded)).from_buffer_copy(encoded)
        cred = typing_secrets._CREDENTIALW()
        cred.Type = 1
        cred.TargetName = "LocalKVM/secret/demo"
        cred.LastWritten = typing_secrets._FILETIME(1, 0)
        cred.CredentialBlobSize = len(encoded)
        cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))

        def cred_read(target, cred_type, flags, out_ptr):
            ctypes.cast(out_ptr, ctypes.POINTER(ctypes.c_void_p))[0] = ctypes.addressof(cred)
            return 1

        def cred_free(ptr):
            return None

        return SimpleNamespace(_keep=(buf, cred), CredReadW=cred_read, CredFree=cred_free)

    resolver = typing_secrets.WindowsCredentialResolver(api=make_api(bad_secret))
    with pytest.raises(typing_secrets.SecretError) as exc:
        resolver.resolve("demo")
    assert exc.value.code == "typing_secret_unavailable"

    ok_resolver = typing_secrets.WindowsCredentialResolver(api=make_api("clean-value-123"))
    assert ok_resolver.resolve("demo").value == "clean-value-123"


# --------------------------------------------------------------------------- 7. H12 (observation.py)
def test_capture_observation_rejects_stale_frame_on_initial_capture():
    client = _StubClient(freshness="stale")
    with pytest.raises(LocalKVMError) as exc:
        observation.capture_observation(client, {}, reference=None)
    assert exc.value.code == "stale_observation"


# --------------------------------------------------------------------------- 8. MED-1 / MED-2 / MED-3 (review)
def test_overlay_review_multiline_digest_has_no_u000a():
    digest = "Approval ID: aaa\nAction digest: bbb\nSource SHA-256: ccc"
    html_out = overlay_review.render_review_html(_png_bytes((8, 6)), "image/png", 8, 6, [], {"digest": digest})
    assert "[U+000A]" not in html_out
    assert digest in html_out
    assert ".meta code{white-space:pre-wrap" in html_out


def test_approval_review_dacl_sddl_verification_and_real_windows_acl(tmp_path):
    sid = "S-1-5-21-1-2-3-1001"
    assert approval_review._verify_dacl_sddl(f"D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{sid})", sid, True)
    assert approval_review._verify_dacl_sddl(f"D:PAI(A;CIOI;FA;;;{sid})(A;OICI;FA;;;S-1-5-18)", sid, True)
    assert approval_review._verify_dacl_sddl(f"D:PAI(A;;FA;;;{sid})(A;;FA;;;SY)", sid, False)
    assert not approval_review._verify_dacl_sddl(f"D:(A;OICI;FA;;;SY)(A;OICI;FA;;;{sid})", sid, True)
    assert not approval_review._verify_dacl_sddl(f"D:P(A;ID;FA;;;SY)(A;;FA;;;{sid})", sid, False)
    assert not approval_review._verify_dacl_sddl(f"D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{sid})(A;OICI;FA;;;WD)", sid, True)
    assert not approval_review._verify_dacl_sddl(f"D:P(A;;FA;;;SY)(A;;FA;;;{sid})", sid, True)
    assert not approval_review._verify_dacl_sddl(f"D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{sid})", sid, False)

    if os.name == "nt":
        d = tmp_path / "priv_dir"
        d.mkdir()
        f = d / "review.html"
        f.write_text("ok", encoding="utf-8")
        # An elevated Windows token can assign group ownership on creation.
        # The positive test needs individually owned fixtures.
        owner_csv = subprocess.check_output(["whoami.exe", "/user", "/fo", "csv", "/nh"])
        owner = next(csv.reader(owner_csv.decode("ascii", errors="replace").splitlines()))[1]
        for path in (d, f):
            subprocess.run(["icacls.exe", str(path), "/setowner", f"*{owner}"],
                           check=True, stdout=subprocess.DEVNULL, timeout=15)
        approval_review._restrict_review_permissions(d)
        approval_review._restrict_review_permissions(f)


def test_validate_review_image_checks_header_dimensions_before_pillow(monkeypatch):
    assert not hasattr(approval_review, "warnings")

    def forbid_open(*args, **kwargs):
        raise AssertionError("PIL.Image.open must not be called for oversized headers")

    monkeypatch.setattr(Image, "open", forbid_open)

    # Synthetic PNG header declaring 100000x100000 pixels.
    bomb_png = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">IIBBBBB", 100000, 100000, 8, 2, 0, 0, 0)
    frame = {"mime": "image/png", "image_size": [4, 3], "screen_size": [40, 30], "roi": [0, 0, 40, 30]}
    with pytest.raises(approval_review.ReviewError):
        approval_review._validate_review_image(bomb_png, frame)

    # Synthetic JPEG SOF0 header declaring 10000x10000 pixels.
    bomb_jpg = b"\xff\xd8\xff\xc0" + struct.pack(">HBHH", 11, 8, 10000, 10000) + b"\x01\x01\x11\x00\xff\xd9"
    jpg_frame = {"mime": "image/jpeg", "image_size": [4, 3], "screen_size": [40, 30], "roi": [0, 0, 40, 30]}
    with pytest.raises(approval_review.ReviewError):
        approval_review._validate_review_image(bomb_jpg, jpg_frame)


# --------------------------------------------------------------------------- 9. MED-10..13, LOW-3/6
def test_kvm_client_user_agent_header_nan_inf_and_no_token_redacts_path(tmp_path):
    assert kvm_client.USER_AGENT == "localkvm-agent-kit/3.0.0"

    for bad in ("nan", "NaN", "inf", "-inf", "Infinity", "not-a-number"):
        assert kvm_client._header_int({"X": bad}, "X") == 0
        assert kvm_client._header_float({"X": bad}, "X") is None
    assert kvm_client._header_int({"X": "42"}, "X") == 42
    assert kvm_client._header_float({"X": "12.5"}, "X") == 12.5

    secret_dir = tmp_path / "unique-local-secret-folder"
    secret_dir.mkdir()
    missing = secret_dir / "missing-token"
    empty = secret_dir / "empty-token"
    empty.write_text("   \n", encoding="utf-8")

    for path in (missing, empty):
        client = kvm_client.LocalKVMClient("http://127.0.0.1:8766", token_file=str(path))
        with pytest.raises(LocalKVMError) as exc:
            client._resolve_token()
        assert exc.value.code == "no_token"
        assert "unique-local-secret-folder" not in exc.value.message
        assert str(path) not in exc.value.message


def test_mcp_server_bool_id_bounded_seen_ids_pause_and_serve_finally(monkeypatch):
    client = _StubClient()
    server = McpServer(client, legacy=True, protocol_compatibility=True)
    server.protocol = "2025-03-26"
    server.initialized = True
    server.ready = True

    # Boolean msg_id rejected with id=None.
    resp = server.handle({"jsonrpc": "2.0", "id": True, "method": "ping"})
    assert resp["id"] is None and resp["error"]["code"] == -32600

    # _seen_ids is bounded at MAX_SEEN_IDS (legacy session ID dedup cache).
    monkeypatch.setattr(mcp_server, "MAX_SEEN_IDS", 4)
    for i in range(7):
        r = server.handle({"jsonrpc": "2.0", "id": f"id-{i}", "method": "ping"})
        assert "result" in r
    assert len(server._seen_ids) == 4
    assert list(server._seen_ids.keys()) == ["id-3", "id-4", "id-5", "id-6"]

    # _pause clears cached observations & sets structured content (modern protocol).
    server.protocol = mcp_server.LATEST_PROTOCOL
    server.observations["o1"] = _shot()
    server.last_shot = _shot()
    pause_res = server.call_tool({"name": "pause", "arguments": {}})
    assert pause_res["isError"] is False
    assert server.observations == {} and server.last_shot is None
    assert "structuredContent" in pause_res

    # serve() joins workers even if server.cancel() raises a non-LocalKVMError.
    worker_done = threading.Event()

    class BoomServer(McpServer):
        def handle(self, msg):
            try:
                return super().handle(msg)
            finally:
                worker_done.set()

        def cancel(self):
            raise RuntimeError("cancel-boom")

    boom = BoomServer(client, legacy=True, protocol_compatibility=True)
    boom.protocol = "2025-03-26"
    boom.initialized = True
    boom.ready = True
    req_line = json.dumps({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "click", "arguments": {"x": 10, "y": 10, "space": "percent"}},
    }).encode("utf-8") + b"\n"
    with pytest.raises(RuntimeError, match="cancel-boom"):
        mcp_server.serve(boom, io.BytesIO(req_line), io.BytesIO())
    assert worker_done.is_set()


def test_browser_use_tools_import_survives_bad_env_and_cancel_survives_release_error(monkeypatch):
    from agent_kit import browser_use_tools

    monkeypatch.setenv("LOCALKVM_AGENT_URL", "https://evil.example/path")
    reloaded = importlib.reload(browser_use_tools)
    assert reloaded.CONSOLE_URL == "http://127.0.0.1:8766/agent"
    monkeypatch.delenv("LOCALKVM_AGENT_URL", raising=False)
    importlib.reload(browser_use_tools)

    class Registry:
        def __init__(self):
            self.fns = {}

        def action(self, *args, **kwargs):
            def reg(fn):
                self.fns[fn.__name__] = fn
                return fn
            return reg

    class FakeActionResult:
        def __init__(self, extracted_content=None, long_term_memory=None, error=None, images=None):
            self.extracted_content = extracted_content
            self.long_term_memory = long_term_memory
            self.error = error
            self.images = images

    monkeypatch.setenv("ANONYMIZED_TELEMETRY", "false")
    monkeypatch.setenv("BROWSER_USE_CLOUD_SYNC", "false")
    monkeypatch.setitem(sys.modules, "browser_use", SimpleNamespace(ActionResult=FakeActionResult, Tools=Registry))

    entered = threading.Event()
    unblock = threading.Event()

    class CancelClient(_StubClient):
        def key(self, *args, **kwargs):
            entered.set()
            unblock.wait(3.0)
            return {"ok": True, "status": "done"}

        def release(self):
            raise RuntimeError("offline-release-boom")

    reg = browser_use_tools.build_tools(client=CancelClient(), tools=Registry(), legacy=True)

    async def scenario():
        task = asyncio.create_task(reg.fns["kvm_key"]("enter"))
        await asyncio.to_thread(entered.wait, 2.0)
        task.cancel()
        unblock.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


def test_diagnose_inspect_status_tolerates_null_sections():
    null_client = SimpleNamespace(
        status=lambda: {
            "ok": True,
            "version": "3.0.0",
            "agent": None,
            "link": None,
            "screen": None,
            "capabilities": None,
            "typing": None,
        }
    )
    out = diagnose.inspect_status(null_client)
    assert out["diagnostic_only"] is True
    assert out["ready"] is False
    assert out["screen_size"] == [None, None]
    assert out["keyboard_layout"] is None


def test_memory_remember_strips_before_length_check(tmp_path):
    exact = "  " + ("a" * memory.MAX_MEMORY_CHARS) + "\r\n"
    filename = memory.remember(tmp_path, "edge-note", exact)
    assert filename == "memory-edge-note.md"
    assert (tmp_path / filename).read_text(encoding="utf-8") == ("a" * memory.MAX_MEMORY_CHARS) + "\n"

    with pytest.raises(ValueError):
        memory.remember(tmp_path, "too-long", "a" * (memory.MAX_MEMORY_CHARS + 1))
