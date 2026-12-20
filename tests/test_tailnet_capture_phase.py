"""Tailnet capture scheduling with synthetic frames and clocks; no hardware."""
import http.client
import types

import pytest

from agent_kit.kvm_client import LocalKVMError
from agent_kit.wireless_client import WirelessAgentClient
from wireless_kvm.bridge import Bridge, Device
from test_capture_fix import BOOT, JPEG
from test_wireless_sequence import FakeConnection, transport_device


class Clock:
    def __init__(self):
        self.now, self.sleeps, self.on_sleep = 1.0, [], None

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        if self.on_sleep:
            self.on_sleep()


class TailnetDevice(Device):
    def __init__(self, clock):
        self.clock, self.proxy = clock, ("127.0.0.1", 1055)
        self.calls, self.frame_id, self.last_request_timings = [], 10, []
        self.metadata = []
        self.metadata_hook = None
        self.frame_age, self.transfer = 20, .6
        self.frame_ages, self.frame_boot = [], BOOT
        self.meta_enabled, self.capture_epoch = True, 4
        self.prepared = 0

    def prepare_video(self):
        self.prepared += 1

    def video_metadata(self):
        self.calls.append(("GET", "/frames"))
        self.clock.now += .02
        if self.metadata_hook:
            self.metadata_hook()
        result = {"boot_id": BOOT, "capture_epoch": self.capture_epoch,
                  "id": self.frame_id + 1, "age_ms": 20, "interval_ms": 200}
        if self.metadata:
            change = self.metadata.pop(0)
            if isinstance(change, Exception):
                raise change
            result.update(change)
        return result

    def request(self, method, path, body=b""):
        self.calls.append((method, path))
        assert method == "GET"
        if path == "/status":
            return {"boot_id": BOOT, "control_connected": False, "killed": False,
                    "features": {"frame_meta": self.meta_enabled},
                    "video": {"streaming": True, "width": 32, "height": 18,
                              "capture_epoch": self.capture_epoch}}, {}, b""
        assert path.startswith("/frame?")
        self.clock.now += self.transfer
        self.frame_id += 1
        self.last_request_timings = [self.transfer * 1000]
        age = self.frame_ages.pop(0) if self.frame_ages else self.frame_age
        return None, {"x-frame-id": str(self.frame_id), "x-boot-id": self.frame_boot,
                      "x-capture-epoch": str(self.capture_epoch),
                      "x-frame-age-ms": str(age)}, JPEG


def make(monkeypatch):
    import agent_kit.wireless_client as client_module
    import wireless_kvm.bridge as bridge_module
    clock = Clock()
    timer = types.SimpleNamespace(monotonic=clock.monotonic, sleep=clock.sleep)
    monkeypatch.setattr(client_module, "time", timer)
    monkeypatch.setattr(bridge_module, "time", timer)
    device = TailnetDevice(clock)
    client = WirelessAgentClient(Bridge(device), layout="us")
    return client, device, clock


def images(device):
    return [path for _, path in device.calls if path.startswith("/frame?")]


@pytest.mark.parametrize("method", ["screenshot", "frame"])
def test_selects_recent_phase_without_advancing_watermark(monkeypatch, method):
    client, device, clock = make(monkeypatch)
    device.metadata = [{"age_ms": 170}, {"age_ms": 20}]
    result = getattr(client, method)()
    assert len([p for _, p in device.calls if p == "/frames"]) == 2
    assert len(images(device)) == (2 if method == "screenshot" else 1)
    assert ("after=11" if method == "screenshot" else "after=0") in images(device)[-1]
    assert clock.sleeps and max(clock.sleeps) <= .025
    assert all(m == "GET" for m, _ in device.calls)
    if method == "screenshot":
        assert result.source_age_ms == pytest.approx(620)
    else:
        result.image.close()


@pytest.mark.parametrize("legacy", ["lan", "no_metadata", "no_epoch"])
def test_legacy_routes_skip_phase(monkeypatch, legacy):
    client, device, clock = make(monkeypatch)
    if legacy == "lan":
        device.proxy = None
    elif legacy == "no_metadata":
        device.meta_enabled = False
    else:
        device.capture_epoch = None
    client.screenshot()
    assert not any(p == "/frames" for _, p in device.calls) and not clock.sleeps


@pytest.mark.parametrize("change", [
    {"age_ms": -1}, {"age_ms": True}, {"age_ms": float("nan")},
    {"id": "12"}, {"interval_ms": -1}, {"interval_ms": float("inf")},
    {"boot_id": "c" * 32}, {"capture_epoch": 5},
])
def test_bad_metadata_never_starts_image_download(monkeypatch, change):
    client, device, _ = make(monkeypatch)
    device.metadata = [change]
    with pytest.raises(LocalKVMError):
        client.frame(after_input=False)
    assert not images(device)


