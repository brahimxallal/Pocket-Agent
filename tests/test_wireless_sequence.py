"""Host v3 transport contracts using synthetic reports and in-process peers."""
import http.client
import io
import json
import types

import pytest

from wireless_kvm.sequence_wire import (NEUTRAL, OP_ABSOLUTE, OP_REPORT, WireStep,
                                       conformance_vectors, encode_sequence)
from wireless_fake_v3 import FakeDeviceV3


SESSION = "a" * 32
KEY = bytes([0, 0, 4]) + bytes(9)


def body(seq=1, steps=None):
    return encode_sequence(SESSION, seq, steps or [WireStep(OP_REPORT, KEY), WireStep(OP_REPORT, NEUTRAL)])


def test_fake_features_and_shared_sequence():
    d = FakeDeviceV3()
    result, _, _ = d.request("POST", "/connect", b"{}")
    assert result["features"]["sequence"] == 1
    status, _, _ = d.request("GET", "/status")
    assert status["api"] == 3 and status["features"]["frame_meta"] == 1
    result, _, _ = d.request("POST", "/sequence?wait_ms=250", body())
    assert result["state"] == "done" and result["completed"] == 2
    d.request("POST", "/sequence?wait_ms=250", body())
    assert len(d.reports) == 2
    retained, _, _ = d.request("GET", "/sequence?seq=1&wait_ms=250")
    assert retained == result
    command = json.dumps({"session": SESSION, "seq": 2, "report": NEUTRAL.hex()}).encode()
    assert d.request("POST", "/command", command)[0]["ok"]
    with pytest.raises(ValueError, match="404"):
        d.request("GET", "/sequence?seq=1")
    assert d.request("POST", "/sequence", body(3))[0]["state"] == "done"


@pytest.mark.parametrize("name,held,payload,expected", conformance_vectors())
def test_fake_reference_validation(name, held, payload, expected):
    d = FakeDeviceV3()
    d.request("POST", "/connect")
    d.keyboard = KEY[:8] if held else bytes(8)
    if expected != "ok":
        with pytest.raises(ValueError, match=expected):
            d.request("POST", "/sequence", payload)
        assert not d.reports
    else:
        d.session = payload[4:20].hex()
        d.seq = int.from_bytes(payload[20:24], "big") - 1
        result, _, _ = d.request("POST", "/sequence", payload)
        assert result["state"] == "done" and result["completed"] == result["count"] == len(d.reports)


def test_fake_busy_cancel_and_failed_report():
    d = FakeDeviceV3(running_polls=2)
    d.request("POST", "/connect")
    assert d.request("POST", "/sequence?wait_ms=0", body())[0]["state"] == "running"
    with pytest.raises(ValueError, match="busy"):
        d.request("POST", "/sequence", body(2))
    with pytest.raises(ValueError, match="busy"):
        d.request("POST", "/command", json.dumps({"seq": 2}).encode())
    d.request("POST", "/release")
    result = d.request("GET", "/sequence?seq=1")[0]
    assert result["state"] == "cancelled" and result["released"] is True
    d = FakeDeviceV3(fail_at=1)
    d.request("POST", "/connect")
    result = d.request("POST", "/sequence", body())[0]
    assert result["state"] == "failed" and result["completed"] == 1
    assert result["released"] and d.reports == [(OP_REPORT, KEY)]


def test_fake_lost_response_retain_and_conflicting_duplicate():
    d = FakeDeviceV3(lost_response_once=True)
    d.request("POST", "/connect")
    with pytest.raises(TimeoutError):
        d.request("POST", "/sequence", body())
    assert d.request("POST", "/sequence", body())[0]["state"] == "done"
    assert len(d.reports) == 2
    with pytest.raises(ValueError, match="409"):
        d.request("POST", "/sequence", body(1, [WireStep(OP_REPORT, NEUTRAL)]))
    d.absolute = False
    with pytest.raises(ValueError, match="absolute"):
        d.request("POST", "/sequence", body(2, [WireStep(OP_ABSOLUTE, NEUTRAL)]))


def test_fake_frame_metadata_barrier_and_clock():
    clock = [100.0]
    d = FakeDeviceV3(clock=lambda: clock[0])
    d.request("POST", "/connect")
    d.request("POST", "/sequence", body())
    meta = d.request("GET", "/frames")[0]
    assert meta["input_age_ms"] == 0 and meta["crc"] and meta["stable"] >= 1
    with pytest.raises(ValueError, match="503"):
        d.request("GET", "/frame?min_input_age_ms=100")
    clock[0] += .2
    _, headers, data = d.request("GET", "/frame?min_input_age_ms=100")
    assert int(headers["x-input-age-ms"]) >= 100 and data.startswith(b"\xff\xd8")


