"""Computer-use contract checks: synthetic frames and in-memory links only."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from kvm.agent import AgentError, AgentService, FRAME_HEADER
from kvm.config import Config
from kvm.link import Link


class Relay:
    def __init__(self, broker):
        self.broker = broker
        self.conn = broker.register(self)
        self.requests = []
        broker.hello(self.conn, "viewer", ["frames", "frame_meta_v1"])
        self.video()

    def video(self, w=1920, h=1080, track="synthetic-a", ok=True):
        self.broker.video(self.conn, {"ok": ok, "w": w, "h": h, "source_track_id": track})

    def send_text(self, data):
        req = json.loads(data)
        self.requests.append(req)
        roi = req.get("roi") or {"x": 0, "y": 0, "width": 1920, "height": 1080}
        self.broker.deliver_metadata(self.conn, {
            "id": req["id"], "freshness": "unknown", "source_mode": "image_capture",
            "source_track_id": "synthetic-a", "source_seq": None, "source_age_ms": None,
            "capture_ms": 2.0, "encode_ms": 1.0, "roi": roi,
        })
        self.broker.deliver_binary(self.conn, FRAME_HEADER.pack(req["id"], 640, 360, 1920, 1080, 1)
                                   + b"\xff\xd8\xffsynthetic")


class ObservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.config = Config(Path(self.tmp.name) / "config.json")
        self.link = Link(self.config, lambda _: None)
        self.agent = AgentService(self.config, self.link, lambda _: None)
        self.relay = Relay(self.agent.frames)

    def tearDown(self):
        self.tmp.cleanup()

    def test_fresh_capture_does_not_reuse_pre_action_image(self):
        broker = self.agent.frames
        broker.grab()
        broker.grab()
        self.assertEqual(len(self.relay.requests), 1)
        broker.grab(fresh=True)
        self.assertEqual(len(self.relay.requests), 2)

    def test_raw_track_timing_basis_survives_broker_and_observation(self):
        deliver = self.agent.frames.deliver_metadata

        def raw_metadata(conn, msg):
            deliver(conn, dict(msg, source_mode="track_processor", source_age_basis="track_timeline",
                              source_age_ms=25, source_seq=7, freshness="fresh"))

        with patch.object(self.agent.frames, "deliver_metadata", side_effect=raw_metadata):
            _, meta = self.agent.observe(fresh=True)
        self.assertEqual(meta["source_mode"], "track_processor")
        self.assertEqual(meta["source_age_basis"], "track_timeline")
        self.assertGreaterEqual(meta["source_age_ms"], 25)

    def test_generation_changes_for_source_not_each_frame(self):
        before = self.agent.frames.generation()
        self.relay.video()
        self.assertEqual(before, self.agent.frames.generation())
        self.relay.video(track="synthetic-b")
        self.assertNotEqual(before, self.agent.frames.generation())

    def test_observation_geometry_bound_to_exported_crop(self):
        _, meta = self.agent.observe(roi={"x": 320, "y": 180, "width": 640, "height": 360})
        obs = self.agent.observations.get(meta["observation_id"], self.agent.frames.generation(),
                                          self.link.control_epoch)
        self.assertAlmostEqual(obs.point(0, 0)[0], (320 + .5) / 1920)
        self.assertAlmostEqual(obs.point(639, 359)[1], (180 + 359.5) / 1080)
        self.assertEqual(meta["freshness"], "unknown")
        self.assertIsNone(meta["source_age_ms"])

    def test_changed_control_or_source_rejects_old_observation(self):
        _, meta = self.agent.observe()
        self.link.pause_agent("synthetic takeover")
        with self.assertRaisesRegex(ValueError, "observation"):
            self.agent.observations.get(meta["observation_id"], self.agent.frames.generation(),
                                        self.link.control_epoch)

    def test_invalid_crop_rejected_without_relay(self):
        with self.assertRaises(AgentError):
            self.agent.observe(roi={"x": 1900, "y": 0, "width": 100, "height": 100})
        self.assertEqual(self.relay.requests, [])

    def test_duplicate_request_returns_one_ticket_and_conflict_rejects(self):
        self.link.driver = SimpleNamespace(hid_enabled=lambda: True)
        self.link.transport = object()
        action = [{"type": "key", "keys": "a"}]
        first = self.agent.run(action, timeout_ms=0, request_id="synthetic-1")[1]
        count = len(self.link._queue)
        second = self.agent.run(action, timeout_ms=0, request_id="synthetic-1")[1]
        self.assertEqual(first["ticket"], second["ticket"])
        self.assertEqual(count, len(self.link._queue))
        self.assertEqual(self.agent.request("synthetic-1")[1]["ticket"], first["ticket"])
        with self.assertRaisesRegex(AgentError, "different"):
            self.agent.run([{"type": "key", "keys": "b"}], timeout_ms=0, request_id="synthetic-1")
        self.assertFalse(second["outcome_known"])
        self.assertFalse(second["retryable"])

    def test_expired_history_is_unknown_and_never_permission_to_replay(self):
        with self.assertRaises(AgentError) as found:
            self.agent.request("unknown")
        self.assertFalse(found.exception.body()["outcome_known"])
        self.assertFalse(found.exception.body()["retryable"])

    def test_observation_expiry_does_not_change_the_current_epoch(self):
        _, meta = self.agent.observe()
        epoch = self.link.control_epoch
        with patch("kvm.observations.time.monotonic", return_value=10**12):
            with self.assertRaisesRegex(ValueError, "expired"):
                self.agent.observations.get(meta["observation_id"], self.agent.frames.generation(), epoch)
        self.assertEqual(self.link.control_epoch, epoch)

    def test_stopped_capture_invalidates_cached_observation(self):
        _, meta = self.agent.observe()
        self.relay.video(ok=False)
        with self.assertRaisesRegex(ValueError, "invalidated"):
            self.agent.observations.get(meta["observation_id"], self.agent.frames.generation(), self.link.control_epoch)

    def test_expired_request_is_removed_but_active_ticket_is_retained(self):
        self.link.driver = SimpleNamespace(hid_enabled=lambda: True)
        self.link.transport = object()
        first = self.agent.run([{"type": "key", "keys": "a"}], timeout_ms=0, request_id="active")[1]
        ticket = self.agent._tickets[first["ticket"]]
        with patch("kvm.agent.time.monotonic", return_value=10**12):
            self.assertEqual(self.agent.request("active")[1]["ticket"], ticket.id)
        ticket.item_failed(0, "cancelled", "synthetic cancellation", "cancelled")
        with patch("kvm.agent.time.monotonic", return_value=10**12):
            with self.assertRaises(AgentError):
                self.agent.request("active")

    def test_capacity_refusal_has_no_queued_side_effect(self):
        self.link.driver = SimpleNamespace(hid_enabled=lambda: True)
        self.link.transport = object()
        before = list(self.link._queue)  # source attachment may already have queued a safety release
        with patch("kvm.agent.MAX_TICKETS", 0):
            with self.assertRaises(AgentError) as found:
                self.agent.run([{"type": "key", "keys": "a"}], timeout_ms=0)
        self.assertEqual(found.exception.code, "busy")
        self.assertEqual(list(self.link._queue), before)

    def test_large_batch_has_no_supervision_action_limit(self):
        self.link.driver = SimpleNamespace(hid_enabled=lambda: True, ops=lambda: [], notice=lambda: "")
        self.link.transport = object()
        status, result = self.agent.run([{"type": "wait", "ms": 0}] * 60, timeout_ms=0)
        self.assertEqual(status, 504)
        self.assertEqual(len(result["results"]), 60)
        self.assertFalse(self.link.agent_paused)

    def test_resume_discards_previously_predicted_modifier_state(self):
        self.link.driver = SimpleNamespace(hid_enabled=lambda: True, ops=lambda: [], notice=lambda: "")
        self.link.transport = object()
        self.agent.run([{"type": "key_down", "key": "ctrl"}], timeout_ms=0)
        held = self.link._queue.popleft()
        self.link._remember(held)
        self.link._finish_item(held, "ok", "OK")
        self.agent.resume()
        result = self.agent.run([{"type": "key", "keys": "a"}], timeout_ms=0)[1]
        reports = [i for i in self.link._queue if i.ticket and i.ticket.id == result["ticket"] and i.op == "key_report"]
        self.assertTrue(reports)
        self.assertTrue(all(i.args["mods"] == 0 for i in reports))


if __name__ == "__main__":
    unittest.main()
