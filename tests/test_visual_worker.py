"""Synthetic frames and local state only; never opens the real KVM client."""

import copy
import json
import sqlite3
import threading
from dataclasses import replace
from importlib import import_module
from types import SimpleNamespace
from unittest import mock

import pytest

from agent_kit.kvm_client import LocalKVMError, Screenshot


BEFORE = Screenshot(b"synthetic-before", "image/png", 640, 360, 1280, 720, 0.0)
AFTER = replace(BEFORE, data=b"synthetic-after")
CLICK = {"type": "click", "x": 50, "y": 50}


class FakeClient:
    def __init__(self):
        self.current = {
            "ok": True,
            "agent": {"enabled": True, "paused": False,
                      "control_epoch": "boot-one:operator-release-one"},
            "link": {"state": "up", "hid": True, "killed": False},
            "screen": {"available": True, "width": 1280, "height": 720},
        }
        self.frames = [BEFORE, BEFORE, AFTER]
        self.sent = []
        self.captures = 0
        self.pauses = []
        self.on_send = None

    def status(self):
        return copy.deepcopy(self.current)

    def screenshot(self, **options):
        self.captures += 1
        return self.frames.pop(0)

    def actions(self, actions, *, space, control_epoch, timeout_ms, observation_id=None, request_id=None):
        assert space == "percent"
        assert control_epoch == self.current["agent"]["control_epoch"]
        self.sent.extend(actions)
        if self.on_send:
            self.on_send()
        return {"ok": True, "status": "done", "ticket": 7}

    def pause(self, reason):
        self.pauses.append(reason)
        self.current["agent"]["paused"] = True

    def resume(self):
        pytest.fail("A worker must not resume a pause implicitly")


def module():
    try:
        return import_module("agent_kit.visual_worker")
    except ModuleNotFoundError:
        pytest.fail("The visual worker has not been implemented")


@pytest.fixture
def synthetic_clock(monkeypatch):
    # Preserve real audit writes while removing disk latency from semantic tests.
    now = 100.0

    def monotonic():
        return now

    def sleep(seconds):
        nonlocal now
        now += seconds

    monkeypatch.setattr(module(), "time", SimpleNamespace(monotonic=monotonic, sleep=sleep))


def worker(client, directory):
    return module().VisualWorker(client, directory)


def run(instance, action_id="synthetic-case-one", plan=None, precondition=None, verify=None):
    return instance.run_once(
        action_id,
        plan or (lambda frame: CLICK),
        precondition=precondition or (lambda before, current: before.data == current.data),
        verify=verify or (lambda before, after: after.data == AFTER.data),
    )


def state(directory, action_id="synthetic-case-one"):
    with sqlite3.connect(directory / "visual_ops.sqlite3") as db:
        return db.execute("SELECT state FROM actions WHERE action_id = ?", (action_id,)).fetchone()[0]


def test_confirmed_requires_visible_result_and_durable_intent(tmp_path, synthetic_clock):
    client = FakeClient()
    client.on_send = lambda: pytest_assert(state(tmp_path) == "dispatched")
    result = run(worker(client, tmp_path))
    assert result == {"action_id": "synthetic-case-one", "state": "confirmed", "ticket": 7}
    assert state(tmp_path) == "confirmed"
    assert client.sent == [CLICK]
    events = [json.loads(line) for line in (tmp_path / "visual_ops.jsonl").read_text().splitlines()]
    assert [event["state"] for event in events] == ["prepared", "dispatched", "confirmed"]
    assert (tmp_path / "visual_ops.log").is_file()


def pytest_assert(condition):
    assert condition


@pytest.mark.parametrize("field,value", [("paused", True),
                                         ("control_epoch", None), ("enabled", False)])
def test_unready_worker_does_not_capture_or_dispatch(tmp_path, field, value):
    client = FakeClient()
    client.current["agent"][field] = value
    with pytest.raises(module().WorkerStopped):
        run(worker(client, tmp_path))
    assert client.captures == 0
    assert not client.sent


def test_pause_resume_during_planning_discards_the_old_plan(tmp_path):
    client = FakeClient()

    def plan(frame):
        client.current["agent"]["control_epoch"] = "boot-one:operator-release-two"
        return CLICK

    with pytest.raises(module().WorkerStopped):
        run(worker(client, tmp_path), plan=plan)
    assert not client.sent


@pytest.mark.parametrize("age", [None, -1.0, float("nan"), float("inf"), 10001.0])
def test_unusable_frame_age_blocks_input(tmp_path, age):
    client = FakeClient()
    client.frames[0] = replace(BEFORE, age_ms=age)
    with pytest.raises(module().WorkerStopped):
        run(worker(client, tmp_path))
    assert not client.sent