def connected(monkeypatch, **kwargs):
    from types import SimpleNamespace
    from wireless_kvm import bridge
    now = [100.0]
    d = FakeDeviceV3(clock=lambda: now[0], **kwargs)
    b = bridge.Bridge(d)
    monkeypatch.setattr(bridge, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(b.cancelled, "wait", lambda seconds: (now.__setitem__(0, now[0]+seconds), b.cancelled.is_set())[1])
    b.connect()
    d.calls.clear()
    return b, d, now


def test_bridge_features_and_status_refresh(monkeypatch):
    b, d, _ = connected(monkeypatch)
    assert b.features == d.features
    d.features.pop("sequence")
    b.status()
    assert "sequence" not in b.features


def test_sequence_click_one_request_history_and_timing(monkeypatch):
    from wireless_kvm.timeline import Compiler
    b, d, _ = connected(monkeypatch)
    c = Compiler("robotic", layout="us")
    steps = c.click(.2, .4)
    result = b.run_steps(steps, "click", keyboard=c.keyboard, buttons=c.buttons)
    assert result["outcome"] == "acknowledged" and result["transport"] == "sequence"
    assert result["reports_acknowledged"] == result["reports_total"] == 4
    assert len(d.calls) == result["request_count"] == 1
    assert d.calls[0][1] == "/sequence?wait_ms=250"
    assert len(result["round_trips_ms"]) == 1 and b.seq == 1
    assert b.run_steps(steps, "click", keyboard=c.keyboard, buttons=c.buttons) == result
    assert len(d.calls) == 1
    with pytest.raises(ValueError, match="collision"):
        b.run_steps(c.key("a"), "click")


def test_sequence_chunk_limits_polling_and_final_state(monkeypatch):
    from wireless_kvm.timeline import Compiler
    from wireless_kvm.sequence_wire import validate_sequence, nominal_ms
    b, d, now = connected(monkeypatch, running_polls=2)
    c = Compiler("robotic", layout="us")
    steps = c.text("ab" * 600) + c.hold("ctrl+a")
    result = b.run_steps(steps, "chunks", keyboard=c.keyboard, buttons=c.buttons)
    assert result["outcome"] == "acknowledged"
    assert result["reports_acknowledged"] == len(steps)
    chunks = [validate_sequence(payload) for m, p, payload in d.calls if m == "POST" and p.startswith("/sequence")]
    assert len(chunks) > 1 and b.seq == len(chunks)
    assert all(len(chunk.steps) <= 1024 and nominal_ms(chunk.steps) <= 8000 for chunk in chunks)
    posts = [p for m, p, _ in d.calls if m == "POST"]
    assert all("wait_ms=250" in path for path in posts)
    assert now[0] < 101  # Scripted instantaneous fake must not incur nominal waits.
    assert b._keyboard(b.held) == c.keyboard and b.buttons == c.buttons
    assert b.action("scroll", {"amount": 1}, "after")["outcome"] == "acknowledged"
    assert d.reports[-1][1][:8] == c.keyboard


@pytest.mark.parametrize("stop", ["cancel", "deadline", "failed"])
def test_sequence_stop_preserves_completed_and_releases(monkeypatch, stop):
    from wireless_kvm.timeline import Compiler
    b, d, now = connected(monkeypatch, running_polls=10 if stop != "failed" else 0,
                           fail_at=1 if stop == "failed" else None)
    c = Compiler("robotic", layout="us")
    steps = c.text("abcd")
    original = d.request
    def request(method, path, payload=b""):
        result = original(method, path, payload)
        if method == "POST" and path.startswith("/sequence") and stop == "cancel":
            b.cancelled.set()
            d.retained["completed"] = 1
        return result
    d.request = request
    result = b.run_steps(steps, stop, deadline=now[0]+.05 if stop == "deadline" else None)
    assert result["outcome"] == "unknown" and result["physical_release_confirmed"]
    assert result["reports_acknowledged"] == (1 if stop in ("cancel", "failed") else 0)
    assert any(p == "/release" for _, p, _ in d.calls)
    assert sum(m == "POST" and p.startswith("/sequence") for m, p, _ in d.calls) == 1
    assert b.session is None and not b.held and b.buttons == 0


def test_sequence_validation_all_before_input_and_history_limit(monkeypatch):
    from wireless_kvm.timeline import Compiler, Step
    b, d, _ = connected(monkeypatch)
    with pytest.raises(ValueError):
        b.run_steps(Compiler("robotic", layout="us").key("a") + [Step("relative", bytes(11))], "invalid")
    assert not d.calls
    b.history = {str(i): (b"", {}) for i in range(4096)}
    with pytest.raises(ValueError, match="history"):
        b.run_steps([Step("relative", NEUTRAL)], "new")
    assert not d.calls


@pytest.mark.parametrize("change", [{"seq": 999}, {"count": 99}, {"completed": 99}, {"state": "done", "completed": 1}])
def test_sequence_malformed_ack_is_unknown(monkeypatch, change):
    from wireless_kvm.timeline import Compiler
    b, d, _ = connected(monkeypatch)
    original = d.request
    def corrupt(method, path, payload=b""):
        result, headers, raw = original(method, path, payload)
        if path.startswith("/sequence"):
            result.update(change)
        return result, headers, raw
    d.request = corrupt
    result = b.run_steps(Compiler("robotic", layout="us").text("ab"), "bad")
    assert result["outcome"] == "unknown" and b.session is None


def legacy(monkeypatch):
    from wireless_fake_legacy import FakeDevice
    from wireless_kvm import bridge
    from types import SimpleNamespace
    now = [100.0]
    d = FakeDevice(True, True)
    b = bridge.Bridge(d)
    monkeypatch.setattr(bridge, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(b.cancelled, "wait", lambda seconds: (now.__setitem__(0, now[0]+seconds), b.cancelled.is_set())[1])
    b.connect()
    d.calls.clear()
    return b, d, now


@pytest.mark.parametrize("profile", ["robotic", "normal", "human"])
def test_legacy_fallback_same_reports_delays_and_state(monkeypatch, profile):
    from wireless_kvm.timeline import Compiler
    b, d, now = legacy(monkeypatch)
    c = Compiler(profile, layout="fr", seed=3)
    steps = c.text("é€aA") + c.click(.1, .9) + c.hold("ctrl")
    result = b.run_steps(steps, "fallback", keyboard=c.keyboard, buttons=c.buttons)
    assert result["outcome"] == "acknowledged" and result["transport"] == "per_report"
    commands = [json.loads(body) for _, path, body in d.calls if path == "/command"]
    assert [bytes.fromhex(p["report"]) for p in commands] == [s.report for s in steps]
    assert [p.get("op", "relative") for p in commands] == [s.op for s in steps]
    assert [p["seq"] for p in commands] == list(range(1, len(steps)+1))
    assert now[0] == pytest.approx(100 + sum(s.delay_ms for s in steps)/1000)
    assert result["reports_acknowledged"] == len(steps)
    assert result["request_count"] == len(steps) + 1  # absolute capability status, once
    assert b._keyboard(b.held) == c.keyboard


def test_legacy_capability_and_failure_stop(monkeypatch):
    from wireless_kvm.timeline import Compiler
    b, d, _ = legacy(monkeypatch)
    c = Compiler("robotic", layout="us")
    d.status_response["absolute_pointer"].update(ready=False, reason="legacy_promicro", promicro=False)
    with pytest.raises(ValueError, match="Absolute"):
        b.run_steps(c.click(.5, .5), "no-absolute")
    assert not any(p == "/command" for _, p, _ in d.calls)
    b, d, _ = legacy(monkeypatch)
    original = d.request
    def fail(method, path, payload=b""):
        result = original(method, path, payload)
        if path == "/command":
            raise TimeoutError("synthetic uncertain report")
        return result
    d.request = fail
    result = b.run_steps(c.text("ab"), "failed")
    assert result["outcome"] == "unknown" and result["reports_acknowledged"] == 0
    assert result["physical_release_confirmed"]
    assert sum(p == "/command" for _, p, _ in d.calls) == 1


def test_legacy_cancel_during_delay(monkeypatch):
    from wireless_kvm.timeline import Compiler
    b, d, _ = legacy(monkeypatch)
    def cancel(seconds):
        b.cancelled.set()
        return True
    monkeypatch.setattr(b.cancelled, "wait", cancel)
    result = b.run_steps(Compiler("normal", layout="us").text("ab"), "cancel")
    assert result["outcome"] == "unknown" and result["reports_acknowledged"] == 1
    assert sum(p == "/command" for _, p, _ in d.calls) == 1
    assert d.calls[-1][1] == "/release"


class FakeSocket:
    def __init__(self, fail=False):
        self.options = []
        self.fail = fail

    def setsockopt(self, *args):
        self.options.append(args)
        if self.fail:
            raise OSError("unsupported option")

    def fileno(self):
        return 123


class FakeResponse:
    status = 200

    def __init__(self, failure=None):
        self.failure = failure

    def getheaders(self):
        return []

    def read(self, limit):
        if self.failure:
            raise self.failure
        return b'{"ok":true}'


class FakeConnection:
    def __init__(self, failure=None, *, during="request", status=200):
        self.sock = FakeSocket()
        self.failure, self.during, self.status = failure, during, status
        self.calls, self.closed = [], False

    def connect(self):
        pass

    def close(self):
        self.closed = True

    def request(self, *args):
        self.calls.append(args)
        if self.failure and self.during == "request":
            raise self.failure

    def getresponse(self):
        if self.failure and self.during == "response":
            raise self.failure
        response = FakeResponse(self.failure if self.during == "read" else None)
        response.status = self.status
        return response


def transport_device(monkeypatch, connections):
    from wireless_kvm import bridge
    d = bridge.Device.__new__(bridge.Device)
    d.token = "synthetic"
    d._video_conn = d._control_conn = None
    d._control_used_at = 0
    iterator = iter(connections)
    monkeypatch.setattr(d, "_connection", lambda: next(iterator))
    # A fake socket must never be passed to the actual Windows API.
    monkeypatch.setattr(bridge, "_windows_immediate_ack", lambda sock: None, raising=False)
    return d


@pytest.mark.parametrize("recover", [True, False])
def test_short_video_body_reconnects_once_with_same_frame_barriers(monkeypatch, recover):
    from wireless_kvm.bridge import Bridge

    boot = "b" * 32
    jpeg = b"\xff\xd8synthetic\xff\xd9"
    headers = (f"HTTP/1.1 200 OK\r\nContent-Type: image/jpeg\r\nContent-Length: {len(jpeg)}\r\n"
               f"X-Frame-Id: 11\r\nX-Frame-Age-Ms: 5\r\nX-Boot-Id: {boot}\r\n\r\n").encode("ascii")

    def connection(data):
        conn = FakeConnection()
        response = http.client.HTTPResponse(types.SimpleNamespace(
            makefile=lambda *_: io.BytesIO(headers + data)))
        response.begin()
        conn.getresponse = lambda: response
        return conn

    first, second, control = connection(jpeg[:-2]), connection(jpeg if recover else jpeg[:-2]), FakeConnection()
    device = transport_device(monkeypatch, [first, second])
    device._control_conn = control
    bridge = Bridge(device)
    bridge.features["frame_meta"] = True
    bridge.frame_boot, bridge.last_frame = boot, 10

    if recover:
        assert bridge.screenshot(raw=True, min_input_age_ms=120)["frame_id"] == 11
    else:
        with pytest.raises(http.client.IncompleteRead):
            bridge.screenshot(raw=True, min_input_age_ms=120)
        assert bridge.last_frame == 10 and second.closed
    assert first.closed and first.calls == second.calls
    assert first.calls[0][:2] == ("GET", f"/frame?after=10&boot={boot}&min_input_age_ms=120")
    assert not control.calls and not control.closed


@pytest.mark.parametrize("path", ["/command", "/sequence?wait_ms=0"])
@pytest.mark.parametrize("during", ["request", "response", "read"])
@pytest.mark.parametrize("exception", [OSError, __import__("http.client", fromlist=["HTTPException"]).HTTPException])
def test_identical_post_resend_once(monkeypatch, path, during, exception):
    first, second = FakeConnection(exception("lost"), during=during), FakeConnection()
    d = transport_device(monkeypatch, [first, second])
    payload = b"exact bytes including session and seq"
    assert d.request("POST", path, payload)[0]["ok"]
    assert first.calls[0] == second.calls[0]
    assert first.closed and not second.closed
    assert second.calls[0][3]["Content-Type"] == ("application/octet-stream" if path.startswith("/sequence") else "application/json")


@pytest.mark.parametrize("path", ["/connect", "/release", "/command", "/sequence"])
def test_http_rejection_never_resent(monkeypatch, path):
    first, unused = FakeConnection(status=409), FakeConnection()
    d = transport_device(monkeypatch, [first, unused])
    with pytest.raises(ValueError, match="HTTP 409"):
        d.request("POST", path, b"payload")
    assert len(first.calls) == 1 and not unused.calls


def test_second_connection_failure_stops_and_no_retry_on_release(monkeypatch):
    first, second, unused = FakeConnection(OSError()), FakeConnection(OSError()), FakeConnection()
    d = transport_device(monkeypatch, [first, second, unused])
    with pytest.raises(OSError):
        d.request("POST", "/command", b"payload")
    assert len(first.calls) == len(second.calls) == 1 and not unused.calls
    d = transport_device(monkeypatch, [first, unused])
    with pytest.raises(OSError):
        d.request("POST", "/release", b"{}")
    assert not unused.calls


def test_idle_control_kept_and_get_sequence_reconnects(monkeypatch):
    first, second = FakeConnection(), FakeConnection()
    d = transport_device(monkeypatch, [first, second])
    d.request("POST", "/command", b"one")
    d._control_used_at = -100
    d.request("POST", "/command", b"two")
    assert len(first.calls) == 2 and not first.closed and not second.calls
    first.failure = OSError("closed")
    assert d.request("GET", "/sequence?seq=1&wait_ms=250")[0]["ok"]
    assert second.calls[0][1] == "/sequence?seq=1&wait_ms=250"


def test_socket_options_best_effort_and_windows_adapter(monkeypatch):
    import socket
    from wireless_kvm import bridge
    called = []
    monkeypatch.setattr(bridge, "_windows_immediate_ack", lambda sock: called.append(sock), raising=False)
    for failure in (False, True):
        sock = FakeSocket(failure)
        bridge._configure_control_socket(sock)
        assert (socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1) in sock.options
        assert (socket.IPPROTO_TCP, socket.TCP_NODELAY, 1) in sock.options
    assert len(called) == 2


@pytest.mark.parametrize("transport", ["sequence", "per_report"])
def test_bridge_resend_keeps_sequence_and_exactly_once(monkeypatch, transport):
    from wireless_kvm.bridge import Bridge
    from wireless_kvm.timeline import Compiler
    peer = FakeDeviceV3(lost_response_once=True)
    if transport == "per_report":
        peer.features = {}
    class PeerConnection(FakeConnection):
        def request(self, method, path, body, headers):
            self.calls.append((method, path, body, headers))
            self.answer = peer.request(method, path, body)[0]
        def getresponse(self):
            response = FakeResponse()
            response.read = lambda limit: json.dumps(self.answer).encode()
            return response
    first, second = PeerConnection(), PeerConnection()
    d = transport_device(monkeypatch, [first, second])
    b = Bridge(d)
    b.connect()
    steps = Compiler("robotic", layout="us").text("abc")
    result = b.run_steps(steps, "lost")
    assert result["outcome"] == "acknowledged" and b.seq == (1 if transport == "sequence" else len(steps))
    assert len(peer.reports) == len(steps) + (transport == "sequence")
    posts = [(p, payload) for m, p, payload in peer.calls if m == "POST" and p != "/connect"]
    assert len(posts) == (2 if transport == "sequence" else len(steps)+1) and posts[0] == posts[1]
    assert result["request_count"] == len(posts)


def test_frame_metadata_and_one_frame_barrier(monkeypatch):
    b, d, now = connected(monkeypatch)
    assert b.frame_meta()["boot_id"] == d.boot
    d.calls.clear()
    frame = b.screenshot(raw=True, min_input_age_ms=100)
    assert isinstance(frame["data"], bytes) and frame["crc"] and frame["stable"] >= 1
    assert len(d.calls) == frame["request_count"] == 1
    assert "min_input_age_ms=100" in d.calls[0][1]
    assert len(frame["round_trips_ms"]) == 1
    d.request("POST", "/sequence", body())
    with pytest.raises(ValueError, match="503"):
        b.screenshot(min_input_age_ms=100)
    now[0] += .2
    assert b.screenshot(min_input_age_ms=100)["frame_id"] > frame["frame_id"]


def test_legacy_barrier_and_1500ms_shortcut(monkeypatch):
    b, d, now = legacy(monkeypatch)
    assert b.frame_meta() is None and not d.calls
    original = d.request
    def next_frame(method, path, payload=b""):
        if path.startswith("/frame"):
            d.frame_id += 1
        return original(method, path, payload)
    d.request = next_frame
    first = b.screenshot(raw=True, min_input_age_ms=100)
    assert first["request_count"] == 2 and len(d.calls) == 2
    assert all("min_input_age_ms" not in p for _, p, _ in d.calls)
    d.calls.clear()
    now[0] += 1.5
    second = b.screenshot(raw=True, min_input_age_ms=100)
    assert second["request_count"] == 1 and len(d.calls) == 1


@pytest.mark.parametrize("value", [-1, 2001, 1.5, True])
def test_frame_barrier_prevalidated(monkeypatch, value):
    b, d, _ = connected(monkeypatch)
    with pytest.raises(ValueError):
        b.screenshot(min_input_age_ms=value)
    assert not d.calls


@pytest.mark.parametrize("header,value", [("x-frame-crc", "nothex"), ("x-frame-stable", "0")])
def test_invalid_frame_metadata_refused(monkeypatch, header, value):
    b, d, _ = connected(monkeypatch)
    original = d.request
    def invalid(method, path, payload=b""):
        result, headers, data = original(method, path, payload)
        headers[header] = value
        return result, headers, data
    d.request = invalid
    with pytest.raises(ValueError):
        b.screenshot(raw=True)


def test_benchmark_request_report_targets(capsys):
    from benchmark_wireless_sequence import main
    main()
    result = json.loads(capsys.readouterr().out)
    rows = result["measurements"]
    assert len(rows) == 12 and result["kind"] == "synthetic_request_counts"
    assert all(row["outcome"] == "acknowledged" for row in rows)
    robotic = next(row for row in rows if row["profile"] == "robotic" and row["transport"] == "sequence" and row["operation"] == "type_100")
    click = next(row for row in rows if row["profile"] == "robotic" and row["transport"] == "sequence" and row["operation"] == "click")
    assert robotic["requests"] <= 3 and robotic["reports"] <= 110
    assert click["requests"] == 1 and click["reports"] == 4
    for profile in ("robotic", "normal", "human"):
        for operation in ("type_100", "click"):
            pair = [r for r in rows if r["profile"] == profile and r["operation"] == operation]
            counts = {r["transport"]: r["reports"] for r in pair}
            assert counts["sequence"] == counts["per_report"] + 1


def test_cancel_between_chunks_does_not_double_count(monkeypatch):
    from wireless_kvm.timeline import Compiler
    b, d, _ = connected(monkeypatch)
    original = d.request
    class CancelAfterDone(dict):
        def get(self, key, default=None):
            if key == "input_age_ms":
                b.cancelled.set()
            return super().get(key, default)
    def stop(method, path, payload=b""):
        result = original(method, path, payload)
        if method == "POST" and path.startswith("/sequence"):
            return CancelAfterDone(result[0]), result[1], result[2]
        return result
    d.request = stop
    steps = Compiler("robotic", layout="us").text("ab" * 500)
    result = b.run_steps(steps, "stop-between")
    assert result["outcome"] == "unknown"
    assert result["reports_acknowledged"] == len(d.reports) == 400


def test_retained_absolute_timeline_ignores_later_held_state(monkeypatch):
    from wireless_kvm.timeline import Compiler
    b, d, _ = connected(monkeypatch)
    c = Compiler("robotic", layout="us")
    steps = c.move(.2, .3)
    first = b.run_steps(steps, "move", keyboard=c.keyboard, buttons=c.buttons)
    b.action("key_down", {"key": "ctrl"}, "hold")
    before = len(d.calls)
    assert b.run_steps(steps, "move", keyboard=c.keyboard, buttons=c.buttons) == first
    assert len(d.calls) == before


def test_sequence_large_step_and_empty_noop(monkeypatch):
    from wireless_kvm.timeline import Compiler
    b, d, _ = connected(monkeypatch)
    assert b.run_steps([], "empty")["outcome"] == "acknowledged"
    assert not d.calls and b.seq == 0
    assert b.run_steps(Compiler("robotic", layout="us").wait(10000), "long")["outcome"] == "acknowledged"


def test_lost_response_metrics_count_both_attempts(monkeypatch):
    first, second = FakeConnection(OSError("lost")), FakeConnection()
    d = transport_device(monkeypatch, [first, second])
    d.request("POST", "/sequence", b"payload")
    assert len(d.last_request_timings) == 2


def test_windows_immediate_ack_uses_fake_ioctl(monkeypatch):
    import ctypes
    from types import SimpleNamespace
    from wireless_kvm import bridge
    calls = []
    def ioctl(*args):
        calls.append(args)
        return -1  # Unavailable is harmless through the public configuration helper.
    monkeypatch.setattr(bridge, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(ctypes, "WinDLL", lambda *a, **kw: SimpleNamespace(WSAIoctl=ioctl), raising=False)
    bridge._configure_control_socket(FakeSocket())
    assert len(calls) == 1 and calls[0][0:2] == (123, 0x98000017)
    assert calls[0][2]._obj.value == 1


@pytest.mark.parametrize("report_ms,expected_local_waits", [(4, []), (50, [.75, .75, .75, .75, .60])])
def test_progress_driven_waits_fast_and_slow(monkeypatch, report_ms, expected_local_waits):
    from wireless_kvm.timeline import Compiler
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlsplit
    from wireless_kvm import bridge
    now, waits = [100.0], []
    def advance(seconds):
        now[0] += seconds
    d = FakeDeviceV3(clock=lambda: now[0], report_ms=report_ms, advance=advance)
    b = bridge.Bridge(d)
    monkeypatch.setattr(bridge, "time", SimpleNamespace(monotonic=lambda: now[0]))
    def wait(seconds):
        waits.append(seconds)
        advance(seconds)
        return b.cancelled.is_set()
    monkeypatch.setattr(b.cancelled, "wait", wait)
    b.connect()
    d.calls.clear()
    steps = Compiler("robotic", layout="us").text("ab" * 50)
    result = b.run_steps(steps, "progress")
    assert result["outcome"] == "acknowledged"
    assert waits == pytest.approx(expected_local_waits)
    assert now[0] == pytest.approx(100 + (len(steps) + 1) * report_ms / 1000)
    assert len(d.calls) == max(2, len(expected_local_waits) + 1)
    assert [parse_qs(urlsplit(path).query)["wait_ms"] for _, path, _ in d.calls] == [["250"]] * len(d.calls)


def test_progress_wait_estimate_separates_remaining_delays(monkeypatch):
    from wireless_kvm.timeline import Step
    b, d, now = connected(monkeypatch, running_polls=1)
    steps = [Step("relative", NEUTRAL, 100)] * 10
    original, waits = d.request, []
    def request(method, path, payload=b""):
        result, headers, data = original(method, path, payload)
        if method == "POST" and path.startswith("/sequence"):
            result.update(completed=2, elapsed_ms=210)
            d.retained["completed"] = 0  # Scripted fake still executes each report once.
        return result, headers, data
    def wait(seconds):
        waits.append(seconds)
        now[0] += seconds
        return False
    d.request = request
    monkeypatch.setattr(b.cancelled, "wait", wait)
    assert b.run_steps(steps, "delays")["outcome"] == "acknowledged"
    assert waits[0] == pytest.approx(.595)  # 8*(5ms report + 100ms delay) + 5ms barrier - 250ms


@pytest.mark.parametrize("neutral_at,expected_split", [(379, 380), (299, 400), (None, 400)])
def test_chunk_prefers_recent_neutral_boundary(monkeypatch, neutral_at, expected_split):
    from wireless_kvm.timeline import Step
    from wireless_kvm.sequence_wire import validate_sequence
    b, d, _ = connected(monkeypatch)
    steps = [Step("relative", KEY)] * 450
    if neutral_at is not None:
        steps[neutral_at] = Step("relative", NEUTRAL)
    steps.append(Step("relative", NEUTRAL))
    result = b.run_steps(steps, "neutral-split")
    assert result["outcome"] == "acknowledged"
    chunks = [validate_sequence(payload) for method, path, payload in d.calls
              if method == "POST" and path.startswith("/sequence")]
    assert len(chunks[0].steps) == expected_split
    assert [s.report for chunk in chunks for s in chunk.steps] == [s.report for s in steps] + [NEUTRAL]
    assert len(d.reports) == len(steps) + 1


@pytest.mark.parametrize("baud,expected", [(None, 18), (38400, 18), (250000, 4),
    (115200, 7), (9600, 40), (1, 40), (2000000000, 2), (0, 18), ("bad", 18)])
def test_bridge_report_time_from_connect_and_status(monkeypatch, baud, expected):
    b, d, _ = connected(monkeypatch)
    original = d._status
    def status():
        result = original()
        if baud is None:
            result.pop("uart_baud")
        else:
            result["uart_baud"] = baud
        return result
    d._status = status
    b.connect()
    assert b.link_report_ms == expected
    d._status = lambda: dict(original(), uart_baud=250000)
    b.status()
    assert b.link_report_ms == 4


@pytest.mark.parametrize("pinned", [False, True])
def test_device_certificate_anchor_and_hostname_mode_without_io(monkeypatch, pinned):
    import ssl
    from pathlib import Path
    from wireless_kvm.bridge import Device
    anchors = []
    monkeypatch.setattr(ssl.SSLContext, "load_verify_locations", lambda context, cafile=None, capath=None, cadata=None:
                        anchors.append({"cafile": cafile, "capath": capath, "cadata": cadata}))
    monkeypatch.setattr(ssl.SSLContext, "load_default_certs", lambda *a, **kw: pytest.fail("Only device certificate may be trusted"))
    monkeypatch.setattr(ssl.SSLContext, "set_default_verify_paths", lambda *a, **kw: pytest.fail("No system trust roots"))
    monkeypatch.setattr(Path, "read_text", lambda *a, **kw: "a" * 64)
    d = Device("https://192.0.2.99", "synthetic-token", "synthetic-device-certificate", pin_certificate=pinned)
    assert anchors == [{"cafile": "synthetic-device-certificate", "capath": None, "cadata": None}]
    assert d.context.verify_mode == ssl.CERT_REQUIRED
    assert d.context.check_hostname is not pinned
    assert d.context.cert_store_stats()["x509"] == 0  # Loader stubbed: no certificate or credential read.
    assert d._control_conn is d._video_conn is None


@pytest.mark.parametrize("final", ["neutral", "keyboard", "button", "absolute", "legacy"])
def test_timeline_delivery_barrier_tracks_final_state(monkeypatch, final):
    from wireless_kvm.timeline import Compiler
    b, d, _ = connected(monkeypatch)
    c = Compiler("robotic", layout="fr")
    if final == "legacy":
        b.features = {}
    steps = c.text("abc")
    if final == "keyboard":
        steps += c.hold("ctrl+a")
    elif final == "button":
        c.buttons = 1
        steps += c.wait(0)
    elif final == "absolute":
        steps += c.move(.3, .4)
    expected = final in ("neutral", "absolute")
    before = c.keyboard, c.buttons
    result = b.run_steps(steps, "barrier", keyboard=c.keyboard, buttons=c.buttons)
    assert result["outcome"] == "acknowledged"
    assert result["delivery_barrier"] is expected
    assert result["delivery_barrier_reports"] == int(expected)
    assert result["reports_total"] == result["reports_acknowledged"] == len(steps) + int(expected)
    assert len(d.reports) == len(steps) + int(expected)
    if expected:
        assert d.reports[-1] == (OP_REPORT, NEUTRAL)
        from wireless_kvm.sequence_wire import validate_sequence
        last = validate_sequence(d.last_payload).steps[-1]
        assert last == WireStep(OP_REPORT, NEUTRAL, 0)
    assert (c.keyboard, c.buttons) == before
    assert b._keyboard(b.held) == c.keyboard and b.buttons == c.buttons


def test_failure_on_delivery_barrier_releases_once_without_replay(monkeypatch):
    from wireless_kvm.timeline import Compiler
    c = Compiler("robotic", layout="us")
    steps = c.text("abc")
    b, d, _ = connected(monkeypatch, fail_at=len(steps))
    result = b.run_steps(steps, "failed-barrier", keyboard=c.keyboard, buttons=c.buttons)
    assert result["outcome"] == "unknown" and result["delivery_barrier"] is False
    assert result["delivery_barrier_reports"] == 1
    assert result["reports_total"] == len(steps) + 1
    assert result["reports_acknowledged"] == len(steps)
    assert len(d.reports) == len(steps) and result["physical_release_confirmed"] is True
    assert sum(p == "/release" for _, p, _ in d.calls) == 1
    assert sum(m == "POST" and p.startswith("/sequence") for m, p, _ in d.calls) == 1
    calls = len(d.calls)
    assert b.run_steps(steps, "failed-barrier") == result
    assert len(d.calls) == calls and b.session is None
