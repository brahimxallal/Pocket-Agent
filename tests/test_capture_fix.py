"""Stale-capture stage diagnostics; synthetic devices only (no images of a real screen)."""
import io
import math
import types

import pytest
from PIL import Image

from agent_kit.kvm_client import LocalKVMError
from agent_kit.wireless_client import WirelessAgentClient
from wireless_kvm.bridge import Bridge, FrameError

BOOT = "b" * 32
_stream = io.BytesIO()
Image.new("RGB", (32, 18), "white").save(_stream, "JPEG")
JPEG = _stream.getvalue()
NUMBERS = {"header_age_ms", "round_trip_ms", "age_upper_bound_ms", "download_bound_ms",
           "processing_ms", "limit_ms", "bytes", "backoff_ms"}
ENUMS = {"stage": {"download", "processing"}, "attempt": {"fetch", "barrier", "refetch"}}


class AgedDevice:
    """Serves synthetic JPEGs whose header ages come from ``ages`` in order."""

    def __init__(self, *ages, on_frame=None):
        self.calls, self.ages, self.frame_id, self.on_frame = [], list(ages), 1, on_frame

    def request(self, method, path, body=b""):
        self.calls.append((method, path))
        if method == "GET" and path == "/status":
            return {"boot_id": BOOT, "control_connected": False, "killed": False,
                    "video": {"streaming": True, "width": 32, "height": 18}}, {}, b""
        if method == "GET" and path.startswith("/frame?"):
            self.frame_id += 1
            if self.on_frame is not None:
                self.on_frame(self.frame_id)
            age = self.ages.pop(0) if self.ages else 5
            return None, {"x-frame-id": str(self.frame_id), "x-frame-age-ms": str(age),
                          "x-boot-id": BOOT}, JPEG
        raise AssertionError(f"unexpected {method} {path}")


def make(*ages, on_frame=None):
    device = AgedDevice(*ages, on_frame=on_frame)
    return WirelessAgentClient(Bridge(device), layout="us"), device


def frame_gets(device):
    return [path for method, path in device.calls if path.startswith("/frame")]


def assert_read_only(device):
    assert all(method == "GET" and path.partition("?")[0] in ("/status", "/frame")
               for method, path in device.calls)


def assert_safe(diagnostics):
    assert set(diagnostics) <= NUMBERS | set(ENUMS)
    for key, value in diagnostics.items():
        if key in ENUMS:
            assert value in ENUMS[key]
        else:
            assert type(value) in (int, float) and math.isfinite(value) and value >= 0


@pytest.mark.parametrize("method,gets,attempt", [("screenshot", 3, "refetch"), ("frame", 2, "fetch")])
def test_download_stale_reports_numeric_stage_without_image_or_input(method, gets, attempt):
    client, device = make(5, 800, 800)
    with pytest.raises(LocalKVMError) as caught:
        getattr(client, method)()
    error = caught.value
    assert error.code == "no_screen" and error.body["capture_reason"] == "frame_stale"
    diagnostics = error.body["capture_diagnostics"]
    assert_safe(diagnostics)
    assert diagnostics["stage"] == "download" and diagnostics["attempt"] == attempt
    assert diagnostics.get("backoff_ms") == (250 if attempt == "refetch" else None)
    assert diagnostics["limit_ms"] == 750 and diagnostics["header_age_ms"] == 800
    assert diagnostics["bytes"] == len(JPEG)
    assert diagnostics["age_upper_bound_ms"] == pytest.approx(
        diagnostics["header_age_ms"] + diagnostics["round_trip_ms"], abs=0.02)
    assert diagnostics["age_upper_bound_ms"] > 750
    assert "download" in error.describe()
    # Fresh observe: discard + candidate + at most one refetch. Engine frame: no refetch.
    assert len(frame_gets(device)) == gets
    assert_read_only(device)


def test_one_backoff_refetch_can_recover_and_keeps_the_watermark():
    client, device = make(5, 800, 5)
    shot = client.screenshot()
    assert shot.freshness == "fresh" and shot.source_seq == 4 and shot.source_age_ms <= 750
    gets = frame_gets(device)
    assert len(gets) == 3 and "after=2" in gets[1] and "after=2" in gets[2]
    assert_read_only(device)