def test_resolution_change_invalidates_coordinates(tmp_path):
    client = FakeClient()
    client.frames[1] = replace(BEFORE, screen_w=1920, screen_h=1080)
    with pytest.raises(module().WorkerStopped):
        run(worker(client, tmp_path), precondition=lambda before, current: True)
    assert not client.sent


def test_changed_visible_precondition_blocks_input(tmp_path):
    client = FakeClient()
    with pytest.raises(module().WorkerStopped):
        run(worker(client, tmp_path), precondition=lambda before, current: False)
    assert not client.sent


def test_slow_planning_expires_observation_without_sleeping(tmp_path):
    client = FakeClient()
    clock = [100.0]

    def plan(frame):
        clock[0] += 30.0
        return CLICK

    with mock.patch("agent_kit.visual_worker.time.monotonic", side_effect=lambda: clock[0]):
        with pytest.raises(module().WorkerStopped):
            run(worker(client, tmp_path), plan=plan)
    assert not client.sent


def test_acknowledgement_without_visual_confirmation_is_unknown(tmp_path, synthetic_clock):
    client = FakeClient()
    with pytest.raises(module().WorkerStopped):
        run(worker(client, tmp_path), verify=lambda before, after: False)
    assert state(tmp_path) == "unknown"
    assert client.current["agent"]["paused"]


def test_timeout_is_durable_and_never_retried_by_a_new_worker(tmp_path, synthetic_clock):
    client = FakeClient()

    def timeout():
        raise LocalKVMError("timeout", "synthetic missing acknowledgement", 504,
                            {"ticket": 7, "status": "pending"})

    client.on_send = timeout
    with pytest.raises(module().WorkerStopped):
        run(worker(client, tmp_path))
    assert state(tmp_path) == "unknown"
    client.current["agent"]["paused"] = False  # simulated explicit operator release
    with sqlite3.connect(tmp_path / "visual_ops.sqlite3") as db:
        assert db.execute("SELECT ticket FROM actions").fetchone()[0] == 7
    client.current["agent"]["control_epoch"] = "new-operator-epoch"
    with pytest.raises(module().WorkerStopped) as exc:
        run(worker(client, tmp_path))
    assert exc.value.code == "already_recorded"
    assert client.sent == [CLICK]


def test_confirmed_action_key_is_not_reused(tmp_path, synthetic_clock):
    client = FakeClient()
    instance = worker(client, tmp_path)
    run(instance)
    with pytest.raises(module().WorkerStopped) as exc:
        run(instance)
    assert exc.value.code == "already_recorded"
    assert len(client.sent) == 1


def test_concurrent_workers_cannot_overlap(tmp_path, monkeypatch):
    # This checks mutual exclusion, not disk/scheduler latency (covered separately).
    monkeypatch.setattr(module().time, "monotonic", lambda: 100.0)
    first, second = FakeClient(), FakeClient()
    entered, release = threading.Event(), threading.Event()
    outcomes = []

    def plan(frame):
        entered.set()
        assert release.wait(5)
        return CLICK

    def first_run():
        try:
            outcomes.append(run(worker(first, tmp_path), plan=plan))
        except Exception as exc:
            outcomes.append(exc)

    thread = threading.Thread(target=first_run)
    thread.start()
    try:
        assert entered.wait(5)
        with pytest.raises(module().WorkerStopped) as exc:
            run(worker(second, tmp_path), action_id="synthetic-case-two")
        assert exc.value.code == "busy"
        assert not second.sent and not second.pauses
    finally:
        release.set()
        thread.join(5)
    assert not thread.is_alive()
    assert outcomes and isinstance(outcomes[0], dict), outcomes


def test_held_input_actions_are_not_accepted(tmp_path):
    client = FakeClient()
    with pytest.raises(module().WorkerStopped):
        run(worker(client, tmp_path), plan=lambda frame: {"type": "key_down", "key": "ctrl"})
    assert not client.sent


def test_raw_frames_and_typed_content_are_not_persisted(tmp_path, synthetic_clock):
    client = FakeClient()
    run(worker(client, tmp_path), plan=lambda frame: {"type": "type", "text": "SYNTHETIC-PRIVATE-BODY"})
    for path in tmp_path.iterdir():
        if path.is_file():
            contents = path.read_bytes()
            assert b"SYNTHETIC-PRIVATE-BODY" not in contents
            assert BEFORE.data not in contents
            assert AFTER.data not in contents


def test_audit_write_failure_prevents_dispatch(tmp_path):
    client = FakeClient()
    instance = worker(client, tmp_path)
    (tmp_path / "visual_ops.jsonl").mkdir()
    with pytest.raises(module().WorkerStopped):
        run(instance)
    assert not client.sent
    assert client.pauses


