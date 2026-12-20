"""Synthetic timing probe for intermittent wireless frame_stale (no devices, no images).

The fake device mirrors firmware/esp32s3_capture/src/video.cpp video_snapshot():
poll every 10 ms for up to 450 ms until a frame newer than ``after`` exists,
select the latest frame, 503 if it is older than 500 ms, report X-Frame-Age-Ms
at selection, then spend ``transfer_ms`` delivering the JPEG. The real
wireless_kvm.bridge.Bridge discard_frame()+screenshot() path is exercised on a
simulated monotonic clock.
"""
import types

import pytest

import wireless_kvm.bridge as bridge_module
from wireless_kvm.bridge import Bridge, FrameError

JPEG = b"\xff\xd8" + bytes(16) + b"\xff\xd9"
BOOT = "a" * 32


class PhasedDevice:
    def __init__(self, interval_ms, transfer_ms, phase_ms, uplink_ms=10.0):
        self.interval, self.transfer, self.phase, self.uplink = interval_ms, transfer_ms, phase_ms, uplink_ms
        self.now = 10.0 * interval_ms  # steady stream already running
        self.log = []

    def published_at(self, frame_id):
        return self.phase + (frame_id - 1) * self.interval

    def latest(self, t):
        return int((t - self.phase) // self.interval) + 1

    def request(self, method, path, body=b""):
        assert method == "GET" and path.startswith("/frame?")
        query = dict(part.split("=", 1) for part in path.partition("?")[2].split("&"))
        after = int(query["after"]) if query.get("boot") == BOOT else 0
        arrive = t = self.now + self.uplink
        while t < arrive + 450 and self.latest(t) <= after:
            t += 10
        frame = self.latest(t)
        age = t - self.published_at(frame)
        if age > 500 or frame <= after:
            self.now = t + self.uplink
            raise ValueError("Device rejected request (HTTP 503)")
        self.now = t + self.transfer
        self.log.append({"id": frame, "wait_ms": t - arrive, "header_age_ms": age,
                         "true_age_at_receipt_ms": self.now - self.published_at(frame)})
        return None, {"x-frame-id": str(frame), "x-frame-age-ms": str(int(age)), "x-boot-id": BOOT}, JPEG


def observe(monkeypatch, device, retries=0):
    """Same Bridge calls as WirelessAgentClient.screenshot(fresh=True)."""
    monkeypatch.setattr(bridge_module, "time", types.SimpleNamespace(monotonic=lambda: device.now / 1000))
    bridge = Bridge(device)
    bridge.discard_frame()
    for attempt in range(retries + 1):
        try:
            frame = bridge.screenshot(raw=True)
            return "ok", frame["age_upper_bound_ms"], attempt
        except FrameError as exc:
            if exc.code != "frame_stale" or attempt == retries:
                return exc.code, None, attempt
        except ValueError:
            return "capture_failed", None, attempt


def sweep(monkeypatch, interval, transfer, retries=0):
    rows = []
    for phase in range(0, int(interval), 5):
        device = PhasedDevice(interval, transfer, float(phase))
        outcome, bound, attempt = observe(monkeypatch, device, retries)
        rows.append((phase, outcome, bound, attempt, device.log))
    return rows


# Measured on the phone route (specs/pocket-upgrades/phone-control-repair.md):
# selection ages 290-429 ms (so the 1080p cadence is >=~430 ms) and 227 KB
# transfers of 383-453 ms.
@pytest.mark.parametrize("interval,transfer", [(430, 383), (430, 453), (500, 420), (300, 420), (430, 250)])
def test_stale_rate_depends_on_capture_phase_not_on_a_bookkeeping_error(monkeypatch, interval, transfer):
    rows = sweep(monkeypatch, interval, transfer)
    stale = [row for row in rows if row[1] == "frame_stale"]
    other = sorted({row[1] for row in rows} - {"ok", "frame_stale"})
    once = sweep(monkeypatch, interval, transfer, retries=1)
    still_stale = sum(row[1] == "frame_stale" for row in once)
    print(f"\nI={interval} T={transfer}: stale {len(stale)}/{len(rows)} ({100*len(stale)/len(rows):.0f}%), "
          f"other={other}, after one read-only retry {still_stale}/{len(rows)}")
    for _, _, _, _, log in stale:
        last = log[-1]
        # The stale second frame was selected without waiting, so the bound
        # (header age + full RTT) overstates true receipt age only by uplink.
        assert last["wait_ms"] == 0
        assert last["true_age_at_receipt_ms"] >= 750 - 10 - 1e-6
    if transfer <= 250:
        assert not stale


def test_wait_inflates_the_bound_by_the_firmware_wait(monkeypatch):
    # Slow cadence: the second GET arrives before the next publication, so the
    # device waits and the bound counts that wait although the frame is new.
    device = PhasedDevice(interval_ms=800, transfer_ms=420, phase_ms=0.0)
    outcome, bound, _ = observe(monkeypatch, device)
    last = device.log[-1]
    print(f"\nwait case: outcome={outcome} wait={last['wait_ms']} "
          f"true_age={last['true_age_at_receipt_ms']}")
    assert last["wait_ms"] > 0
    assert outcome == "frame_stale"
    assert last["true_age_at_receipt_ms"] < 750
