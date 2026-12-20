"""Acceptance contracts use synthetic frames and FakeDeviceV3 only; no sockets."""
import io
import json
import threading
import time
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from wireless_fake_v3 import FakeDeviceV3


class AcceptanceDevice(FakeDeviceV3):
    url = "https://synthetic-private.invalid"
    token = "synthetic-token-never-output"

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.killed = False
        self.uart_failures = 0

    def _status(self):
        return dict(super()._status(), killed=self.killed, uart_failures=self.uart_failures,
                    uart_baud=250000, net={"active": 0, "setup_ap": False, "stored": 1,
                                           "host": self.url}, token=self.token)

    def request(self, method, path, body=b""):
        if path.startswith("/frame?") and self.input_at is not None:
            barrier = int(parse_qs(urlsplit(path).query).get("min_input_age_ms", [0])[0])
            # Match firmware's bounded wait for a post-input frame. The base
            # fake deliberately returns 503 immediately and does not wait.
            for _ in range(45):
                if self._age() >= barrier:
                    break
                (self.advance or time.sleep)(.01)
        return super().request(method, path, body)


def invoke(tmp_path, device, *args, **kwargs):
    from wireless_kvm.accept import main
    output = tmp_path / "accept.jsonl"
    stdout = io.StringIO()
    code = main([*args, "--output", str(output)], device=device, stdout=stdout, **kwargs)
    records = [json.loads(line) for line in output.read_text().splitlines()] if output.exists() else []
    return code, records, stdout.getvalue()


def routes(device, method=None):
    return [path.partition("?")[0] for verb, path, _ in device.calls if method in (None, verb)]


def test_status_is_read_only_and_record_is_private(tmp_path):
    d = AcceptanceDevice()
    code, records, stdout = invoke(tmp_path, d, "status")
    assert code == 0 and routes(d) == ["/status"]
    record, = records
    assert set(record) == {"tool", "version", "stage", "started_utc", "pass", "checks",
                           "measurements", "device", "limits"}
    assert record["tool"] == "pocket-accept" and record["version"] == 2
    assert record["pass"] is True and record["stage"] == "status"
    assert record["device"]["boot"] == "bbbbbbbb"
    serialized = json.dumps(records) + stdout
    for private in (d.url, d.token, d.boot, d.session):
        assert private not in serialized
    assert "api" in stdout and "PASS" in stdout


def test_status_reports_capture_health_without_arbitrary_device_text(tmp_path):
    class Health(AcceptanceDevice):
        def _status(self):
            status = super()._status()
            status["video"].update(streaming=False, stream_open=True, state="power_cycle_required",
                                   stall_cause="no_callbacks", capture_epoch=9, frame_age_ms=30000,
                                   open_age_ms=40000, frames_received=100, frames_published=90,
                                   recoveries=0, self_recoveries=1, auto_recovery="off", token=self.token)
            return status
    code, records, stdout = invoke(tmp_path, Health(), "status")
    assert code == 0
    video = records[0]["measurements"]["status"]["video"]
    assert video["state"] == "power_cycle_required" and video["stall_cause"] == "no_callbacks"
    assert video["stream_open"] is True and video["capture_epoch"] == 9
    assert video["frame_age_ms"] == 30000 and video["frames_published"] == 90
    assert video["auto_recovery"] == "off" and video["self_recoveries"] == 1
    assert Health.token not in json.dumps(records) + stdout


@pytest.mark.parametrize("valid", [False, True])
def test_status_keeps_only_typed_hd_and_internal_heap_diagnostics(tmp_path, valid):
    class Hd(AcceptanceDevice):
        def _status(self):
            status = super()._status()
            status["video"]["hd_available"] = True if valid else self.token
            status["heap_internal_free"] = 60000 if valid else self.token
            status["heap_internal_min"] = 35000 if valid else self.token
            return status
    device = Hd()
    code, records, stdout = invoke(tmp_path, device, "status")
    assert code == 0 and routes(device) == ["/status"]
    status = records[0]["measurements"]["status"]
    assert status["video"]["hd_available"] is (True if valid else None)
    assert status["heap_internal_free"] == (60000 if valid else None)
    assert status["heap_internal_min"] == (35000 if valid else None)
    assert Hd.token not in json.dumps(records) + stdout


def test_link_connects_and_releases_once(tmp_path):
    d = AcceptanceDevice()
    code, records, _ = invoke(tmp_path, d, "link")
    assert code == 0 and records[0]["pass"] is True
    assert routes(d, "POST") == ["/connect", "/release"]
    assert routes(d)[-1] == "/status"
    assert records[0]["measurements"]["physical_release_confirmed"] is True