@pytest.mark.parametrize("stop", ["pause", "close"])
def test_stop_during_backoff_skips_refetch_and_admits_nothing(monkeypatch, stop):
    import agent_kit.wireless_client as module
    client, device = make(5, 800)
    real = module.time

    def sleep(seconds):
        if stop == "pause":
            client._stop_local()
        else:
            client._stop_local(closing=True)
        real.sleep(min(seconds, 0.001))

    monkeypatch.setattr(module, "time", types.SimpleNamespace(monotonic=real.monotonic, sleep=sleep))
    with pytest.raises(LocalKVMError) as caught:
        client.screenshot()
    assert caught.value.code in ("stale_control", "cancelled")
    assert len(frame_gets(device)) == 2  # no refetch after the stop
    assert_read_only(device)


@pytest.mark.parametrize("method", ["screenshot", "frame"])
def test_processing_stale_reports_processing_stage(monkeypatch, method):
    import agent_kit.wireless_client as module
    client, device = make(5, 700)
    ticks = iter([100.0])
    monkeypatch.setattr(module, "time", types.SimpleNamespace(
        monotonic=lambda: next(ticks, 102.4)))
    with pytest.raises(LocalKVMError) as caught:
        getattr(client, method)()
    diagnostics = caught.value.body["capture_diagnostics"]
    assert caught.value.body["capture_reason"] == "frame_stale"
    assert_safe(diagnostics)
    assert diagnostics["stage"] == "processing" and diagnostics["limit_ms"] == 3000
    assert diagnostics["processing_ms"] == pytest.approx(2400, abs=0.01)
    assert diagnostics["download_bound_ms"] >= 700
    assert diagnostics["age_upper_bound_ms"] == pytest.approx(
        diagnostics["download_bound_ms"] + diagnostics["processing_ms"], abs=0.02)
    assert "processing" in caught.value.describe()
    assert len(frame_gets(device)) == 2
    assert_read_only(device)


def test_legacy_barrier_candidate_is_labelled_separately():
    bridge = Bridge(AgedDevice(800))
    bridge.last_input = 1e12  # input "just now": legacy firmware needs a barrier frame first
    with pytest.raises(FrameError) as caught:
        bridge.screenshot(raw=True, min_input_age_ms=0)
    assert caught.value.details["stage"] == "download"
    assert caught.value.details["attempt"] == "barrier"


def test_diagnostics_are_allowlisted_and_screen_free(monkeypatch):
    client, device = make()

    def rejected(**kwargs):
        raise FrameError("frame_stale", "invented-private-sentinel", {
            "stage": "processing", "attempt": "invented-private-sentinel", "header_age_ms": 800.0,
            "round_trip_ms": math.nan, "bytes": True, "text": "invented-private-sentinel",
            "processing_ms": -1, "limit_ms": 750})

    monkeypatch.setattr(client.bridge, "screenshot", rejected)
    with pytest.raises(LocalKVMError) as caught:
        client.screenshot()
    assert caught.value.body["capture_diagnostics"] == {
        "stage": "processing", "header_age_ms": 800.0, "limit_ms": 750}
    for text in (repr(caught.value.body), str(caught.value), caught.value.describe()):
        assert "invented-private-sentinel" not in text


@pytest.mark.parametrize("error", [TimeoutError("invented-private-sentinel"),
                                   FrameError("frame_reused", "invented-private-sentinel")])
def test_other_capture_errors_carry_no_stale_diagnostics(monkeypatch, error):
    client, _ = make()

    def failed(**kwargs):
        raise error

    monkeypatch.setattr(client.bridge, "screenshot", failed)
    with pytest.raises(LocalKVMError) as caught:
        client.screenshot()
    assert "capture_diagnostics" not in caught.value.body
    assert "invented-private-sentinel" not in caught.value.describe()


@pytest.mark.parametrize("ages", [(5, 5), (5, 800)])
def test_pause_during_download_admits_no_image_and_sends_no_input(ages):
    client = None

    def pause_on_candidate(frame_id):
        if frame_id == 3:
            client._stop_local()  # console Pause while the candidate GET is in flight

    client, device = make(*ages, on_frame=pause_on_candidate)
    epoch = client.local_state()["agent"]["control_epoch"]
    with pytest.raises(LocalKVMError) as caught:
        client.screenshot()
    assert caught.value.code in ("stale_control", "no_screen")
    assert client.local_state()["agent"]["control_epoch"] != epoch
    assert len(frame_gets(device)) == 2
    assert_read_only(device)


