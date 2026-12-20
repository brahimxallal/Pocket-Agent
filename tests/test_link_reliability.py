"""Deterministic link checks: in-memory fake firmware, no sockets or runtime files."""

import collections
import copy
from pathlib import Path
import random
import sys
import threading
from types import SimpleNamespace

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

from fake_esp32 import FakeEsp32, names_from_map  # noqa: E402
import kvm.link as link_module  # noqa: E402
from kvm.agent import AgentError, AgentService, Frame  # noqa: E402
from kvm.config import DEFAULTS  # noqa: E402
from kvm.drivers import PocketHidDriver, load_map  # noqa: E402
from kvm.link import AgentRefused, Item, Link, MAX_QUEUE, Ticket  # noqa: E402


MAP = load_map(HERE / "test_map.json")
NAMES = names_from_map(HERE / "test_map.json")


class MemoryConfig:
    path = HERE / "unused-memory-config.json"

    def __init__(self, supervised=False):
        self.supervised = supervised

    def timing(self):
        return dict(DEFAULTS["timing"], max_retries=0, ack_timeout_ms=2000)

    def agent(self):
        return dict(DEFAULTS["agent"], supervised_mode=self.supervised)


class MemoryTransport:
    def __init__(self, device):
        self.device = device
        self.replies = collections.deque()

    def open(self):
        pass

    def send(self, data):
        self.replies.extend(self.device.handle(data))

    def recv(self, timeout):
        return self.replies.popleft() if self.replies else None


def make_link(supervised=False):
    link = Link(MemoryConfig(supervised), lambda message: None)
    device = FakeEsp32(NAMES)
    link.driver = PocketHidDriver(copy.deepcopy(MAP), {}, 1)
    link.transport = MemoryTransport(device)
    link.agent_enabled = True
    return link, device


def enqueue(link, *items, epoch=None):
    ticket = Ticket([item.op for item in items])
    for index, item in enumerate(items):
        item.index = index
        ticket.expect(index)
    if epoch is None:
        link.submit_agent(list(items), ticket)
    else:
        link.submit_agent(list(items), ticket, control_epoch=epoch)
    ticket.seal()
    return ticket


def drain(link):
    while link._queue:
        link._process(link._take())


def make_service(monkeypatch):
    link, device = make_link()
    monkeypatch.setattr("kvm.agent.load_or_create_token", lambda path: "synthetic-test-token")
    agent = AgentService(link.config, link, lambda event: None)
    agent.resume()
    drain(link)
    return agent, link, device


def test_retired_supervised_setting_does_not_pause_startup():
    link, _ = make_link(supervised=True)
    assert not link.agent_paused
    assert "supervised_mode" not in link.agent_state()


def test_more_than_fifty_actions_do_not_pause(monkeypatch):
    agent, link, _ = make_service(monkeypatch)
    for _ in range(60):
        agent.run([{"type": "wait", "ms": 0}], timeout_ms=0, control_epoch=link.control_epoch)
        drain(link)
        assert not link.agent_paused


def test_elapsed_time_does_not_pause_actions(monkeypatch):
    agent, link, _ = make_service(monkeypatch)
    future = link_module.time.monotonic() + 601
    monkeypatch.setattr("kvm.agent.time", SimpleNamespace(monotonic=lambda: future))
    result = agent.run([{"type": "wait", "ms": 0}], timeout_ms=0,
                       control_epoch=link.control_epoch)[1]
    drain(link)
    assert agent._tickets[result["ticket"]].state == "done"
    assert not link.agent_paused


