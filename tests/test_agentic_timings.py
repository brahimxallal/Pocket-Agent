"""Content-free compact MCP timing contracts; synthetic devices and clocks only."""
import json
import math
import threading

import pytest

from agent_kit.action_safety import ApprovalStore
from agent_kit.agentic_server import AgenticMcpServer
from agent_kit.kvm_client import LocalKVMError
from agent_kit.perception import Detection, PerceptionEngine, PerceptionError
from test_agentic_server import FakeClient, call, configure_grounding, completion


class ManualClock:
    def __init__(self):
        self.local = threading.local()

    def __call__(self):
        return getattr(self.local, "now", 100.0)

    def advance(self, milliseconds):
        self.local.now = self() + milliseconds / 1000


@pytest.fixture
def timed_setup(tmp_path, monkeypatch):
    import ctypes
    import socket

    def forbidden(*args, **kwargs):
        pytest.fail("network and hardware forbidden in timing tests")

    for name in ("socket", "getaddrinfo", "create_connection"):
        monkeypatch.setattr(socket, name, forbidden)
    for name in ("WinDLL", "CDLL", "OleDLL", "PyDLL"):
        monkeypatch.setattr(ctypes, name, forbidden, raising=False)
    clock = ManualClock()
    client = FakeClient()
    store = ApprovalStore(tmp_path / "approvals.sqlite3")
    server = AgenticMcpServer(client, approvals=store, retrieval=object(), autonomy="full",
        perception=PerceptionEngine(detector=lambda _: [Detection("Synthetic", (10, 10, 30, 20), .99)]))
    server.timing_clock = clock
    server.clock = lambda: 500.0

    def delay(target, name, milliseconds):
        original = getattr(target, name)

        def delayed(*args, **kwargs):
            clock.advance(milliseconds)
            return original(*args, **kwargs)

        monkeypatch.setattr(target, name, delayed)

    delay(client, "screenshot", 10)
    delay(server.perception, "analyze", 20)
    return server, client, store, clock, delay


def result_timings(result):
    data = result["structuredContent"]
    timings = data["timings"]
    assert all(type(value) in (float, int) and math.isfinite(value) and value >= 0
               for value in timings.values())
    body = next(json.loads(item["text"]) for item in result["content"]
                if item["type"] == "text" and "timings" in json.loads(item["text"]))
    assert body["timings"] == timings
    return timings


def test_observe_measures_capture_and_ocr_without_content(timed_setup):
    server, _, _, _, _ = timed_setup
    result = call(server, "observe")
    assert not result["isError"]
    assert result_timings(result) == {"capture_ms": 10, "ocr_ms": 20, "total_ms": 30}


@pytest.mark.parametrize("fail", [False, True])
def test_grounding_duration_includes_failed_attempts(timed_setup, fail):
    server, client, _, clock, delay = timed_setup

    def transport(*args):
        clock.advance(40)
        if fail:
            raise OSError("SYNTHETIC_PRIVATE")
        return completion({"point_2d": [400, 400]})

    configure_grounding(server, transport)
    delay(client, "status", 3)
    result = call(server, "observe", find="SYNTHETIC_PRIVATE")
    assert result_timings(result) == {"capture_ms": 13, "ocr_ms": 20, "grounding_ms": 40, "total_ms": 76}
    assert result["structuredContent"]["grounding"]["status"] == ("error" if fail else "ok")


def test_act_measures_overlapping_validation_and_post_observation_spans(timed_setup):
    server, client, store, _, delay = timed_setup
    observed = call(server, "observe")["structuredContent"]
    delay(client, "status", 3)
    delay(store, "begin_autonomous", 5)
    delay(store, "finish_autonomous", 7)
    delay(client, "click", 11)
    result = call(server, "act", action="click", mark_id=1, observation_id=observed["observation_id"])
    assert not result["isError"] and len(client.actions) == 1
    # capture_observation includes its status request; phase durations overlap their substages.
    assert result_timings(result) == {"validation_ms": 21, "validation_capture_ms": 13,
        "input_ms": 11, "post_observation_ms": 33, "capture_ms": 13, "ocr_ms": 20, "total_ms": 72}