@pytest.mark.parametrize("stage", ["link", "neutral", "cancel", "lease", "frames", "typing", "pointer", "safe"])
@pytest.mark.parametrize("held,killed,take_over", [(True, False, False), (False, True, False), (True, True, True)])
def test_session_and_kill_gates(tmp_path, stage, held, killed, take_over):
    d = AcceptanceDevice()
    d.active, d.killed = held, killed
    args = [stage, "--actuate", "--layout", "us"] + (["--take-over"] if take_over else [])
    code, records, _ = invoke(tmp_path, d, *args)
    assert code == 2 and records[-1]["pass"] is None
    assert routes(d, "POST") == []


def test_takeover_overrides_session_only_and_status_can_inspect_kill(tmp_path):
    d = AcceptanceDevice()
    d.active = True
    assert invoke(tmp_path, d, "link", "--take-over")[0] == 0
    d.killed = True
    assert invoke(tmp_path, d, "status")[0] == 0


def test_link_failure_releases_once_and_does_not_echo_exception(tmp_path):
    class Broken(AcceptanceDevice):
        def request(self, method, path, body=b""):
            if path == "/connect":
                self.calls.append((method, path, body))
                raise ValueError(self.url + self.token)
            return super().request(method, path, body)
    d = Broken()
    code, records, stdout = invoke(tmp_path, d, "link")
    assert code == 1 and records[0]["pass"] is False
    assert routes(d, "POST") == ["/connect", "/release"]
    assert d.url not in stdout + json.dumps(records)
    assert d.token not in stdout + json.dumps(records)


def test_neutral_counts_rounds_and_report_timing(tmp_path):
    d = AcceptanceDevice()
    code, records, _ = invoke(tmp_path, d, "neutral", "--reports", "1024", "--rounds", "5")
    assert code == 0
    m = records[0]["measurements"]
    assert m["reports_sent"] == m["reports_acknowledged"] == len(d.reports) == 5125
    assert all(op == 2 and report == bytes(12) for op, report in d.reports)
    assert len(m["rounds"]) == 5 and m["uart_failure_delta"] == 0
    assert m["request_count"] == len(d.calls)
    assert m["round_trips_ms"]["count"] == len(d.calls)
    assert m["ms_per_report"] >= 0
    assert routes(d, "POST").count("/release") == 1


def test_neutral_detects_uart_failure_delta(tmp_path):
    class Noisy(AcceptanceDevice):
        def _finish(self):
            super()._finish()
            self.uart_failures += 1
    d = Noisy()
    code, records, _ = invoke(tmp_path, d, "neutral", "--reports", "4", "--rounds", "1")
    assert code == 1 and records[0]["measurements"]["uart_failure_delta"] == 1


def test_failed_neutral_stops_rounds_with_single_release(tmp_path):
    d = AcceptanceDevice(fail_at=2)
    code, records, _ = invoke(tmp_path, d, "neutral", "--reports", "8", "--rounds", "3")
    assert code == 1
    assert routes(d, "POST") == ["/connect", "/sequence", "/release"]
    m = records[0]["measurements"]
    assert m["reports_acknowledged"] == 2 and m["reports_sent"] == 9
    assert m["physical_release_confirmed"] is True and m["replay_permitted"] is False


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def simulated_bridge(monkeypatch, clock, *, waiting=None):
    from wireless_kvm import accept, bridge
    monkeypatch.setattr(bridge, "time", SimpleNamespace(monotonic=clock))

    def build(device):
        b = bridge.Bridge(device)
        original_wait = b.cancelled.wait

        def wait(seconds):
            if waiting is not None and threading.current_thread().name == "accept-neutral-cancel":
                waiting.set()
                return original_wait(2)
            clock.sleep(seconds)
            return b.cancelled.is_set()
        monkeypatch.setattr(b.cancelled, "wait", wait)
        return b
    monkeypatch.setattr(accept, "Bridge", build)


def test_cancel_interrupts_worker_and_confirms_retained_result(tmp_path, monkeypatch):
    clock, waiting = Clock(), threading.Event()
    simulated_bridge(monkeypatch, clock, waiting=waiting)
    d = AcceptanceDevice(clock=clock, report_ms=4, advance=clock.sleep)

    def interrupt_after(seconds):
        assert seconds == .5 and waiting.wait(2), "worker did not start its neutral sequence"
        clock.sleep(seconds)
    code, records, _ = invoke(tmp_path, d, "cancel", clock=clock, sleep=interrupt_after)
    assert code == 0
    m = records[0]["measurements"]
    assert m["outcome"] == "unknown" and m["physical_release_confirmed"] is True
    assert 0 < m["reports_acknowledged"] < m["reports_sent"]
    assert m["device_state"] == "cancelled" and d.retained["released"] is True
    assert routes(d, "POST") == ["/connect", "/sequence", "/release"]
    assert all(op == 2 and report == bytes(12) for op, report in d.reports)