class PhasedScreen:
    """docs/research/probes/phone_frame_age.py device plus /status, on a simulated clock."""

    def __init__(self, interval, transfer, phase, uplink=10.0):
        self.interval, self.transfer, self.phase, self.uplink = interval, transfer, phase, uplink
        self.now, self.log, self.calls = 10.0 * interval, [], []

    def latest(self, t):
        return int((t - self.phase) // self.interval) + 1

    def request(self, method, path, body=b""):
        self.calls.append((method, path))
        if path == "/status":
            return AgedDevice().request(method, path)[0], {}, b""
        assert method == "GET" and path.startswith("/frame?")
        query = dict(part.split("=", 1) for part in path.partition("?")[2].split("&"))
        after = int(query["after"]) if query.get("boot") == BOOT else 0
        arrive = t = self.now + self.uplink
        while t < arrive + 450 and self.latest(t) <= after:
            t += 10
        frame = self.latest(t)
        published = self.phase + (frame - 1) * self.interval
        if t - published > 500 or frame <= after:
            self.now = t + self.uplink
            raise ValueError("Device rejected request (HTTP 503)")
        self.now = t + self.transfer
        self.log.append(self.now - published)  # true age at receipt
        return None, {"x-frame-id": str(frame), "x-frame-age-ms": str(int(t - published)),
                      "x-boot-id": BOOT}, JPEG


def sweep(monkeypatch, interval, transfer, *, backoff):
    import agent_kit.wireless_client as client_module
    import wireless_kvm.bridge as bridge_module
    stale = 0
    for phase in range(0, interval, 5):
        device = PhasedScreen(interval, transfer, float(phase))

        def sleep(seconds, device=device):
            device.now += seconds * 1000

        clock = types.SimpleNamespace(monotonic=lambda device=device: device.now / 1000, sleep=sleep)
        monkeypatch.setattr(bridge_module, "time", clock)
        monkeypatch.setattr(client_module, "time", clock)
        client = WirelessAgentClient(Bridge(device), layout="us")
        started = device.now
        try:
            if backoff:
                shot = client.screenshot()
                assert shot.source_age_ms <= 750
            else:  # Baseline: the pre-change Bridge sequence used by fresh observe.
                client.bridge.discard_frame()
                client.bridge.screenshot(raw=True)
            assert device.log[-1] < 750  # an admitted image is never truly stale
        except (LocalKVMError, FrameError) as exc:
            assert getattr(exc, "body", {}).get("capture_reason", "frame_stale") == "frame_stale"
            stale += 1
        gets = frame_gets(device)
        assert len(gets) <= 3 and gets.count(gets[-1]) == len(gets) - 1  # same watermark
        assert_read_only(device)
        # Error-only cost: one 250 ms backoff plus one GET, nothing on success.
        assert device.now - started <= 2 * (10 + 450 + transfer) + 250 + 10 + 450 + transfer
    return stale, interval // 5


@pytest.mark.parametrize("interval,transfer", [(430, 383), (430, 453), (500, 420)])
def test_fixed_backoff_recovers_saved_stale_cadence_cases(monkeypatch, interval, transfer):
    before, total = sweep(monkeypatch, interval, transfer, backoff=False)
    after, _ = sweep(monkeypatch, interval, transfer, backoff=True)
    print(f"\nI={interval} T={transfer}: stale {before}/{total} -> {after}/{total} with one 250 ms backoff")
    assert before > 0 and after < before


def test_fixed_backoff_is_not_a_universal_fix(monkeypatch):
    # T + 2*uplink + backoff = 723 ms ~ 2 intervals: the refetch samples nearly
    # the same capture phase, so most stale phases stay stale (no promise).
    before, total = sweep(monkeypatch, 355, 453, backoff=False)
    after, _ = sweep(monkeypatch, 355, 453, backoff=True)
    print(f"\nI=355 T=453: stale {before}/{total} -> {after}/{total}")
    assert after > 0


def test_observe_tool_error_carries_diagnostics(tmp_path):
    from agent_kit.action_safety import ApprovalStore
    from agent_kit.agentic_server import AgenticMcpServer
    from agent_kit.perception import PerceptionEngine
    client, device = make(5, 800, 800)
    server = AgenticMcpServer(client, approvals=ApprovalStore(tmp_path / "approval.sqlite3"),
                              perception=PerceptionEngine(detector=lambda _: []))
    result = server.call_tool({"name": "observe", "arguments": {}})
    assert result["isError"] is True
    data = result["structuredContent"]
    assert data["code"] == "no_screen" and data["capture_reason"] == "frame_stale"
    assert data["capture_diagnostics"]["stage"] == "download"
    assert not any(block.get("type") == "image" for block in result["content"])
    assert_read_only(device)