def test_idle_reconnect_discards_completed_modifier_hold(monkeypatch):
    agent, link, device = make_service(monkeypatch)
    agent.run([{"type": "key_down", "key": "ctrl"}], timeout_ms=0,
              control_epoch=link.control_epoch)
    drain(link)
    assert device.keys == {0xE0}
    old_epoch, transport = link.control_epoch, link.transport
    link._transport_failed("synthetic idle receive failure")
    link._pending_transport = transport
    link.next_open_at = 0
    link._try_open()
    drain(link)
    assert not device.keys
    with pytest.raises(AgentError) as refusal:
        agent.run([{"type": "key", "keys": "a"}], timeout_ms=0, control_epoch=old_epoch)
    assert refusal.value.code == "stale_control"
    start = len(device.key_events)
    agent.run([{"type": "key", "keys": "a"}], timeout_ms=0,
              control_epoch=link.control_epoch)
    drain(link)
    assert ("press", 4) in device.key_events[start:]
    assert ("press", 0xE0) not in device.key_events[start:]
    assert not device.keys


def test_reconfiguration_invalidates_dequeued_and_queued_agent_work():
    link, device = make_link()
    old = enqueue(link, Item("key_report", {"mods": 1, "keys": [4]}))
    dequeued = link._take()
    queued = enqueue(link, Item("key_report", {"mods": 1, "keys": [5]}))
    old_epoch = link.control_epoch
    link.reconfigure()
    link._process(dequeued)
    drain(link)
    assert link.control_epoch != old_epoch
    assert old.state == queued.state == "cancelled"
    assert not device.key_events


def test_old_cancellation_after_admission_preserves_fresh_hold(monkeypatch):
    agent, link, device = make_service(monkeypatch)
    agent.run([{"type": "key_down", "key": "ctrl"}], timeout_ms=0,
              control_epoch=link.control_epoch)
    old_item = link._take()
    agent.pause()
    agent.resume()
    original = link.submit_agent

    def finish_old_after_admission(*args):
        original(*args)
        link._process(old_item)

    monkeypatch.setattr(link, "submit_agent", finish_old_after_admission)
    agent.run([{"type": "key_down", "key": "b"}], timeout_ms=0,
              control_epoch=link.control_epoch)
    monkeypatch.setattr(link, "submit_agent", original)
    drain(link)
    assert device.keys == {5}
    agent.run([{"type": "key", "keys": "a"}], timeout_ms=0,
              control_epoch=link.control_epoch)
    drain(link)
    assert device.keys == {5}
    assert ("press", 0xE0) not in device.key_events


def observe_source(agent, link):
    source = agent.frames.register(SimpleNamespace(send_text=lambda message: None))
    agent.frames.hello(source, "viewer", ["frames"])
    agent.frames.video(source, {"ok": True, "w": 1920, "h": 1080, "source_track_id": "synthetic-a"})
    drain(link)
    frame = Frame(b"synthetic", "image/jpeg", 640, 360, 1920, 1080)
    observation = agent.observations.add(frame, agent.frames.generation(), link.control_epoch)
    return source, observation


def test_capture_change_during_compile_refuses_observed_coordinates(monkeypatch):
    agent, link, device = make_service(monkeypatch)
    source, observation = observe_source(agent, link)
    original = agent._compile

    def change_source(*args):
        agent.frames.video(source, {"ok": True, "w": 3840, "h": 2160, "source_track_id": "synthetic-b"})
        return original(*args)

    monkeypatch.setattr(agent, "_compile", change_source)
    with pytest.raises(AgentError) as refusal:
        agent.run([{"type": "move", "x": 100, "y": 100}], space="screenshot", timeout_ms=0,
                  control_epoch=observation.epoch, observation_id=observation.id)
    assert refusal.value.code in ("stale_observation", "stale_control")
    drain(link)
    assert not device.moves


@pytest.mark.parametrize("dequeued", [False, True])
def test_capture_change_cancels_pending_observed_coordinates(monkeypatch, dequeued):
    agent, link, device = make_service(monkeypatch)
    source, observation = observe_source(agent, link)
    result = agent.run([{"type": "move", "x": 100, "y": 100}], space="screenshot", timeout_ms=0,
                       control_epoch=observation.epoch, observation_id=observation.id)[1]
    item = link._take() if dequeued else None
    agent.frames.video(source, {"ok": False})
    if item is not None:
        link._process(item)
    drain(link)
    assert agent.ticket(result["ticket"])[1]["status"] == "cancelled"
    assert not device.moves