@pytest.mark.parametrize("outcome", ["pending", "input_error", "capture_error"])
def test_act_failure_spans_preserve_delivery_semantics(timed_setup, monkeypatch, outcome):
    server, client, _, clock, delay = timed_setup
    observed = call(server, "observe")["structuredContent"]
    if outcome == "input_error":
        def fail(*args, **kwargs):
            clock.advance(11)
            raise LocalKVMError("delivery_failed", "SYNTHETIC_PRIVATE")
        monkeypatch.setattr(client, "click", fail)
    else:
        delay(client, "click", 11)
        if outcome == "pending":
            client.result.update(status="pending", input_acknowledged=False)
        else:
            client.fail_after_input = True
    result = call(server, "act", action="click", mark_id=1, observation_id=observed["observation_id"])
    timings = result_timings(result)
    assert timings["validation_ms"] == timings["validation_capture_ms"] == 10
    assert timings["input_ms"] == 11
    assert result["structuredContent"]["replay_permitted"] is False
    if outcome == "capture_error":
        assert timings["post_observation_ms"] == timings["capture_ms"] == 10
        assert timings["total_ms"] == 31 and "ocr_ms" not in timings
        assert "observation_error" in result["structuredContent"]
    else:
        assert timings["total_ms"] == 21 and "post_observation_ms" not in timings
        assert result["isError"]


def test_approval_only_measures_validation_without_dispatch(timed_setup):
    old, client, store, clock, delay = timed_setup
    server = AgenticMcpServer(client, approvals=store, perception=old.perception, retrieval=object())
    server.clock = old.clock
    server.timing_clock = clock
    observed = call(server, "observe")["structuredContent"]
    delay(client, "status", 3)
    delay(store, "request", 5)
    result = call(server, "act", action="click", mark_id=1, observation_id=observed["observation_id"])
    assert result["structuredContent"]["blockers"] == [{"code": "approval_required"}]
    assert result_timings(result) == {"validation_ms": 8, "total_ms": 8}
    assert client.actions == []


def test_structured_ocr_error_measures_failed_stage(timed_setup, monkeypatch):
    server, _, _, clock, _ = timed_setup

    def fail(*args):
        clock.advance(20)
        raise PerceptionError("synthetic OCR failure")

    monkeypatch.setattr(server.perception, "analyze", fail)
    result = call(server, "observe")
    assert result["isError"]
    assert result_timings(result) == {"capture_ms": 10, "ocr_ms": 20, "total_ms": 30}


def test_timing_clock_never_advances_safety_deadlines(timed_setup):
    server, client, _, clock, _ = timed_setup
    safety = [500.0]
    server.clock = lambda: safety[0]
    observed = call(server, "observe")["structuredContent"]
    clock.advance(1_000_000)
    result = call(server, "act", action="click", mark_id=1, observation_id=observed["observation_id"])
    assert not result["isError"] and len(client.actions) == 1
    assert result_timings(result)["total_ms"] == 40
    observation_id = result["structuredContent"]["observation"]["observation_id"]
    safety[0] += 30
    expired = call(server, "act", action="click", mark_id=1, observation_id=observation_id)
    assert expired == {"content": [{"type": "text", "text": "Error: unknown or expired observation; observe again"}],
                       "isError": True}
    assert len(client.actions) == 1


def test_timing_context_is_per_call_and_per_thread(timed_setup, monkeypatch):
    server, _, _, clock, _ = timed_setup
    barrier = threading.Barrier(2)

    def synthetic(args):
        clock.advance(args["max_width"])
        barrier.wait(timeout=5)
        return server._result({"ok": True})

    monkeypatch.setitem(server._handlers, "observe", synthetic)
    results, errors = {}, []

    def worker(width):
        try:
            results[width] = call(server, "observe", max_width=width)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(width,)) for width in (100, 200)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
        assert not thread.is_alive()
    assert not errors
    assert {width: result_timings(result) for width, result in results.items()} == {
        100: {"total_ms": 100}, 200: {"total_ms": 200}}
    assert "timings" not in call(server, "status")["structuredContent"]


def test_compatibility_protocol_keeps_shape_and_exposes_timings_in_text(timed_setup):
    server, _, _, _, _ = timed_setup
    server.protocol = "2024-11-05"
    result = call(server, "observe")
    assert "structuredContent" not in result
    assert json.loads(result["content"][-1]["text"])["timings"] == {
        "capture_ms": 10, "ocr_ms": 20, "total_ms": 30}