@pytest.mark.parametrize("during", ["metadata", "wait"])
def test_epoch_change_interrupts_before_image(monkeypatch, during):
    client, device, clock = make(monkeypatch)
    device.metadata = [{"age_ms": 170}]
    if during == "metadata":
        device.metadata_hook = client._stop_local
    else:
        clock.on_sleep = client._stop_local
    with pytest.raises(LocalKVMError):
        client.frame(after_input=False)
    assert not images(device) and client.bridge.cancelled.is_set()
    assert len(clock.sleeps) <= 1


def test_observation_when_already_paused_does_not_resume(monkeypatch):
    client, device, _ = make(monkeypatch)
    client._stop_local()
    shot = client.screenshot(fresh=False)
    assert shot.freshness == "fresh" and any(p == "/frames" for _, p in device.calls)
    assert client._paused and client.bridge.cancelled.is_set()
    assert all(m == "GET" for m, _ in device.calls)


def test_phase_exhaustion_keeps_normal_frame_validation(monkeypatch):
    client, device, clock = make(monkeypatch)
    device.metadata = [{"age_ms": 170}] * 20
    started = clock.now
    shot = client.screenshot(fresh=False)
    assert len([p for _, p in device.calls if p == "/frames"]) <= 8
    assert clock.now - started <= 1.625 and len(images(device)) == 1
    assert shot.freshness == "fresh" and shot.source_age_ms == pytest.approx(620)


@pytest.mark.parametrize("method", ["screenshot", "frame"])
@pytest.mark.parametrize("rtt_ms", [80, 150])
def test_slow_metadata_does_not_prevent_a_valid_frame(monkeypatch, method, rtt_ms):
    client, device, clock = make(monkeypatch)
    def delay_metadata():
        clock.now += (rtt_ms - 20) / 1000
    device.metadata_hook = delay_metadata
    result = getattr(client, method)()
    assert len([p for _, p in device.calls if p == "/frames"]) == 1
    assert len(images(device)) == (2 if method == "screenshot" else 1)
    assert not clock.sleeps
    if method == "screenshot":
        assert result.source_age_ms == pytest.approx(620)
    else:
        result.image.close()


@pytest.mark.parametrize("failure", ["stale", "reused"])
def test_phase_exhaustion_cannot_admit_invalid_frame(monkeypatch, failure):
    client, device, _ = make(monkeypatch)
    device.metadata = [{"age_ms": 170}] * 20
    if failure == "stale":
        device.frame_age = 200
    else:
        client.bridge.frame_boot, client.bridge.last_frame = BOOT, 50
    with pytest.raises(LocalKVMError) as caught:
        client.frame(after_input=False)
    assert caught.value.body["capture_reason"] == "frame_" + failure
    assert len(images(device)) == (2 if failure == "stale" else 1)
    if failure == "stale":
        assert caught.value.body["capture_diagnostics"]["stage"] == "download"


def test_slow_bad_metadata_still_stops_before_image(monkeypatch):
    client, device, clock = make(monkeypatch)
    def delay_metadata():
        clock.now += .1
    device.metadata_hook = delay_metadata
    device.metadata = [{"age_ms": True}]
    with pytest.raises(LocalKVMError) as caught:
        client.frame(after_input=False)
    assert caught.value.body["capture_reason"] == "capture_failed"
    assert not images(device)


def test_closed_idle_video_socket_preserves_existing_frame_reconnect(monkeypatch):
    client, device, _ = make(monkeypatch)
    device.metadata = [ConnectionError("synthetic idle close")]
    frame = client.frame(after_input=False)
    frame.image.close()
    assert len(images(device)) == 1
    assert len([p for _, p in device.calls if p == "/frames"]) == 1


def test_new_boot_uses_zero_phase_watermark_without_mutating_old_one(monkeypatch):
    client, device, _ = make(monkeypatch)
    client.bridge.frame_boot, client.bridge.last_frame = "c" * 32, 99999
    device.metadata_hook = lambda: pytest.fail("metadata changed watermark") if client.bridge.last_frame != 99999 else None
    frame = client.frame(after_input=False)
    frame.image.close()
    assert client.bridge.frame_boot == BOOT and client.bridge.last_frame == 11


def test_metadata_transport_failure_does_not_skip_new_pause(monkeypatch):
    client, device, _ = make(monkeypatch)
    device.metadata = [ConnectionError("synthetic idle close")]
    device.metadata_hook = client._stop_local
    with pytest.raises(LocalKVMError) as caught:
        client.frame(after_input=False)
    assert caught.value.code == "stale_control" and not images(device)


def test_epoch_is_rechecked_immediately_before_frame(monkeypatch):
    client, device, _ = make(monkeypatch)
    def pause_after_phase(epoch):
        client._stop_local()
        return None
    monkeypatch.setattr(client, "_tailnet_capture_phase", pause_after_phase)
    with pytest.raises(LocalKVMError) as caught:
        client.frame(after_input=False)
    assert caught.value.code == "stale_control" and not images(device)


