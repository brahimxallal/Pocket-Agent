"""Control API checks against temporary config and a loopback fake ESP32 only."""

import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from test_agent_api import Harness, wait_for

from kvm.config import DEFAULTS, ConfigError, validate_agent


class UnrestrictedApiRegressionTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness(supervised_mode=True)  # legacy setting must no longer restrict input

    def tearDown(self):
        self.h.close()

    def test_legacy_setting_starts_unpaused(self):
        state = self.h.api("GET", "status")[1]["agent"]
        self.assertFalse(state["paused"])
        self.assertNotIn("supervised_mode", state)

    def test_authenticated_bearer_can_resume(self):
        self.h.app.agent.pause("test pause")
        status, state = self.h.api("POST", "resume")
        self.assertEqual(status, 200, state)
        self.assertFalse(state["agent"]["paused"])

    def test_more_than_fifty_actions_do_not_pause(self):
        self.h.app.agent.resume()
        for _ in range(6):
            epoch = self.h.api("GET", "status")[1]["agent"]["control_epoch"]
            status, result = self.h.api("POST", "actions", {
                "actions": [{"type": "wait", "ms": 0}] * 10, "control_epoch": epoch})
            self.assertEqual(status, 200, result)
        self.assertFalse(self.h.app.link.agent_paused)

    def test_elapsed_time_does_not_pause(self):
        self.h.app.agent.resume()
        epoch = self.h.api("GET", "status")[1]["agent"]["control_epoch"]
        later = time.monotonic() + 601
        with patch("kvm.agent.time", SimpleNamespace(monotonic=lambda: later)):
            status, result = self.h.api("POST", "actions", {
                "actions": [{"type": "wait", "ms": 0}], "control_epoch": epoch})
        self.assertEqual(status, 200, result)
        self.assertFalse(self.h.app.link.agent_paused)


class ControlSettingsTests(unittest.TestCase):
    def test_observation_ttl_has_a_bounded_default(self):
        self.assertEqual(DEFAULTS["agent"].get("observation_ttl_s"), 30)
        for value in (4, 121, True):
            with self.subTest(value=value), self.assertRaises(ConfigError):
                validate_agent({"observation_ttl_s": value}, DEFAULTS["agent"])
        for value in (5, 30, 120):
            self.assertEqual(validate_agent({"observation_ttl_s": value}, DEFAULTS["agent"])
                             ["observation_ttl_s"], value)

    def test_deprecated_supervision_setting_is_ignored(self):
        for raw in ({"supervised_mode": "yes"},
                    {"supervised_mode": True, "auto_pause_on_human": False}):
            with self.subTest(raw=raw):
                self.assertNotIn("supervised_mode", validate_agent(raw, DEFAULTS["agent"]))

    def test_startup_is_unpaused_with_a_new_epoch(self):
        epochs = []
        for _ in range(2):
            h = Harness(supervised_mode=True)
            try:
                state = h.api("GET", "status")[1]["agent"]
                self.assertNotIn("supervised_mode", state)
                self.assertFalse(state["paused"])
                epoch = state.get("control_epoch")
                self.assertIsInstance(epoch, str)
                self.assertTrue(epoch)
                epochs.append(epoch)
            finally:
                h.close()
        self.assertNotEqual(epochs[0], epochs[1])


class ControlApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.h = Harness()

    @classmethod
    def tearDownClass(cls):
        cls.h.close()

    def setUp(self):
        self.h.app.agent.release()
        self.h.app.agent.resume()
        self.assertTrue(wait_for(lambda: not self.h.app.link.agent_busy()))

    def epoch(self):
        return self.h.api("GET", "status")[1]["agent"].get("control_epoch")

    def test_optional_epoch_is_checked_when_supplied(self):
        action = {"type": "key", "keys": "a"}
        status, result = self.h.api("POST", "actions", {"actions": [action]})
        self.assertEqual(status, 200, result)
        status, result = self.h.api("POST", "actions", {
            "actions": [action], "control_epoch": "stale-observation"})
        self.assertEqual((status, result.get("code")), (409, "stale_control"))
        status, result = self.h.api("POST", "actions", {
            "actions": [action], "control_epoch": self.epoch()})
        self.assertEqual(status, 200, result)

    def test_convenience_action_accepts_optional_context(self):
        status, result = self.h.api("POST", "key", {"keys": "a"})
        self.assertEqual(status, 200, result)

    def test_every_control_transition_invalidates_old_observations(self):
        previous = self.epoch()
        for transition in (self.h.app.agent.pause, self.h.app.agent.resume,
                           self.h.app.agent.release):
            transition()
            current = self.epoch()
            self.assertNotEqual(previous, current)
            previous = current

    def test_pointer_motion_does_not_pause_after_inactivity(self):
        self.h.app.link.last_agent_at = 0.0  # no HID in the recent-activity window
        for event in ({"op": "ma", "x": 0.1, "y": 0.2, "buttons": 0},
                      {"op": "mr", "dx": 1, "dy": 0, "buttons": 0}):
            with self.subTest(op=event["op"]):
                self.h.app.agent.resume()
                self.h.app.agent.note_human(event)
                self.assertFalse(self.h.app.link.agent_paused)

    def test_pause_releases_an_idle_completed_key_down(self):
        status, result = self.h.api("POST", "actions", {
            "actions": [{"type": "key_down", "key": "ctrl"}], "control_epoch": self.epoch()})
        self.assertEqual(status, 200, result)
        self.assertEqual(self.h.device.keys, {0xE0})
        self.assertTrue(wait_for(lambda: not self.h.app.link.agent_busy()))
        self.h.app.agent.pause("idle takeover")
        self.assertTrue(wait_for(lambda: not self.h.device.keys, 1.0), self.h.device.keys)

    def exercise_interruption(self, method, action):
        """Hold a real link operation at a chosen boundary while the operator takes over."""
        link = self.h.app.link
        original = getattr(link, method)
        reached, proceed = threading.Event(), threading.Event()
        results = {}

        def blocked(*args):
            item = args[0] if method == "_process" else args[1]
            if item.source == "agent" and not reached.is_set():
                reached.set()
                if not proceed.wait(3):
                    raise RuntimeError("test barrier timed out")
            return original(*args)

        old_epoch = self.epoch()

        def submit_old():
            results["old"] = self.h.api("POST", "actions", {
                "actions": [action], "control_epoch": old_epoch})

        start = len(self.h.device.key_events)
        setattr(link, method, blocked)
        worker = threading.Thread(target=submit_old)
        worker.start()
        try:
            self.assertTrue(reached.wait(3))
            self.h.app.agent.pause("race takeover")
            self.h.app.agent.resume()  # operator explicitly permits fresh work
            status, pending = self.h.api("POST", "actions", {
                "actions": [{"type": "key", "keys": "b"}],
                "control_epoch": self.epoch(), "timeout_ms": 0})
            self.assertEqual(status, 504, pending)
            proceed.set()
            worker.join(3)
            self.assertFalse(worker.is_alive())
            self.assertTrue(wait_for(lambda: not link.agent_busy()))
            self.assertNotEqual(results["old"][0], 200)
            self.assertNotIn(("press", 4), self.h.device.key_events[start:])
            self.assertIn(("press", 5), self.h.device.key_events[start:])
            self.assertFalse(self.h.device.keys)
        finally:
            proceed.set()
            worker.join(3)
            setattr(link, method, original)

    def test_pause_resume_invalidates_an_item_already_dequeued(self):
        self.exercise_interruption("_process", {"type": "key_down", "key": "a"})

    def test_pause_resume_invalidates_an_item_waiting_for_ack(self):
        self.exercise_interruption("_wait_reply", {"type": "key", "keys": "ctrl+a"})

    def test_pause_linearizes_with_transmission_not_ack_wait(self):
        link = self.h.app.link
        original = link.transport.send
        reached, proceed, paused = threading.Event(), threading.Event(), threading.Event()
        results = {}

        def blocked_send(data):
            if link._current is not None and link._current.source == "agent" and not reached.is_set():
                reached.set()
                if not proceed.wait(3):
                    raise RuntimeError("test barrier timed out")
            return original(data)

        epoch = self.epoch()

        def submit():
            results["action"] = self.h.api("POST", "actions", {
                "actions": [{"type": "key", "keys": "a"}], "control_epoch": epoch})

        def pause():
            self.h.app.agent.pause("at transmission")
            paused.set()

        link.transport.send = blocked_send
        worker, operator = threading.Thread(target=submit), threading.Thread(target=pause)
        worker.start()
        try:
            self.assertTrue(reached.wait(3))
            operator.start()
            self.assertFalse(paused.wait(0.1), "pause returned before the earlier send was committed")
            proceed.set()
            self.assertTrue(paused.wait(3))
            worker.join(3)
            self.assertTrue(wait_for(lambda: not self.h.device.keys))
        finally:
            proceed.set()
            worker.join(3)
            if operator.ident is not None:
                operator.join(3)
            link.transport.send = original

    def test_pause_invalidates_synthetic_hold_refresh(self):
        link = self.h.app.link
        original = link._exchange
        reached, proceed = threading.Event(), threading.Event()
        epoch = self.epoch()

        def blocked(frame, item):
            if item.source == "keepalive" and not reached.is_set():
                reached.set()
                if not proceed.wait(3):
                    raise RuntimeError("test barrier timed out")
            return original(frame, item)

        def submit():
            self.h.api("POST", "actions", {
                "actions": [{"type": "key_down", "key": "ctrl"}, {"type": "wait", "ms": 3000}],
                "control_epoch": epoch})

        link._exchange = blocked
        worker = threading.Thread(target=submit)
        worker.start()
        try:
            self.assertTrue(reached.wait(3))
            presses = len(self.h.device.commands("key_press"))
            self.h.app.agent.pause("during hold refresh")
            proceed.set()
            worker.join(3)
            self.assertTrue(wait_for(lambda: not self.h.device.keys))
            self.assertEqual(len(self.h.device.commands("key_press")), presses)
        finally:
            proceed.set()
            worker.join(3)
            link._exchange = original

    def test_operator_page_token_can_resume(self):
        self.h.app.agent.pause("operator takeover")
        status, state = self.h.api("POST", "resume", bearer=None, headers={
            "X-KVM-Token": self.h.app.token, "Origin": self.h.app.url.rstrip("/")})
        self.assertEqual(status, 200, state)
        self.assertFalse(state["agent"]["paused"])

    def test_epoch_change_cancels_an_inflight_wait(self):
        link = self.h.app.link
        epoch = self.epoch()
        result = {}

        def submit():
            result["response"] = self.h.api("POST", "actions", {
                "actions": [{"type": "wait", "ms": 3000}], "control_epoch": epoch})

        worker = threading.Thread(target=submit)
        worker.start()
        try:
            self.assertTrue(wait_for(lambda: link._current is not None and link._current.op == "noop"))
            self.h.app.agent.resume()  # even a repeated operator release invalidates prior work
            worker.join(3)
            self.assertFalse(worker.is_alive())
            self.assertEqual(result["response"][0], 409, result)
            self.assertEqual(result["response"][1]["status"], "cancelled")
        finally:
            self.h.app.agent.release()
            worker.join(3)


if __name__ == "__main__":
    unittest.main()