def test_lease_is_one_post_silence_then_one_get(tmp_path):
    clock = Clock()
    d = AcceptanceDevice(clock=clock, report_ms=4, advance=clock.sleep)
    before_sleep = []

    def silence(seconds):
        assert seconds == 3.2
        before_sleep.extend(d.calls)
        clock.sleep(seconds)
    code, records, _ = invoke(tmp_path, d, "lease", clock=clock, sleep=silence)
    assert code == 0
    assert before_sleep[-1][1] == "/sequence?wait_ms=0"
    assert len([c for c in d.calls if c[0] == "GET" and c[1].startswith("/sequence")]) == 1
    assert routes(d, "POST") == ["/connect", "/sequence", "/release"]
    m = records[0]["measurements"]
    assert m["device_state"] == "cancelled" and m["reason"] == "lease"
    assert m["silence_ms"] >= 3200 and m["physical_release_confirmed"] is True
    assert d.seq == 1 and all(report == bytes(12) for _, report in d.reports)


def test_lease_that_finishes_is_failure_not_accepted(tmp_path):
    clock = Clock()
    d = AcceptanceDevice(clock=clock)  # immediate fake completion cannot prove expiry
    code, records, _ = invoke(tmp_path, d, "lease", clock=clock, sleep=clock.sleep)
    assert code == 1 and records[0]["pass"] is False
    assert routes(d, "POST").count("/release") == 1


class VideoDevice(AcceptanceDevice):
    def _metadata(self):
        meta = super()._metadata()
        meta.update(id=int(self.clock() * 30), stable=4)
        return meta


@pytest.mark.parametrize("fetch", [False, True])
def test_frames_counts_metadata_and_optional_downloads_without_retaining_images(tmp_path, fetch):
    clock = Clock()
    d = VideoDevice(clock=clock)
    code, records, stdout = invoke(tmp_path, d, "frames", "--seconds", "0.4",
                                   *(["--fetch"] if fetch else []), clock=clock, sleep=clock.sleep)
    assert code == 0
    m = records[0]["measurements"]
    assert m["distinct_frames"] >= 3 and m["frames_per_second"] > 0
    assert m["interval_ms"] == 33 and m["stable"] == 4
    assert bool(routes(d).count("/frame")) is fetch
    if fetch:
        assert 1 <= len(m["downloads"]) <= 3
        assert all(set(sample) == {"bytes", "elapsed_ms"} and sample["bytes"] == len(d.image)
                   for sample in m["downloads"])
    assert m["request_count"] == len(d.calls)
    assert not d.reports
    assert [p.name for p in tmp_path.iterdir()] == ["accept.jsonl"]
    assert "JFIF" not in json.dumps(records) + stdout


def test_frames_503_is_no_fresh_video_and_releases(tmp_path):
    class NoVideo(AcceptanceDevice):
        def request(self, method, path, body=b""):
            if path == "/frames":
                self.calls.append((method, path, body))
                raise ValueError("HTTP 503 " + self.token)
            return super().request(method, path, body)
    d, clock = NoVideo(), Clock()
    code, records, stdout = invoke(tmp_path, d, "frames", clock=clock, sleep=clock.sleep)
    assert code == 1 and "no fresh video" in stdout
    assert routes(d, "POST") == ["/connect", "/release"]
    assert d.token not in stdout + json.dumps(records)


def test_frames_unchanging_id_does_not_establish_live_video(tmp_path):
    clock = Clock()
    code, records, _ = invoke(tmp_path, AcceptanceDevice(), "frames", "--seconds", "0.2",
                              clock=clock, sleep=clock.sleep)
    assert code == 1
    assert records[0]["measurements"]["distinct_frames"] == 1


@pytest.mark.parametrize("stage", ["typing", "pointer"])
def test_actuation_requires_operator_flag_before_any_input(tmp_path, stage):
    d = AcceptanceDevice()
    code, records, stdout = invoke(tmp_path, d, stage, "--layout", "us", "--click")
    assert code == 2 and records[0]["pass"] is None and "would send" in stdout
    assert routes(d, "POST") == [] and d.reports == []


def test_typing_requires_layout_before_connect(tmp_path):
    d = AcceptanceDevice()
    assert invoke(tmp_path, d, "typing", "--actuate")[0] == 2
    assert routes(d, "POST") == []


