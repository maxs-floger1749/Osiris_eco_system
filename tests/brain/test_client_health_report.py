import unittest

from core.brain.client_health_report import build_gateway_readiness_report


class ClientHealthReportTests(unittest.TestCase):
    def test_readiness_report_masks_token_and_flags_missing(self):
        rep = build_gateway_readiness_report("https://brain.example.invalid", env={})
        self.assertFalse(rep.ready)
        self.assertIn("missing_OSIRIS_BRAIN_TOKEN", rep.findings)
        self.assertNotIn("token", rep.effective)

        ok = build_gateway_readiness_report(
            "https://brain.example.invalid",
            env={"OSIRIS_BRAIN_TOKEN": "tok-secret", "BRAIN_HOST": "127.0.0.1"},
        )
        self.assertTrue(ok.ready)
        self.assertEqual(ok.effective["token_configured"], "yes")


if __name__ == "__main__":
    unittest.main()