def test_verifier_exception_leaves_unknown_without_logging_exception_text(tmp_path, synthetic_clock):
    client = FakeClient()

    def verify(before, after):
        raise ValueError("SYNTHETIC-PRIVATE-EXCEPTION")

    with pytest.raises(module().WorkerStopped) as exc:
        run(worker(client, tmp_path), verify=verify)
    assert "SYNTHETIC-PRIVATE-EXCEPTION" not in str(exc.value)
    assert state(tmp_path) == "unknown"


def test_slow_audit_write_cannot_dispatch_an_expired_observation(tmp_path):
    client = FakeClient()
    instance = worker(client, tmp_path)
    clock = [100.0]
    original_record = instance._record

    def slow_record(db, action_id, state, ticket=None):
        original_record(db, action_id, state, ticket)
        if state == "dispatched":
            clock[0] += 30.0

    with mock.patch("agent_kit.visual_worker.time.monotonic", side_effect=lambda: clock[0]):
        with mock.patch.object(instance, "_record", side_effect=slow_record):
            with pytest.raises(module().WorkerStopped):
                run(instance)
    assert not client.sent


def test_unresolved_action_blocks_different_action_after_restart(tmp_path, synthetic_clock):
    client = FakeClient()
    with pytest.raises(module().WorkerStopped):
        run(worker(client, tmp_path), verify=lambda before, after: False)
    assert state(tmp_path) == "unknown"
    client.current["agent"]["paused"] = False  # simulated operator release, not reconciliation
    previous_captures = client.captures
    with pytest.raises(module().WorkerStopped) as exc:
        run(worker(client, tmp_path), action_id="synthetic-case-two")
    assert exc.value.code == "unresolved"
    assert client.captures == previous_captures
    assert len(client.sent) == 1


def test_cached_frame_cannot_verify_a_new_action(tmp_path, synthetic_clock):
    client = FakeClient()
    client.frames = [BEFORE, BEFORE, replace(AFTER, age_ms=900.0), AFTER]
    result = run(worker(client, tmp_path))
    assert result["state"] == "confirmed"
    assert client.captures == 4
    assert len(client.sent) == 1


def test_screenshot_transfer_time_counts_toward_freshness(tmp_path):
    client = FakeClient()
    clock = [100.0]
    get_frame = client.screenshot

    def delayed_frame(**options):
        if client.captures == 0:
            clock[0] += 30.0
        return get_frame(**options)

    client.screenshot = delayed_frame
    with mock.patch("agent_kit.visual_worker.time.monotonic", side_effect=lambda: clock[0]):
        with pytest.raises(module().WorkerStopped):
            run(worker(client, tmp_path))
    assert not client.sent


def test_worker_through_real_client_and_fake_esp32(tmp_path):
    from agent_kit.kvm_client import LocalKVMClient
    from test_agent_api import FakePage, Harness, JPEG, wait_for

    harness = Harness()
    page = FakePage(harness, image=JPEG)
    try:
        assert wait_for(lambda: harness.app.agent.status()["screen"]["available"])
        client = LocalKVMClient(f"http://127.0.0.1:{harness.port}", token=harness.token)
        real_actions = client.actions

        def action_and_render(*args, **kwargs):
            result = real_actions(*args, **kwargs)
            page.image = JPEG + b"synthetic-visible-result"
            return result

        with mock.patch.object(client, "actions", side_effect=action_and_render):
            result = run(
                worker(client, tmp_path),
                plan=lambda frame: {"type": "key", "keys": "tab"},
                verify=lambda before, after: after.data.endswith(b"synthetic-visible-result"),
            )
        assert result["state"] == "confirmed"
        assert state(tmp_path) == "confirmed"
        assert harness.app.agent.status()["agent"]["paused"] is False
        assert harness.device.key_events.count(("press", 0x2B)) == 1
    finally:
        page.close()
        harness.close()


def test_post_action_capture_failure_preserves_known_ticket(tmp_path, synthetic_clock):
    client = FakeClient()
    get_frame = client.screenshot

    def disconnected_capture(**options):
        if client.captures == 2:
            raise LocalKVMError("unreachable", "synthetic capture connection lost")
        return get_frame(**options)

    client.screenshot = disconnected_capture
    with pytest.raises(module().WorkerStopped):
        run(worker(client, tmp_path))
    assert state(tmp_path) == "unknown"
    with sqlite3.connect(tmp_path / "visual_ops.sqlite3") as db:
        assert db.execute("SELECT ticket FROM actions").fetchone()[0] == 7