@pytest.mark.parametrize("boundary", ["queued", "dequeued", "exchange"])
def test_observation_expiry_prevents_coordinate_dispatch(monkeypatch, boundary):
    agent, link, device = make_service(monkeypatch)
    _, observation = observe_source(agent, link)
    result = agent.run([{"type": "move", "x": 100, "y": 100}], space="screenshot", timeout_ms=0,
                       control_epoch=observation.epoch, observation_id=observation.id)[1]
    expired_clock = SimpleNamespace(monotonic=lambda: observation.at + 31)
    if boundary == "exchange":
        original = link._exchange

        def expire_before_send(frame, item):
            monkeypatch.setattr(link_module, "time", expired_clock)
            return original(frame, item)

        monkeypatch.setattr(link, "_exchange", expire_before_send)
    else:
        item = link._take() if boundary == "dequeued" else None
        monkeypatch.setattr(link_module, "time", expired_clock)
        if item is not None:
            link._process(item)
    drain(link)
    assert agent.ticket(result["ticket"])[1]["status"] == "cancelled"
    assert not device.moves


def test_resume_cancels_already_admitted_work(monkeypatch):
    agent, link, _ = make_service(monkeypatch)
    original = link.submit_agent

    def resume_after_admission(*args):
        original(*args)
        agent.resume()

    monkeypatch.setattr(link, "submit_agent", resume_after_admission)
    result = agent.run([{"type": "wait", "ms": 0}], timeout_ms=0,
                       control_epoch=link.control_epoch)[1]
    assert result["status"] == "cancelled"
    assert not link.agent_paused


def test_expired_observation_cannot_send_a_hold_refresh(monkeypatch):
    agent, link, device = make_service(monkeypatch)
    _, observation = observe_source(agent, link)
    agent.run([{"type": "key_down", "key": "ctrl"}], timeout_ms=0,
              control_epoch=observation.epoch, observation_id=observation.id)
    drain(link)
    agent.run([{"type": "wait", "ms": 1000}], timeout_ms=0,
              control_epoch=observation.epoch, observation_id=observation.id)
    item = link._take()
    before = len(device.key_events)
    link.driver.last_feed = 0
    monkeypatch.setattr(link_module, "time", SimpleNamespace(monotonic=lambda: observation.at + 31))
    link._refresh_held(item)
    assert len(device.key_events) == before
    link._process(item)
    drain(link)
    assert not device.keys


@pytest.mark.parametrize("outcome", ["timeout", "rejected", "abort", "failed"])
def test_failed_predecessor_cancels_successor_with_stale_ctrl(outcome):
    link, device = make_link()
    predecessor = enqueue(link, Item("key_report", {"mods": 1, "keys": []}), Item("noop"))
    successor = enqueue(link, Item("key_report", {"mods": 1, "keys": [4]}))
    link._process(link._take())
    assert device.keys == {0xE0}
    link._finish_item(link._take(), outcome, "injected failure")
    drain(link)
    assert predecessor.finished and predecessor.state != "done"
    assert successor.state == "cancelled"
    assert ("press", 4) not in device.key_events
    assert not device.keys


def test_oversized_agent_batch_is_rejected_without_mutation():
    link, _ = make_link()
    items = [Item("noop") for _ in range(MAX_QUEUE + 1)]
    with pytest.raises(AgentRefused) as refusal:
        enqueue(link, *items)
    assert refusal.value.code == "busy"
    assert not link._queue
    assert all(item.source == "user" and item.ticket is None for item in items)
    assert link.last_agent_at == 0.0


def test_admission_is_atomic_at_capacity():
    link, _ = make_link()
    first = enqueue(link, *[Item("noop") for _ in range(MAX_QUEUE - 1)])
    with pytest.raises(AgentRefused) as refusal:
        enqueue(link, Item("noop"), Item("noop"))
    assert refusal.value.code == "busy"
    assert len(link._queue) == MAX_QUEUE - 1
    assert not first.finished
    enqueue(link, Item("noop"))
    assert len(link._queue) == MAX_QUEUE


