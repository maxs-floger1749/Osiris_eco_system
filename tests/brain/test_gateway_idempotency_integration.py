import unittest

from core.brain.gateway_client import BrainGatewayClient, GatewayResponse
from core.brain.idempotency_guard import TaskIdempotencyGuard


def _header_ci(req, name: str):
    target = name.lower()
    for k, v in getattr(req, "headers", {}).items():
        if k.lower() == target:
            return v
    for k, v in getattr(req, "unredirected_hdrs", {}).items():
        if k.lower() == target:
            return v
    return req.get_header(name.capitalize())


class GatewayIdempotencyIntegrationTests(unittest.TestCase):
    def test_duplicate_submit_is_deduplicated_without_second_network_call(self):
        calls = {"n": 0, "idem": None, "auth": None}

        def opener(req, timeout):
            calls["n"] += 1
            calls["idem"] = _header_ci(req, "X-Idempotency-Key")
            calls["auth"] = _header_ci(req, "Authorization")
            return GatewayResponse(ok=True, status=200, data={"accepted": True})

        guard = TaskIdempotencyGuard(ttl_sec=60.0)
        client = BrainGatewayClient("https://brain.example.invalid", token="tok", opener=opener)

        r1 = client.submit_task_idempotent({"task_id": "t-42"}, guard, "idem-42", now=10.0)
        r2 = client.submit_task_idempotent({"task_id": "t-42"}, guard, "idem-42", now=15.0)

        self.assertTrue(r1.ok)
        self.assertTrue(r2.ok)
        self.assertTrue(r2.data.get("deduplicated"))
        self.assertEqual(calls["n"], 1)
        self.assertEqual(calls["idem"], "idem-42")
        self.assertEqual(calls["auth"], "Bearer tok")


if __name__ == "__main__":
    unittest.main()
