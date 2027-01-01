import unittest

from core.brain.brain_sync_protocol import build_android_sync_envelope
from core.brain.gateway_client import BrainGatewayClient, GatewayResponse


class GatewayRetryAndSyncTests(unittest.TestCase):
    def test_retries_transient_503_then_succeeds(self):
        calls = {"n": 0}

        def opener(req, timeout):
            calls["n"] += 1
            if calls["n"] < 3:
                return GatewayResponse(ok=False, status=503, data={}, error="busy")
            return GatewayResponse(ok=True, status=200, data={"approvals": []})

        client = BrainGatewayClient("https://brain.example.invalid", token="tok", opener=opener)
        res = client.request_with_retry("GET", "/approvals?status=pending", max_attempts=3, backoff_sec=0.0)
        self.assertTrue(res.ok)
        self.assertEqual(calls["n"], 3)

    def test_android_sync_envelope_fallback(self):
        env = build_android_sync_envelope("osiris", last_event_id="ev-9", voice_available=False)
        self.assertEqual(env["platform"], "android")
        self.assertEqual(env["transport_mode"], "text-fallback")
        self.assertEqual(env["last_event_id"], "ev-9")


if __name__ == "__main__":
    unittest.main()