@pytest.mark.parametrize("layout", ["us", "fr"])
def test_typing_three_profiles_fixed_lines_and_t1(tmp_path, layout, monkeypatch):
    from wireless_kvm import accept
    from wireless_kvm.timeline import Compiler
    compiled = []

    class RecordingCompiler(Compiler):
        def text(self, text):
            compiled.append((self.profile.human, text, self.report_ms))
            return super().text(text)
    monkeypatch.setattr(accept, "Compiler", RecordingCompiler, raising=False)
    clock = Clock()
    simulated_bridge(monkeypatch, clock)
    d = AcceptanceDevice(clock=clock, report_ms=4, advance=clock.sleep)
    code, records, _ = invoke(tmp_path, d, "typing", "--actuate", "--layout", layout,
                              clock=clock, sleep=clock.sleep)
    assert code == 0
    profiles = records[0]["measurements"]["profiles"]
    assert list(profiles) == ["robotic", "normal", "human"]
    for profile, (_, line, report_ms) in zip(profiles, compiled):
        assert len(line) == 100 and line.startswith(profile + " ")
        assert "\n".join(item[1] for item in compiled).count(line[75:]) == 1
        assert line.endswith(f"end {profile} 01")
        assert profiles[profile]["verified"] is None
        assert profiles[profile]["characters_per_second"] >= 0
        assert report_ms == (4 if profile == "human" else 0)
    assert profiles["robotic"]["request_count"] <= 3
    assert profiles["robotic"]["reports_sent"] <= 110
    assert all(report == bytes(12) for _, report in d.reports[-1:])
    assert routes(d, "POST").count("/release") == 1
    assert "/frame" not in routes(d)


def test_pointer_needs_absolute_readiness(tmp_path):
    d = AcceptanceDevice()
    d.absolute = False
    code, records, _ = invoke(tmp_path, d, "pointer", "--actuate")
    assert code == 2 and records[0]["pass"] is None
    assert routes(d, "POST") == ["/connect", "/release"] and not d.reports


def test_pointer_five_points_per_profile_and_one_t2_click(tmp_path):
    d = AcceptanceDevice()
    code, records, _ = invoke(tmp_path, d, "pointer", "--actuate", "--click")
    assert code == 0
    m = records[0]["measurements"]
    for profile in ("robotic", "normal", "human"):
        moves = m["profiles"][profile]["moves"]
        assert [item["point"] for item in moves] == [[.5, .5], [.2, .2], [.8, .2], [.8, .8], [.2, .8]]
        assert all(item["reports_acknowledged"] >= 1 and item["elapsed_ms"] >= 0 for item in moves)
    assert m["click"]["request_count"] == 1 and m["click"]["reports_sent"] == 4
    assert sum(op == 2 and report[8] != 0 for op, report in d.reports) == 1


@pytest.mark.parametrize("legacy", [False, True])
def test_typing_failure_releases_exactly_once_without_later_input(tmp_path, legacy, monkeypatch):
    class Failed(AcceptanceDevice):
        def request(self, method, path, body=b""):
            if legacy and path == "/command" and len(self.reports) == 4:
                self.calls.append((method, path, body))
                raise ValueError(self.url + self.token)
            return super().request(method, path, body)
    d = Failed(fail_at=None if legacy else 4)
    if legacy:
        d.features = {}
        clock = Clock()
        simulated_bridge(monkeypatch, clock)
    code, records, stdout = invoke(tmp_path, d, "typing", "--actuate", "--layout", "us")
    assert code == 1
    posts = routes(d, "POST")
    assert posts.count("/release") == 1 and posts[-1] == "/release"
    assert posts.count("/sequence") == (0 if legacy else 1)
    assert len(d.reports) == 4
    assert records[0]["measurements"]["physical_release_confirmed"] is True
    assert d.url not in stdout + json.dumps(records) and d.token not in stdout + json.dumps(records)


def test_legacy_firmware_neutral_typing_and_pointer_fallback(tmp_path, monkeypatch):
    clock = Clock()
    simulated_bridge(monkeypatch, clock)
    for stage in ("neutral", "typing", "pointer"):
        d = FakeDeviceV3(clock=clock)
        d.features = {}
        code, records, _ = invoke(tmp_path, d, stage, "--actuate", "--layout", "us",
                                  "--reports", "3", "--rounds", "1", "--click",
                                  clock=clock, sleep=clock.sleep)
        assert code == 0
        assert "/sequence" not in routes(d) and "/command" in routes(d)
        if stage == "typing":
            assert all(m["transport"] == "per_report" for m in records[-1]["measurements"]["profiles"].values())
            assert all(c["expected"] is None for c in records[-1]["checks"] if c["name"].startswith("T1"))
        if stage == "pointer":
            assert all(c["expected"] is None for c in records[-1]["checks"] if c["name"].startswith("T2"))


