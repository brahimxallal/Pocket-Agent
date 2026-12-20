"""X01 regressions: synthetic peers, clocks, approvals and input only."""

import threading
from types import SimpleNamespace

import pytest

from agent_kit.kvm_client import LocalKVMError
from test_agentic_engine import server, tool
from test_wireless_sequence import connected, transport_device, FakeConnection
from wireless_fake_v3 import FakeDeviceV3
from wireless_kvm import bridge
from wireless_kvm.sequence_wire import OP_REPORT, WireStep, encode_sequence, validate_sequence
from wireless_kvm.timeline import Compiler, Step


@pytest.mark.parametrize("method,path,retry", [("POST", "/command", False),
    ("POST", "/sequence?wait_ms=250", False), ("GET", "/sequence?seq=1", True),
    ("GET", "/status", True)])
def test_http_retry_checks_new_stop_latch(monkeypatch, method, path, retry):
    first, second = FakeConnection(), FakeConnection()
    device = transport_device(monkeypatch, [first, second])
    device.cancelled = threading.Event()
    failure = TimeoutError("synthetic lost response")

    def interrupted():
        device.cancelled.set()
        raise failure

    first.getresponse = interrupted
    if retry:
        assert device.request(method, path, b"identical")[0]["ok"]
    else:
        with pytest.raises(TimeoutError) as caught:
            device.request(method, path, b"identical")
        assert caught.value is failure
        assert not second.calls


def test_bridge_supplies_its_cancel_event_to_device(monkeypatch):
    device = transport_device(monkeypatch, [])
    instance = bridge.Bridge(device)
    assert device.cancelled is instance.cancelled


@pytest.mark.parametrize("stage", ["POST", "GET"])
@pytest.mark.parametrize("crc", [None, "00000000", "ABCDEF12", 123])
def test_every_sequence_response_must_match_the_sent_body_crc(monkeypatch, stage, crc):
    b, d, _ = connected(monkeypatch, running_polls=1 if stage == "GET" else 0)
    original = d.request

    def corrupt(method, path, payload=b""):
        result, headers, raw = original(method, path, payload)
        if path.startswith("/sequence") and method == stage:
            if crc is None:
                result.pop("crc", None)
            else:
                result["crc"] = crc
        return result, headers, raw

    d.request = corrupt
    result = b.run_steps(Compiler("robotic", layout="us").text("ab"), "crc")
    assert result["outcome"] == "unknown"
    assert result["physical_release_confirmed"]


def test_second_controller_result_with_same_seq_and_count_is_not_ours(monkeypatch):
    b, d, _ = connected(monkeypatch, running_polls=1)
    original = d.request
    replaced = False

    def replace(method, path, payload=b""):
        nonlocal replaced
        if method == "GET" and path.startswith("/sequence") and not replaced:
            replaced = True
            d.session = "c" * 32
            original("POST", "/connect")
            d.running_polls = 0
            other = encode_sequence(d.session, 1, [WireStep(OP_REPORT, bytes(12))] * 3)
            original("POST", "/sequence", other)
        return original(method, path, payload)

    d.request = replace
    result = b.run_steps(Compiler("robotic", layout="us").text("ab"), "owner")
    assert replaced and result["outcome"] == "unknown"


def test_fake_sequence_result_carries_the_body_trailer_crc():
    d = FakeDeviceV3()
    d.request("POST", "/connect")
    body = encode_sequence(d.session, 1, [WireStep(OP_REPORT, bytes(12))])
    post = d.request("POST", "/sequence", body)[0]
    get = d.request("GET", "/sequence?seq=1")[0]
    assert post["crc"] == get["crc"] == body[-4:].hex()


def test_held_chunk_boundary_moves_delay_to_a_new_keepalive(monkeypatch):
    b, d, now = connected(monkeypatch)
    c = Compiler("robotic", layout="us")
    steps = c.hold("ctrl") + c.wait(10000) + c.key("c") + c.release()
    result = b.run_steps(steps, "held-boundary")
    chunks = [validate_sequence(payload) for method, path, payload in d.calls
              if method == "POST" and path.startswith("/sequence")]
    assert result["outcome"] == "acknowledged" and len(chunks) == 2
    assert chunks[0].steps[-1].delay_ms == 0
    assert chunks[1].steps[0] == WireStep(OP_REPORT, chunks[0].steps[-1].report, 1000)
    assert sum(s.delay_ms for chunk in chunks for s in chunk.steps) == 10000
    assert result["reports_total"] == result["reports_acknowledged"] == len(steps) + 2  # keepalive plus delivery barrier
    assert now[0] >= 100


