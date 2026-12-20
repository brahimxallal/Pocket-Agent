"""Hold timing and interruption contracts, with a simulated Windows timer and fake HID."""

import math
from types import SimpleNamespace

import pytest

import kvm.drivers.pockethid as pockethid
import kvm.link as link_module
from kvm.link import Item
from test_link_reliability import drain, enqueue, make_link


@pytest.fixture
def paced_link(monkeypatch):
    link, device = make_link()
    clock = SimpleNamespace(now=1000.0, waits=[], after_wait=None, before_wait=None,
                            timers=[], native_failure=None, condition_waits=[])

    def advance(seconds):
        clock.waits.append(seconds)
        clock.now += seconds
        device.tick()
        callback, clock.after_wait = clock.after_wait, None
        if callback is not None:
            callback()

    # Reproduce coarse Windows synchronization waits without relying on CI scheduling.
    def coarse_wait(timeout=None):
        clock.condition_waits.append(timeout)
        advance(math.ceil(timeout / .015625) * .015625)

    class Timer:
        def __init__(self):
            self.usable, self.notified, self.closed = True, False, False
            self.seconds = 0
            self.notifications = 0
            clock.timers.append(self)

        def prepare(self, seconds):
            assert link._cv._is_owned()
            assert link._hold_timer is self
            self.seconds, self.notified = seconds, False
            self.usable = clock.native_failure != "prepare"
            return self.usable

        def wait(self):
            assert not link._cv._is_owned()
            callback, clock.before_wait = clock.before_wait, None
            if callback is not None:
                callback()
            if clock.native_failure == "wait":
                self.usable = False
                return False
            if not self.notified:
                advance(self.seconds)
            return self.usable

        def notify(self):
            assert link._cv._is_owned()
            assert not self.closed
            self.notifications += 1
            self.notified = True
            if clock.native_failure == "notify":
                self.usable = False

        def close(self):
            assert link._cv._is_owned()
            assert link._hold_timer is None
            self.closed = True

    timing = SimpleNamespace(monotonic=lambda: clock.now, sleep=advance)
    monkeypatch.setattr(link_module, "time", timing)
    monkeypatch.setattr(pockethid, "time", timing)
    monkeypatch.setattr(link._cv, "wait", coarse_wait)
    monkeypatch.setattr(link_module, "create_hold_timer", Timer, raising=False)
    device.clock = timing.monotonic
    device.watchdog_enabled = True
    return link, device, clock


@pytest.mark.parametrize("milliseconds", [4, 6, 10, 14])
def test_short_holds_do_not_inherit_coarse_condition_timer(paced_link, milliseconds):
    link, _, clock = paced_link
    link._hold(Item("noop", hold_ms=milliseconds))
    assert clock.now - 1000 == pytest.approx(milliseconds / 1000)
    assert max(clock.waits) <= .05


@pytest.mark.parametrize("interrupt", ["pause", "release", "resume", "stop", "shutdown", "cancel", "expired", "reconfigure"])
@pytest.mark.parametrize("when", ["before", "during"])
def test_hold_stops_before_refresh_after_interruption(paced_link, monkeypatch, interrupt, when):
    link, _, clock = paced_link
    item = Item("noop", source="steps" if interrupt == "cancel" else "agent",
                control_epoch=link.control_epoch, hold_ms=1000)

    def change_control():
        if interrupt == "pause":
            link.pause_agent()
        elif interrupt == "release":
            link.release_agent()
        elif interrupt == "resume":
            link.resume_agent()
        elif interrupt == "stop":
            link._stop_pending = True
        elif interrupt == "shutdown":
            link._halt = True
        elif interrupt == "cancel":
            link._cancel = True
        elif interrupt == "reconfigure":
            link.reconfigure()
        else:
            item.observation_deadline = clock.now

    def forbidden_refresh(_item):
        pytest.fail("interrupted hold must not refresh a held input")

    monkeypatch.setattr(link, "_refresh_held", forbidden_refresh)
    if when == "before":
        change_control()
    else:
        clock.after_wait = change_control
    link._hold(item)
    assert clock.now - 1000 <= .05 + 1e-9
    assert len(clock.waits) == (when == "during")


def test_long_hold_refreshes_watchdog_then_releases_without_replay(paced_link):
    link, device, _ = paced_link
    ticket = enqueue(link, Item("key_report", {"mods": 0, "keys": [4]}, hold_ms=1200),
                     Item("key_report", {"mods": 0, "keys": []}))
    drain(link)
    assert ticket.state == "done"
    assert device.watchdog_trips == 0
    assert device.key_events == [("press", 4), ("release", 4)]
    assert len(device.commands("key_press")) > 1  # watchdog feeds are state-idempotent
    assert not device.keys