class Reader:
    def __init__(self, repeat=1, transform=lambda line: line):
        self.reads, self.repeat, self.transform = 0, repeat, transform

    def read(self, image, *, binding):
        from agent_kit.textreader import Detection
        assert image.size == (320, 180) and image.mode == "RGB" and binding
        profile = ("robotic", "normal", "human")[self.reads]
        self.reads += 1
        from wireless_kvm.accept import typing_line
        return tuple(Detection(self.transform(typing_line(profile, n)), (0, n * 25, 300, n * 25 + 20), .99)
                     for n in range(1, self.repeat + 1)) + (
            Detection("synthetic screen secret must stay in memory", (0, 0, 300, 20), .99),)


def test_verify_reads_one_barrier_frame_per_line_and_keeps_only_counts(tmp_path):
    d, reader = AcceptanceDevice(), Reader()
    code, records, stdout = invoke(tmp_path, d, "typing", "--actuate", "--layout", "us", "--verify", reader=reader)
    assert code == 0 and reader.reads == 3
    frame_calls = [path for method, path, _ in d.calls if path.startswith("/frame?")]
    assert len(frame_calls) == 3 and all("min_input_age_ms=100" in path for path in frame_calls)
    m = records[0]["measurements"]
    assert m["request_count"] == len(d.calls)
    for profile in m["profiles"].values():
        assert profile["verified"] is True
        assert profile["lines"][0]["verified"] is True
        assert profile["lines"][0]["characters_expected"] == 100
        assert "fragments_found" not in profile
        assert profile["lines_read"] == 2
    assert m["lines_read"] == 6
    assert "synthetic screen secret" not in stdout + json.dumps(records)
    assert [p.name for p in tmp_path.iterdir()] == ["accept.jsonl"]


@pytest.mark.parametrize("change,index,length", [
    (lambda s: s[:-3], 97, 97),
    (lambda s: s + "x", 100, 101),
    (lambda s: s[:20] + "X" + s[21:], 20, 100),
])
def test_verify_requires_exact_whole_line(tmp_path, change, index, length):
    from agent_kit.textreader import Detection
    from wireless_kvm.accept import typing_line

    class Inexact(Reader):
        def read(self, image, *, binding):
            detections = super().read(image, binding=binding)
            # The missing tail is elsewhere; it must not repair a partial line.
            return detections + (Detection(typing_line("robotic", 1)[-3:], (0, 90, 300, 110), .99),)
    d, reader = AcceptanceDevice(), Inexact(transform=change)
    code, records, stdout = invoke(tmp_path, d, "typing", "--actuate", "--layout", "us", "--verify", reader=reader)
    assert code == 1 and reader.reads == 1
    m = records[0]["measurements"]["profiles"]["robotic"]
    item = m["lines"][0]
    assert item["verified"] is False and m["verified"] is False
    assert item["characters_expected"] == 100 and item["first_difference"] == index
    assert item["characters_read"] == length
    serialized = stdout + json.dumps(records)
    assert typing_line("robotic", 1) not in serialized and "synthetic screen secret" not in serialized
    assert "fragments_found" not in serialized
    assert routes(d, "POST") == ["/connect", "/sequence", "/release"]


def test_verify_collapses_whitespace_and_reads_once_per_repeated_profile(tmp_path, monkeypatch):
    d, clock = AcceptanceDevice(), Clock()
    simulated_bridge(monkeypatch, clock)
    reader = Reader(repeat=3, transform=lambda line: "  " + line.replace(" ", "   ") + "  ")
    code, records, stdout = invoke(tmp_path, d, "typing", "--actuate", "--layout", "us", "--verify", "--repeat", "3",
                                  reader=reader, clock=clock, sleep=clock.sleep)
    assert code == 0 and reader.reads == 3
    assert len([p for _, p, _ in d.calls if p.startswith("/frame?")]) == 3
    for profile in records[0]["measurements"]["profiles"].values():
        assert profile["verified"] is True
        assert all(item["verified"] is True for item in profile["lines"])
    from wireless_kvm.accept import typing_line
    serialized = stdout + json.dumps(records)
    for profile in ("robotic", "normal", "human"):
        for n in range(1, 4):
            assert typing_line(profile, n) not in serialized


def test_typing_without_verify_does_not_import_ocr(tmp_path, monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "agent_kit.textreader", None)
    assert invoke(tmp_path, AcceptanceDevice(), "typing", "--actuate", "--layout", "us")[0] == 0


@pytest.mark.parametrize("interrupt", [False, True])
def test_typing_abort_never_retries_an_unconfirmed_release(tmp_path, interrupt):
    class BrokenRelease(AcceptanceDevice):
        def request(self, method, path, body=b""):
            if interrupt and method == "POST" and path.startswith("/sequence"):
                self.calls.append((method, path, body))
                raise KeyboardInterrupt()
            if path == "/release":
                self.calls.append((method, path, body))
                raise ValueError(self.token)
            return super().request(method, path, body)
    d = BrokenRelease(fail_at=4)
    code, records, _ = invoke(tmp_path, d, "typing", "--actuate", "--layout", "us")
    assert code == 1
    assert routes(d, "POST") == ["/connect", "/sequence", "/release"]
    m = records[0]["measurements"]
    assert m["physical_release_confirmed"] is False and m["replay_permitted"] is False


