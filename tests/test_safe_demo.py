import unittest
from examples.fake_agent_demo import run_demo


class SafeDemoTests(unittest.TestCase):
    def test_screenshot_click_type_verify_uses_only_fake_devices(self):
        result = run_demo()
        self.assertTrue(result["synthetic_only"])
        self.assertEqual(result["clicks"], 1)
        self.assertTrue(result["image_changed"])
        self.assertTrue(result["paused_at_end"])


if __name__ == "__main__":
    unittest.main()
