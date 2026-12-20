"""Idle monitoring uses synthetic devices, never real screen or input."""

import threading

import pytest

from test_wireless_agent import client


def test_idle_outage_latches_pause_and_invalidates_observation_without_reconnect():
    c, d = client()
    c.resume()
    before = c.local_state()["agent"]["control_epoch"]
    d.calls.clear()
    d.fail = True
    c._check_idle()
    assert c.local_state()["agent"]["paused"]
    assert c.local_state()["agent"]["control_epoch"] != before
    assert c.bridge.session is None
    assert [(verb, path) for verb, path, _ in d.calls] == [("GET", "/status")]
    d.fail = False
    d.calls.clear()
    c._check_idle()
    assert not d.calls and c.local_state()["agent"]["paused"]


def test_unexpected_monitor_exception_fails_closed():
    c, d = client()
    c.resume()
    before = c.local_state()["agent"]["control_epoch"]
    d.calls.clear()

    def unexpected(**kwargs):
        raise RuntimeError("synthetic unexpected status failure")

    c.status = unexpected
    c._check_idle()
    assert c.local_state()["agent"]["paused"]
    assert c.local_state()["agent"]["control_epoch"] != before
    assert not d.calls


@pytest.mark.parametrize("change", ["boot", "capture", "inactive"])
def test_idle_health_change_uses_existing_stop_semantics(change):
    c, d = client()
    d.status_response["video"]["capture_epoch"] = 1
    c.resume()
    if change == "boot":
        d.status_response["boot_id"] = "c" * 32
    elif change == "capture":
        d.status_response["video"]["capture_epoch"] = 2
    else:
        d.status_response["control_connected"] = False
    c._check_idle()
    assert c.local_state()["agent"]["paused"]


def test_monitor_skips_active_operations_and_requests_only_status():
    c, d = client()
    c.resume()
    d.calls.clear()
    with c._operation:
        worker = threading.Thread(target=c._check_idle)
        worker.start()
        worker.join(timeout=1)
        assert not worker.is_alive()
        assert not d.calls
    c._check_idle()
    assert [(v, p) for v, p, _ in d.calls] == [("GET", "/status")]
    assert not c.local_state()["agent"]["paused"]


def test_idle_worker_starts_once_and_stops_on_close(monkeypatch):
    import agent_kit.wireless_client as module

    c, d = client()
    monkeypatch.setattr(module, "IDLE_CHECK_SECONDS", 0.01, raising=False)
    c._idle_monitor_enabled = True
    c.resume()
    thread = c._idle_thread
    c.resume()
    assert c._idle_thread is thread
    failed = threading.Event()
    request = d.request

    def offline(verb, path, body=b""):
        if path == "/status":
            failed.set()
            raise OSError("synthetic outage")
        return request(verb, path, body)

    d.request = offline
    assert failed.wait(1)
    # Taking the operation lock waits for status handling to finish.
    with c._operation:
        assert c.local_state()["agent"]["paused"]
    c.close()
    assert not thread.is_alive()


def test_pause_stops_idle_network_work():
    c, d = client()
    c.resume()
    c.pause()
    d.calls.clear()
    c._check_idle()
    assert not d.calls


def test_idle_poll_tolerates_late_frame_but_stops_on_confirmed_stall():
    c, d = client()
    c.resume()
    c.screenshot(format="png")
    d.status_response["video"].update(streaming=False, state="late")
    c._check_idle()
    assert not c.local_state()["agent"]["paused"]
    # Ordinary observations retain their existing strict capture checks.
    c.status()
    assert c.local_state()["agent"]["paused"]
    d.status_response["video"].update(streaming=True, state="fresh")
    c.resume()
    c.screenshot(format="png")
    d.status_response["video"].update(streaming=False, state="stalled")
    c._check_idle()
    assert c.local_state()["agent"]["paused"]


def test_device_factory_enables_monitor_only_after_resume(monkeypatch):
    import agent_kit.wireless_client as module
    from test_wireless_agent import ScreenDevice

    class Device(ScreenDevice):
        def __init__(self, *args, **kwargs):
            super().__init__()

        def close_video(self):
            pass

        def close_control(self):
            pass

    monkeypatch.setattr(module, "Device", Device)
    c = module.WirelessAgentClient.from_device(
        "synthetic", "unused", "unused", layout="fr"
    )
    assert c._idle_monitor_enabled and c._idle_thread is None
    c.resume()
    assert c._idle_thread.is_alive()
    c.close()
    assert not c._idle_thread.is_alive()


def test_pause_latches_during_pending_monitor_status():
    c, d = client()
    c.resume()
    entered, finish = threading.Event(), threading.Event()
    request = d.request

    def pending(verb, path, body=b""):
        if path == "/status":
            entered.set()
            assert finish.wait(2)
        return request(verb, path, body)

    d.request = pending
    monitor = threading.Thread(target=c._check_idle)
    monitor.start()
    assert entered.wait(1)
    stopped = threading.Event()
    stop_local = c._stop_local

    def latch(**kwargs):
        result = stop_local(**kwargs)
        stopped.set()
        return result

    c._stop_local = latch
    stopper = threading.Thread(target=c.pause)
    stopper.start()
    try:
        # A synchronous stop must latch before waiting for transport ownership.
        assert stopped.wait(1)
        assert c.local_state()["agent"]["paused"]
    finally:
        finish.set()
        monitor.join(2)
        stopper.join(2)
    assert not monitor.is_alive() and not stopper.is_alive()
    assert c.local_state()["agent"]["paused"]