def test_verify_refuses_before_any_input_when_video_is_not_fresh(tmp_path):
    # Found live on 2026-11-13: the capture had stalled, the stage typed five
    # lines and only then failed to read them back.
    class NoVideo(AcceptanceDevice):
        def request(self, method, path, body=b""):
            if path == "/frames":
                self.calls.append((method, path, body))
                raise ValueError("HTTP 503 " + self.token)
            return super().request(method, path, body)
    d = NoVideo()
    code, records, stdout = invoke(tmp_path, d, "typing", "--actuate", "--layout", "fr", "--verify",
                                   reader=Reader())
    assert code == 2 and "no fresh video" in stdout
    assert routes(d, "POST") == [] and not d.reports
    assert d.token not in stdout + json.dumps(records)


def test_no_video_verification_failure_sends_no_later_profile(tmp_path):
    class NoFrame(AcceptanceDevice):
        def request(self, method, path, body=b""):
            if path.startswith("/frame?"):
                self.calls.append((method, path, body))
                raise ValueError("HTTP 503 " + self.token)
            return super().request(method, path, body)
    d = NoFrame()
    code, records, stdout = invoke(tmp_path, d, "typing", "--actuate", "--layout", "us", "--verify", reader=Reader())
    assert code == 1 and records[0]["pass"] is False
    assert routes(d, "POST") == ["/connect", "/sequence", "/release"]
    assert d.token not in stdout + json.dumps(records)


def test_interrupt_during_cancel_does_not_duplicate_worker_release(tmp_path, monkeypatch):
    clock, waiting = Clock(), threading.Event()
    simulated_bridge(monkeypatch, clock, waiting=waiting)
    d = AcceptanceDevice(clock=clock, report_ms=4, advance=clock.sleep)

    def interrupt(seconds):
        assert waiting.wait(2)
        raise KeyboardInterrupt()
    code, records, _ = invoke(tmp_path, d, "cancel", clock=clock, sleep=interrupt)
    assert code == 1 and records[0]["pass"] is False
    assert routes(d, "POST") == ["/connect", "/sequence", "/release"]


def test_safe_runs_six_stages_in_order_and_sends_only_neutral(tmp_path, monkeypatch):
    clock, waiting = Clock(), threading.Event()
    simulated_bridge(monkeypatch, clock, waiting=waiting)
    d = VideoDevice(clock=clock, report_ms=4, advance=clock.sleep)

    def sleep(seconds):
        if seconds == .5:
            assert waiting.wait(2)
        clock.sleep(seconds)
    code, records, _ = invoke(tmp_path, d, "safe", "--reports", "8", "--rounds", "2",
                              "--seconds", "0.2", clock=clock, sleep=sleep)
    assert code == 0
    assert [r["stage"] for r in records] == ["status", "link", "neutral", "cancel", "lease", "frames"]
    assert all(r["pass"] is True for r in records)
    assert all(op == 2 and report == bytes(12) for op, report in d.reports)
    assert routes(d, "POST").count("/release") == 5


@pytest.mark.parametrize("fail_stage", ["status", "link", "neutral"])
def test_safe_stops_at_first_failure(tmp_path, fail_stage):
    class Fail(AcceptanceDevice):
        def _status(self):
            status = super()._status()
            if fail_stage == "status":
                status["api"] = 2
            if fail_stage == "link":
                status["uart_baud"] = 38400
            return status
    d = Fail(fail_at=0 if fail_stage == "neutral" else None)
    code, records, _ = invoke(tmp_path, d, "safe", "--reports", "3", "--rounds", "1")
    assert code == 1
    assert records[-1]["stage"] == fail_stage and records[-1]["pass"] is False
    assert "/frames" not in routes(d)