def test_concurrent_admission_never_exceeds_capacity():
    link, _ = make_link()
    enqueue(link, *[Item("noop") for _ in range(MAX_QUEUE - 1)])
    ready = threading.Barrier(3)
    results = []

    def submit():
        ready.wait()
        try:
            enqueue(link, Item("noop"))
            results.append("accepted")
        except AgentRefused as exc:
            results.append(exc.code)

    workers = [threading.Thread(target=submit) for _ in range(2)]
    for worker in workers:
        worker.start()
    ready.wait()
    for worker in workers:
        worker.join(2)
        assert not worker.is_alive()
    assert sorted(results) == ["accepted", "busy"]
    assert len(link._queue) == MAX_QUEUE


@pytest.mark.parametrize("transition", ["pause_agent", "release_agent"])
def test_takeover_releases_a_completed_hold(transition):
    link, device = make_link()
    ticket = enqueue(link, Item("key_report", {"mods": 1, "keys": []}))
    drain(link)
    assert ticket.state == "done" and device.keys == {0xE0}
    getattr(link, transition)()
    drain(link)
    assert not device.keys


def test_repeated_takeover_does_not_accumulate_cleanup():
    link, _ = make_link()
    for _ in range(MAX_QUEUE + 1):
        link.pause_agent()
        link.release_agent()
    assert len(link._queue) == 1
    assert link._queue[0].op == "release_all"


def test_priority_cleanup_survives_a_full_critical_ui_queue():
    link, device = make_link()
    enqueue(link, Item("key_report", {"mods": 1, "keys": []}))
    drain(link)
    link._queue.extend(Item("key_report", {"mods": 0, "keys": [5]}, critical=True)
                       for _ in range(MAX_QUEUE))
    link.pause_agent()
    assert len(link._queue) <= MAX_QUEUE
    assert link._queue[0].op == "release_all"
    link._process(link._take())
    assert not device.keys


def test_duplicate_retry_cannot_overflow_queue_refilled_during_ack_wait():
    link, device = make_link()
    device.prime_dedup([2])
    current = enqueue(link, Item("key_report", {"mods": 1, "keys": [4]}))
    original = link.transport.send
    successor = []

    def refill(data):
        original(data)
        if not successor:
            successor.append(enqueue(link, *[Item("noop") for _ in range(MAX_QUEUE)]))

    link.transport.send = refill
    link._process(link._take())
    assert len(link._queue) <= MAX_QUEUE
    drain(link)
    assert current.finished
    assert successor[0].finished
    assert not device.keys


def test_ui_critical_overflow_fails_safe_instead_of_exceeding_capacity():
    link, device = make_link()
    pending = enqueue(link, *[Item("noop") for _ in range(MAX_QUEUE)])
    link.submit({"op": "kb", "mods": 1, "keys": [4]})
    assert len(link._queue) <= MAX_QUEUE
    assert pending.state == "cancelled"
    assert link._queue[0].op == "release_all"
    drain(link)
    assert not device.keys


def test_critical_overflow_interrupts_current_work_and_invalidates_compilation():
    link, _ = make_link()
    current = enqueue(link, Item("noop"))
    link._current = link._take()
    epoch = link.control_epoch
    enqueue(link, *[Item("noop") for _ in range(MAX_QUEUE)])
    link.submit({"op": "kb", "mods": 1, "keys": [4]})
    assert current.state == "cancelled"
    assert link.control_epoch != epoch


def test_idle_keepalive_and_batch_admission_share_queue_capacity():
    link, _ = make_link()
    link.held_mouse["buttons"] = 1
    inspect_started, submitted = threading.Event(), threading.Event()
    original = link.driver.hid_enabled
    result = []

    def inspect():
        inspect_started.set()
        submitted.wait(0.1)
        return original()

    def refill():
        assert inspect_started.wait(2)
        try:
            enqueue(link, *[Item("noop") for _ in range(MAX_QUEUE)])
            result.append("accepted")
        except AgentRefused as exc:
            result.append(exc.code)
        finally:
            submitted.set()

    link.driver.hid_enabled = inspect
    worker = threading.Thread(target=refill)
    worker.start()
    link._take()
    worker.join(2)
    assert not worker.is_alive()
    assert result in (["accepted"], ["busy"])
    assert len(link._queue) <= MAX_QUEUE