def test_expired_hold_before_next_chunk_fails_closed(monkeypatch):
    b, d, _ = connected(monkeypatch)
    original = d.request

    def aged(method, path, payload=b""):
        result, headers, raw = original(method, path, payload)
        if method == "POST" and path.startswith("/sequence"):
            result["input_age_ms"] = 1301
        return result, headers, raw

    d.request = aged
    c = Compiler("robotic", layout="us")
    result = b.run_steps(c.hold("ctrl") + c.wait(10000) + c.release(), "expired")
    assert result["outcome"] == "unknown" and result["physical_release_confirmed"]
    assert sum(m == "POST" and p.startswith("/sequence") for m, p, _ in d.calls) == 1


def test_boundary_keepalive_never_replays_relative_motion(monkeypatch):
    b, d, _ = connected(monkeypatch)
    # A held relative move at the boundary: only its state may be repeated.
    state = bytes([1]) + bytes(7) + bytes([1, 5, 0, 2])
    steps = [Step("relative", state, 1000)] * 9 + [Step("relative", bytes(12))]
    assert b.run_steps(steps, "motion")["outcome"] == "acknowledged"
    chunks = [validate_sequence(payload) for method, path, payload in d.calls
              if method == "POST" and path.startswith("/sequence")]
    assert chunks[1].steps[0].report == state[:9] + bytes(3)


@pytest.mark.parametrize("tail", [Step("relative", bytes(12), 10000),
                                 Step("absolute", bytes(12), 0)])
def test_boundary_carry_handles_a_large_neutral_delay_and_absolute_tail(monkeypatch, tail):
    b, _, _ = connected(monkeypatch)
    c = Compiler("robotic", layout="us")
    steps = c.hold("ctrl") + c.wait(7000) + [tail] + c.release()
    assert b.run_steps(steps, "large-tail")["outcome"] == "acknowledged"