def test_device_construction_configuration_fallback_and_pinning(tmp_path, monkeypatch):
    from pathlib import Path
    from wireless_kvm import accept
    captured = []

    class Device:
        def __init__(self, *args, **kwargs):
            captured.append((args, kwargs))
    monkeypatch.setattr(accept, "ROOT", tmp_path)
    monkeypatch.setattr(accept, "Device", Device)
    monkeypatch.setattr(Path, "exists", lambda _: False)
    args = SimpleNamespace(url=None, token_file=None, ca_file=None, pin_certificate=True)
    with pytest.raises(accept.Refused):
        accept._device(args)
    args.url = "https://fixture.invalid"
    accept._device(args)
    assert captured[-1] == ((args.url, tmp_path / "wireless.private/device-token",
                             tmp_path / "wireless.private/device-cert.pem"), {"pin_certificate": True})
    monkeypatch.setattr(Path, "exists", lambda _: True)
    values = {"mcpServers": {"wireless-kvm": {"args": ["--url", "https://config.invalid",
               "--token-file", "synthetic-token-path", "--ca-file", "synthetic-ca-path"]}}}
    monkeypatch.setattr(Path, "read_text", lambda *a, **kw: json.dumps(values))
    args.url = None
    accept._device(args)
    assert captured[-1] == (("https://config.invalid", "synthetic-token-path", "synthetic-ca-path"),
                            {"pin_certificate": True})


@pytest.mark.parametrize("args", [("--reports", "0"), ("--rounds", "0"), ("--seconds", "nan"), ("--seconds", "inf")])
def test_invalid_limits_refuse_without_device_requests(tmp_path, args):
    d = AcceptanceDevice()
    assert invoke(tmp_path, d, "neutral", *args)[0] == 2
    assert not d.calls


def test_failed_per_report_counts_only_attempted_reports(tmp_path, monkeypatch):
    class Failed(AcceptanceDevice):
        def request(self, method, path, body=b""):
            if path == "/command" and len(self.reports) == 4:
                self.calls.append((method, path, body))
                raise ValueError("unconfirmed fifth report")
            return super().request(method, path, body)
    d, clock = Failed(), Clock()
    d.features = {}
    simulated_bridge(monkeypatch, clock)
    code, records, _ = invoke(tmp_path, d, "typing", "--actuate", "--layout", "us", clock=clock, sleep=clock.sleep)
    assert code == 1
    m = records[0]["measurements"]
    assert m["reports_acknowledged"] == 4 and m["reports_sent"] == 5
    assert m["request_count"] == len(d.calls)


def test_failed_frame_download_still_counts_the_request(tmp_path):
    class NoFrame(AcceptanceDevice):
        def request(self, method, path, body=b""):
            if path.startswith("/frame?"):
                self.calls.append((method, path, body))
                raise ValueError("HTTP 503")
            return super().request(method, path, body)
    d = NoFrame()
    code, records, _ = invoke(tmp_path, d, "typing", "--actuate", "--layout", "us", "--verify", reader=Reader())
    assert code == 1
    assert records[0]["measurements"]["request_count"] == len(d.calls)


def test_refusal_with_failed_cleanup_is_a_failed_stage(tmp_path):
    class FailedRelease(AcceptanceDevice):
        def request(self, method, path, body=b""):
            if path == "/release":
                self.calls.append((method, path, body))
                return {"ok": False}, {}, b""
            return super().request(method, path, body)
    d = FailedRelease()
    d.absolute = False
    code, records, _ = invoke(tmp_path, d, "pointer", "--actuate")
    assert code == 1 and records[0]["pass"] is False
    assert records[0]["measurements"]["physical_release_confirmed"] is False
    assert routes(d, "POST") == ["/connect", "/release"]


def test_cancel_final_result_must_match_sequence_identity(tmp_path, monkeypatch):
    class Stale(AcceptanceDevice):
        reads = 0

        def request(self, method, path, body=b""):
            result, headers, data = super().request(method, path, body)
            if method == "GET" and path.startswith("/sequence") and result["state"] == "cancelled":
                self.reads += 1
                if self.reads >= 2:
                    result["crc"] = "00000000"
            return result, headers, data
    clock, waiting = Clock(), threading.Event()
    simulated_bridge(monkeypatch, clock, waiting=waiting)
    d = Stale(clock=clock, report_ms=4, advance=clock.sleep)

    def sleep(seconds):
        assert waiting.wait(2)
        clock.sleep(seconds)
    code, records, _ = invoke(tmp_path, d, "cancel", clock=clock, sleep=sleep)
    assert code == 1 and records[0]["pass"] is False
    assert routes(d, "POST").count("/release") == 1


def test_release_transport_type_error_still_writes_failure_record(tmp_path):
    class BrokenRelease(AcceptanceDevice):
        def request(self, method, path, body=b""):
            if path == "/release":
                self.calls.append((method, path, body))
                raise TypeError(self.token)
            return super().request(method, path, body)
    d = BrokenRelease()
    code, records, stdout = invoke(tmp_path, d, "link")
    assert code == 1 and len(records) == 1
    assert records[0]["pass"] is False
    assert records[0]["measurements"]["physical_release_confirmed"] is False
    assert records[0]["measurements"]["replay_permitted"] is False
    assert routes(d, "POST") == ["/connect", "/release"]
    assert d.token not in stdout + json.dumps(records)