def test_reconnect_release_survives_a_full_queue():
    link, _ = make_link()
    link._pending_transport = link.transport
    link.transport = None
    link._queue.extend(Item("release_all", critical=True) for _ in range(MAX_QUEUE))
    link._try_open()
    assert len(link._queue) <= MAX_QUEUE
    assert link._queue[0].op == "release_all"


def test_failure_invalidates_a_compile_snapshot_even_in_legacy_mode():
    link, _ = make_link()
    epoch = getattr(link, "control_epoch", "missing")
    enqueue(link, Item("noop"))
    link._finish_item(link._take(), "timeout", "")
    assert getattr(link, "control_epoch", "missing") != epoch
    with pytest.raises(AgentRefused) as refusal:
        enqueue(link, Item("key_report", {"mods": 1, "keys": [4]}), epoch=epoch)
    assert refusal.value.code == "stale_control"


def test_old_dequeued_ticket_cannot_cancel_fresh_work_after_takeover():
    link, device = make_link()
    old = enqueue(link, Item("key_report", {"mods": 1, "keys": [4]}))
    dequeued = link._take()
    link.pause_agent()
    link.resume_agent()
    fresh = enqueue(link, Item("key_report", {"mods": 0, "keys": [5]}), Item("release_all"))
    link._process(dequeued)
    drain(link)
    assert old.state == "cancelled"
    assert fresh.state == "done"
    assert ("press", 4) not in device.key_events
    assert ("press", 5) in device.key_events
    assert not device.keys


@pytest.mark.parametrize("seed", range(1000))
def test_deterministic_takeover_interleavings(seed, monkeypatch):
    """Exercise real driver/firmware states with takeover at three dispatch boundaries."""
    # No real I/O or waits occur here. Keep host scheduling out of the ACK deadline.
    monkeypatch.setattr(link_module, "time", SimpleNamespace(monotonic=lambda: 1.0))
    rng = random.Random(seed)
    link, device = make_link()
    assert not link.agent_paused
    link.resume_agent()  # explicit operator action inside the test
    drain(link)
    epoch = link.control_epoch
    modifiers = rng.choice([1, 2, 4, 8])
    old_key = rng.randrange(4, 20)
    next_key = rng.randrange(20, 30)
    boundary = rng.choice(["dequeued", "_exchange", "_wait_reply"])
    transition = rng.choice(["pause_resume", "release", "resume"])
    enqueue(link, Item("key_report", {"mods": modifiers, "keys": []}), epoch=epoch)
    drain(link)
    old = enqueue(link, Item("key_report", {"mods": modifiers, "keys": [old_key]}),
                  Item("key_report", {"mods": modifiers, "keys": []}), epoch=epoch)
    dequeued = link._take()
    result = {}

    def takeover():
        if transition == "pause_resume":
            link.pause_agent("test operator")
            link.resume_agent()
        elif transition == "release":
            link.release_agent()
        else:
            link.resume_agent()
        result["old_presses"] = device.key_events.count(("press", old_key))
        result["fresh"] = enqueue(link,
            Item("key_report", {"mods": 0, "keys": [next_key]}),
            Item("release_all"), epoch=link.control_epoch)

    if boundary == "dequeued":
        takeover()
    else:
        original = getattr(link, boundary)

        def intercepted(frame, item, *args):
            if item.source == "agent" and "fresh" not in result:
                takeover()
            return original(frame, item, *args)

        setattr(link, boundary, intercepted)
    link._process(dequeued)
    drain(link)
    assert old.state == "cancelled"
    assert result["fresh"].state == "done"
    assert device.key_events.count(("press", old_key)) == result["old_presses"]
    assert ("press", next_key) in device.key_events
    assert not device.keys and not device.buttons
    assert not link.agent_busy()
