import unittest
from agent_kit import __version__
from agent_kit.diagnose import inspect_status


class DiagnosticsTests(unittest.TestCase):
    def test_diagnostics_only_reads_status_and_omits_private_labels(self):
        class Client:
            def status(self):
                return {"ok": True, "version": "test", "agent": {"enabled": True, "paused": True},
                        "link": {"state": "up", "hid": True, "killed": False},
                        "screen": {"available": True, "width": 1920, "height": 1080,
                                   "label": "PRIVATE_SENTINEL"},
                        "typing": {"default_layout": "fr"}, "capabilities": {"observations": True}}
        result = inspect_status(Client())
        self.assertNotIn("supervised_mode", result["checks"])
        self.assertTrue(result["checks"]["capture_available"])
        self.assertNotIn("PRIVATE_SENTINEL", str(result))
        self.assertEqual(result["keyboard_layout"], "fr")
        self.assertEqual(result["server_version"], "test")
        self.assertEqual(result["client_version"], __version__)

    def test_missing_hardware_state_is_not_reported_ready(self):
        class Client:
            def status(self):
                return {"ok": True, "agent": {}, "link": {}, "screen": {}}
        self.assertFalse(inspect_status(Client())["ready"])

    def test_disabled_agent_is_not_ready_even_when_hardware_is_ready(self):
        class Client:
            def status(self):
                return {"ok": True, "agent": {"enabled": False, "paused": False},
                        "link": {"state": "up", "hid": True, "killed": False},
                        "screen": {"available": True}, "capabilities": {"observations": True}}
        self.assertFalse(inspect_status(Client())["ready"])

    def test_ready_server_needs_no_supervision_flag_or_operator_resume(self):
        class Client:
            def status(self):
                return {"ok": True, "agent": {"enabled": True, "paused": False},
                        "link": {"state": "up", "hid": True, "killed": False},
                        "screen": {"available": True}, "capabilities": {"observations": True}}
        result = inspect_status(Client())
        self.assertTrue(result["ready"])
        self.assertNotIn("Resume only", result["next_step"])


if __name__ == "__main__":
    unittest.main()