@pytest.mark.parametrize("option,value", [("--reports", "private-invalid-value"),
                                          ("--layout", "private-invalid-value"),
                                          ("--rounds", "0"), ("--seconds", "nan")])
def test_argument_refusal_names_option_without_echoing_value(tmp_path, option, value):
    d = AcceptanceDevice()
    code, records, stdout = invoke(tmp_path, d, "neutral", option, value)
    assert code == 2 and not records and not d.calls
    assert option in stdout
    assert "private-invalid-value" not in stdout


@pytest.mark.parametrize("repeat", [1, 10])
def test_typing_repeat_unique_lines_and_totals(tmp_path, monkeypatch, repeat):
    from wireless_kvm import accept
    from wireless_kvm.timeline import Compiler
    lines = []

    class RecordingCompiler(Compiler):
        def text(self, text):
            lines.append(text)
            return super().text(text)
    monkeypatch.setattr(accept, "Compiler", RecordingCompiler)
    clock = Clock()
    simulated_bridge(monkeypatch, clock)
    d = AcceptanceDevice(clock=clock, report_ms=4, advance=clock.sleep)
    code, records, _ = invoke(tmp_path, d, "typing", "--actuate", "--layout", "fr", "--repeat", str(repeat),
                              clock=clock, sleep=clock.sleep)
    assert code == 0
    screen = "\n".join(lines)
    assert len(lines) == 3 * repeat and len(set(lines)) == len(lines)
    for line in lines:
        assert len(line) == 100 and all(c in "abcdefghijklmnopqrstuvwxyz0123456789 " for c in line)
        assert all(screen.count(line[i:i+25]) == 1 for i in range(76))
    for profile in records[0]["measurements"]["profiles"].values():
        assert profile["characters"] == 100 * repeat
        assert len(profile["lines"]) == repeat
        assert profile["reports_sent"] == sum(item["reports_sent"] for item in profile["lines"])
        assert all(item["characters_expected"] == 100 for item in profile["lines"])


@pytest.mark.parametrize("repeat", ["0", "11"])
def test_typing_repeat_refuses_invalid_count(tmp_path, repeat):
    d = AcceptanceDevice()
    code, _, _ = invoke(tmp_path, d, "typing", "--actuate", "--layout", "us", "--repeat", repeat)
    assert code == 2 and not d.calls


def test_verify_rejects_separate_extra_detection_on_same_screen_line(tmp_path):
    from agent_kit.textreader import Detection

    class Extra(Reader):
        def read(self, image, *, binding):
            return super().read(image, binding=binding) + (Detection("x", (301, 25, 310, 45), .99),)
    code, records, _ = invoke(tmp_path, AcceptanceDevice(), "typing", "--actuate", "--layout", "us",
                              "--verify", reader=Extra())
    assert code == 1
    item = records[0]["measurements"]["profiles"]["robotic"]["lines"][0]
    assert item["verified"] is False and item["first_difference"] == 100


def test_repeat_transport_failure_preserves_attempted_line_results(tmp_path, monkeypatch):
    class Failure(AcceptanceDevice):
        def request(self, method, path, body=b""):
            if method == "POST" and path.startswith("/sequence") and self.seq == 1:
                self.fail_at = 4
            return super().request(method, path, body)
    clock = Clock()
    simulated_bridge(monkeypatch, clock)
    d = Failure(clock=clock)
    code, records, _ = invoke(tmp_path, d, "typing", "--actuate", "--layout", "us", "--repeat", "3",
                              clock=clock, sleep=clock.sleep)
    assert code == 1
    profiles = records[0]["measurements"]["profiles"]
    assert list(profiles) == ["robotic"]
    m = profiles["robotic"]
    assert len(m["lines"]) == 2
    assert m["lines"][1]["reports_acknowledged"] == 4
    assert m["lines"][1]["characters_expected"] == 100
    assert m["reports_acknowledged"] == sum(item["reports_acknowledged"] for item in m["lines"])
    assert routes(d, "POST").count("/release") == 1


def test_exact_screen_line_wins_over_partial_prefix_diagnostic(tmp_path):
    from agent_kit.textreader import Detection
    from wireless_kvm.accept import typing_line

    class Distractor(Reader):
        def read(self, image, *, binding):
            detections = super().read(image, binding=binding)
            profile = ("robotic", "normal", "human")[self.reads - 1]
            return (Detection(typing_line(profile, 1) + "x", (0, 2, 300, 22), .99),) + tuple(
                d for d in detections if d.text != "synthetic screen secret must stay in memory")
    code, records, _ = invoke(tmp_path, AcceptanceDevice(), "typing", "--actuate", "--layout", "us",
                              "--verify", reader=Distractor())
    assert code == 0
    assert all(p["verified"] for p in records[0]["measurements"]["profiles"].values())
