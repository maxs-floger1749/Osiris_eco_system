import unittest

from core.brain.gateway_client import BrainGatewayClient, GatewayResponse


class GatewayClientTests(unittest.TestCase):
    def test_bearer_header_and_task_submit(self):
        seen = {}

        def fake_opener(req, timeout):
            seen["auth"] = req.get_header("Authorization")
            seen["url"] = req.full_url
            seen["timeout"] = timeout
            return GatewayResponse(ok=True, status=200, data={"accepted": True})

        client = BrainGatewayClient("https://brain.example.invalid", token="tok-123", timeout_sec=5.0, opener=fake_opener)
        res = client.submit_task({"task_id": "t-1"})
        self.assertTrue(res.ok)
        self.assertEqual(seen["auth"], "Bearer tok-123")
        self.assertEqual(seen["url"], "https://brain.example.invalid/tasks")
        self.assertEqual(seen["timeout"], 5.0)

    def test_voice_fallback_when_unavailable(self):
        client = BrainGatewayClient("https://brain.example.invalid")
        out = client.send_voice_or_text("check queue", voice_available=False)
        self.assertEqual(out["mode"], "text-fallback")
        self.assertTrue(out["degraded"])


if __name__ == "__main__":
    unittest.main()