@pytest.mark.parametrize("epoch", [None, True, -1, 5])
def test_bad_capture_generation_invalidates_source(monkeypatch, epoch):
    client, device, _ = make(monkeypatch)
    client.status()
    client._source, client._dimensions = "old-source", (32, 18)
    device.metadata = [{"capture_epoch": epoch}]
    with pytest.raises(LocalKVMError) as caught:
        client.frame(after_input=False)
    assert caught.value.code == "stale_observation"
    assert client._source is None and client._dimensions is None
    assert client.bridge.cancelled.is_set() and not images(device)


def test_boot_change_during_download_retains_stop_outcome(monkeypatch):
    client, device, _ = make(monkeypatch)
    device.frame_boot = "c" * 32
    with pytest.raises(LocalKVMError) as caught:
        client.frame(after_input=False)
    assert caught.value.code == "stale_observation"
    assert client._paused and client.bridge.cancelled.is_set()


def test_zero_interval_after_first_publication_can_wait(monkeypatch):
    client, device, clock = make(monkeypatch)
    device.metadata = [{"age_ms": 170, "interval_ms": 0}, {"age_ms": 20}]
    frame = client.frame(after_input=False)
    frame.image.close()
    assert sum(clock.sleeps) >= .009 and len(images(device)) == 1


@pytest.mark.parametrize("error", [TimeoutError("synthetic"), http.client.IncompleteRead(b""), ValueError("HTTP 503")])
def test_other_metadata_failures_do_not_fall_back(monkeypatch, error):
    client, device, _ = make(monkeypatch)
    device.metadata = [error]
    with pytest.raises(LocalKVMError):
        client.frame(after_input=False)
    assert not images(device)


def test_later_idle_failure_falls_back_once(monkeypatch):
    client, device, _ = make(monkeypatch)
    device.metadata = [{"age_ms": 170}, ConnectionError("synthetic idle close")]
    frame = client.frame(after_input=False)
    frame.image.close()
    assert len(images(device)) == 1 and len([p for _, p in device.calls if p == "/frames"]) == 2


def test_existing_refetch_keeps_discard_watermark_for_both_preflights(monkeypatch):
    client, device, _ = make(monkeypatch)
    marks = []
    device.metadata_hook = lambda: marks.append(client.bridge.last_frame)
    device.frame_ages = [5, 200, 20]
    client.screenshot()
    assert marks == [11, 11] and len(images(device)) == 3
    assert images(device)[1] == images(device)[2]


def test_fresh_last_sample_started_in_budget_can_complete(monkeypatch):
    client, device, clock = make(monkeypatch)
    device.metadata = [{"age_ms": 100, "interval_ms": 241}] * 7 + [{"age_ms": 20}]
    started = clock.now
    frame = client.frame(after_input=False)
    frame.image.close()
    assert 1.6 < clock.now - started < 1.65 and len(images(device)) == 1
    assert len([p for _, p in device.calls if p == "/frames"]) == 8


def test_download_freshness_remains_enforced_after_phase(monkeypatch):
    client, device, _ = make(monkeypatch)
    device.frame_age = 200
    with pytest.raises(LocalKVMError) as caught:
        client.frame(after_input=False)
    assert caught.value.body["capture_reason"] == "frame_stale"
    assert caught.value.body["capture_diagnostics"]["attempt"] == "refetch"
    assert len(images(device)) == 2


def test_engine_refetch_recovers_without_replaying_input_or_losing_barrier(monkeypatch):
    client, device, _ = make(monkeypatch)
    client.bridge.frame_boot, client.bridge.last_frame = BOOT, 9
    device.frame_ages = [200, 20]
    frame = client.frame(min_input_age_ms=250)
    frame.image.close()
    assert frame.frame_id == 12
    assert images(device) == [f"/frame?after=9&boot={BOOT}&min_input_age_ms=250"] * 2
    assert all(method == "GET" for method, _ in device.calls)


def test_metadata_uses_only_existing_video_tls_socket(monkeypatch):
    video, control = FakeConnection(), FakeConnection()
    device = transport_device(monkeypatch, [])
    device._video_conn, device._control_conn = video, control
    assert device.video_metadata() == {"ok": True}
    assert video.calls[0][:2] == ("GET", "/frames") and not control.calls
    assert not video.closed and not control.closed


def test_metadata_failure_closes_video_without_retry_or_control_cleanup(monkeypatch):
    video, control = FakeConnection(ConnectionError("synthetic loss")), FakeConnection()
    device = transport_device(monkeypatch, [])
    device._video_conn, device._control_conn = video, control
    with pytest.raises(ConnectionError):
        device.video_metadata()
    assert len(video.calls) == 1 and video.closed
    assert not control.calls and not control.closed