def test_review_clock_model_survives_600ms_between_held_chunks(monkeypatch):
    now, gaps, posts = [100.0], [], []
    def advance(seconds):
        now[0] += seconds
    d = FakeDeviceV3(clock=lambda: now[0], report_ms=20, advance=advance)
    original = d.request
    def delayed(method, path, payload=b""):
        if method == "POST" and path.startswith("/sequence"):
            if posts:
                advance(.6)
                gaps.append(now[0] - d.input_at)
            posts.append(payload)
        return original(method, path, payload)
    d.request = delayed
    b = bridge.Bridge(d)
    monkeypatch.setattr(bridge, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(b.cancelled, "wait", lambda seconds: advance(seconds) or False)
    b.connect()
    c = Compiler("robotic", layout="us")
    result = b.run_steps(c.hold("ctrl") + c.wait(10000) + c.key("c") + c.release(), "clock-model")
    assert result["outcome"] == "acknowledged"
    assert len(posts) == 2 and max(gaps) < 1.5


def test_absolute_boundary_repeats_held_state_as_a_relative_keepalive(monkeypatch):
    b, d, _ = connected(monkeypatch)
    c = Compiler("robotic", layout="us")
    steps = c.hold("ctrl") + [Step("absolute", bytes(12), 1000)] * 9 + c.release()
    assert b.run_steps(steps, "absolute-boundary")["outcome"] == "acknowledged"
    chunks = [validate_sequence(payload) for method, path, payload in d.calls
              if method == "POST" and path.startswith("/sequence")]
    assert chunks[0].steps[-1].op == 4 and chunks[0].steps[-1].delay_ms == 0
    assert chunks[1].steps[0] == WireStep(OP_REPORT, bytes([1]) + bytes(11), 1000)


@pytest.mark.parametrize("combo,release,remaining", [("ctrl+a", "ctrl", (0, [4])),
    ("ctrl+a", "a", (1, [])), ("ctrl+a", "ctrl+a", (0, []))])
def test_key_up_removes_parts_of_the_synthetic_timeline_hold(monkeypatch, combo, release, remaining):
    b, d, _ = connected(monkeypatch)
    c = Compiler("robotic", layout="us")
    b.run_steps(c.hold(combo), "hold")
    assert b.action("key_up", {"key": release}, "up")["outcome"] == "acknowledged"
    report = d.reports[-1][1]
    assert (report[0], list(filter(None, report[2:8]))) == remaining
    assert bool(b.held) == bool(remaining[0] or remaining[1])
    assert b.action("release_all", {}, "all-up")["outcome"] == "acknowledged"
    assert not b.held and b.buttons == 0


def test_lease_expires_and_unrelated_sequence_request_cannot_refresh_it():
    now = [100.0]
    d = FakeDeviceV3(clock=lambda: now[0], running_polls=100)
    d.request("POST", "/connect")
    body = encode_sequence(d.session, 1, [WireStep(OP_REPORT, bytes(12))])
    d.request("POST", "/sequence", body)
    now[0] += 2
    with pytest.raises(ValueError, match="404"):
        d.request("GET", "/sequence?seq=2")
    now[0] += .5
    result = d.request("GET", "/sequence?seq=1")[0]
    assert result["state"] == "cancelled" and result["reason"] == "lease"
    assert result["released"] and not d.reports


def test_sequence_requests_refresh_lease_but_status_does_not():
    now = [100.0]
    d = FakeDeviceV3(clock=lambda: now[0], running_polls=100)
    d.request("POST", "/connect")
    body = encode_sequence(d.session, 1, [WireStep(OP_REPORT, bytes(12))])
    d.request("POST", "/sequence", body)
    for method in ("GET", "POST", "GET"):
        now[0] += 2
        result = d.request(method, "/sequence?seq=1", body if method == "POST" else b"")[0]
        assert result["state"] == "running"
    now[0] += 2
    d.request("GET", "/status")
    now[0] += .5
    assert d.request("GET", "/sequence?seq=1")[0]["reason"] == "lease"


def test_slow_sequence_polling_renews_lease_at_least_every_second(monkeypatch):
    now, seen, waits = [100.0], [], []
    def advance(seconds):
        now[0] += seconds
    d = FakeDeviceV3(clock=lambda: now[0], report_ms=50, advance=advance)
    original = d.request
    def recorded(method, path, payload=b""):
        if path.startswith("/sequence"):
            seen.append(now[0])
        return original(method, path, payload)
    d.request = recorded
    b = bridge.Bridge(d)
    monkeypatch.setattr(bridge, "time", SimpleNamespace(monotonic=lambda: now[0]))
    def wait(seconds):
        waits.append(seconds)
        advance(seconds)
        return False
    monkeypatch.setattr(b.cancelled, "wait", wait)
    b.connect()
    result = b.run_steps(Compiler("robotic", layout="us").text("ab" * 50), "lease")
    assert result["outcome"] == "acknowledged"
    assert max(b - a for a, b in zip(seen, seen[1:])) <= 1.001
    assert all(seconds <= .75 for seconds in waits)


@pytest.mark.parametrize("failure", ["predispatch", "unconfirmed", "exception", "acknowledged"])
def test_run_audit_uses_dispatch_evidence(tmp_path, monkeypatch, failure):
    instance, c, d, store = server(tmp_path, autonomy="full")
    c.resume()
    releases = []
    monkeypatch.setattr(c, "release", lambda: releases.append(True))
    if failure == "predispatch":
        def refuse(*args, **kwargs):
            raise LocalKVMError("offline", "Synthetic pre-dispatch failure")
        monkeypatch.setattr(c, "execute", refuse)
    elif failure == "exception":
        def unexpected(*args, **kwargs):
            raise RuntimeError("synthetic unexpected failure during dispatch")
        monkeypatch.setattr(c, "execute", unexpected)
    elif failure == "unconfirmed":
        monkeypatch.setattr(c, "execute", lambda *a, **k: {"ok": False, "status": "failed",
                            "reports_acknowledged": 0, "release_requested": True})
    result = tool(instance, "run", script="KEY enter")["structuredContent"]
    row = store.recent_autonomous()[0]
    expected = {"predispatch": "aborted_before_dispatch", "unconfirmed": "delivery_unconfirmed",
                "exception": "delivery_unconfirmed",
                "acknowledged": "input_acknowledged"}[failure]
    assert row["outcome"] == expected
    if failure == "predispatch":
        assert result["inputs"] == result["reports"] == 0
        assert not releases and not d.reports