@pytest.mark.parametrize("transition", ["pause_agent", "release_agent", "resume_agent"])
@pytest.mark.parametrize("native_failure", [None, "prepare", "wait"])
def test_cancelled_hold_releases_and_does_not_type_successor(paced_link, transition, native_failure):
    link, device, clock = paced_link
    clock.native_failure = native_failure
    ticket = enqueue(link, Item("key_report", {"mods": 0, "keys": [4]}, hold_ms=1200),
                     Item("key_report", {"mods": 0, "keys": [5]}))
    clock.after_wait = getattr(link, transition)
    drain(link)
    assert ticket.state == "cancelled"
    assert clock.now - 1000 <= .063  # fallback Condition can round a 50 ms slice up
    assert device.key_events == [("press", 4), ("release", 4)]
    assert not device.keys


def test_native_timer_is_owned_for_only_the_active_hold(paced_link):
    link, _, clock = paced_link
    link._hold(Item("noop", hold_ms=4))
    assert len(clock.timers) == 1
    assert clock.timers[0].closed
    assert link._hold_timer is None
    assert not clock.condition_waits


@pytest.mark.parametrize("transition", ["pause", "release", "resume", "stop", "shutdown", "cancel", "reconfigure"])
def test_notification_between_prepare_and_wait_is_not_lost(paced_link, monkeypatch, transition):
    link, _, clock = paced_link
    monkeypatch.setattr(link._thread, "join", lambda timeout: None)
    item = Item("noop", source="steps" if transition == "cancel" else "agent",
                control_epoch=link.control_epoch, hold_ms=1000)
    callbacks = {"pause": link.pause_agent, "release": link.release_agent,
                 "resume": link.resume_agent, "stop": lambda: link.submit({"op": "stop"}),
                 "shutdown": link.shutdown, "cancel": lambda: link.submit({"op": "cancel"}),
                 "reconfigure": link.reconfigure}
    clock.before_wait = callbacks[transition]
    link._hold(item)
    assert clock.now == 1000
    assert clock.timers[0].notifications == 1
    assert clock.timers[0].closed
    assert link._hold_timer is None


@pytest.mark.parametrize("failure", ["creation", "prepare", "wait", "notify"])
def test_native_failure_keeps_hold_and_uses_interruptible_condition(paced_link, monkeypatch, failure):
    link, _, clock = paced_link
    if failure == "creation":
        monkeypatch.setattr(link_module, "create_hold_timer", lambda: None)
    else:
        clock.native_failure = failure
    if failure == "notify":
        clock.before_wait = lambda: link.submit({"op": "ping"})
    link._hold(Item("noop", hold_ms=100))
    assert clock.now - 1000 >= .100
    assert clock.condition_waits
    assert max(clock.condition_waits) <= .05
    assert all(timer.closed for timer in clock.timers)
    assert link._hold_timer is None


def test_expiring_observation_caps_timer_before_any_refresh(paced_link, monkeypatch):
    link, _, clock = paced_link
    monkeypatch.setattr(link, "_refresh_held", lambda item: pytest.fail("expired observation refreshed input"))
    link._hold(Item("noop", source="agent", control_epoch=link.control_epoch,
                    observation_deadline=1000.004, hold_ms=1000))
    assert clock.now == pytest.approx(1000.004, abs=1e-9, rel=0)
    assert len(clock.timers) == 1
    assert clock.timers[0].closed


def test_exception_during_refresh_removes_and_closes_timer(paced_link, monkeypatch):
    link, _, clock = paced_link

    def broken_refresh(item):
        raise RuntimeError("synthetic refresh failure")

    monkeypatch.setattr(link, "_refresh_held", broken_refresh)
    with pytest.raises(RuntimeError, match="synthetic refresh"):
        link._hold(Item("noop", hold_ms=100))
    assert len(clock.timers) == 1
    assert clock.timers[0].closed
    assert link._hold_timer is None


def test_unrelated_notification_does_not_shorten_hold(paced_link):
    link, _, clock = paced_link
    clock.before_wait = lambda: link.submit({"op": "ping"})
    link._hold(Item("noop", hold_ms=14))
    assert clock.now == pytest.approx(1000.014, abs=1e-9, rel=0)
    assert clock.timers[0].notifications == 1


def test_cancel_during_timer_creation_is_checked_before_wait(paced_link, monkeypatch):
    link, _, clock = paced_link
    factory = link_module.create_hold_timer
    item = Item("noop", source="agent", control_epoch=link.control_epoch, hold_ms=1000)

    def interrupted_creation():
        link.pause_agent()
        return factory()

    monkeypatch.setattr(link_module, "create_hold_timer", interrupted_creation)
    link._hold(item)
    assert not clock.waits
    assert clock.timers[0].closed
    assert link._hold_timer is None


def test_timer_is_detached_before_close_can_trigger_notification(paced_link, monkeypatch):
    link, _, clock = paced_link
    factory = link_module.create_hold_timer

    def checking_creation():
        timer = factory()
        original_close = timer.close

        def close():
            original_close()
            link.pause_agent()

        timer.close = close
        return timer

    monkeypatch.setattr(link_module, "create_hold_timer", checking_creation)
    link._hold(Item("noop", hold_ms=4))
    assert clock.timers[0].closed
    assert clock.timers[0].notifications == 0
