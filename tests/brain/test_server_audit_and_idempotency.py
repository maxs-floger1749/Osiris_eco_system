import unittest

from core.brain.idempotency_guard import TaskIdempotencyGuard
from core.brain.server_audit import audit_brain_server_env


class ServerAuditAndIdempotencyTests(unittest.TestCase):
    def test_server_audit_flags_missing_token_and_passes_with_token(self):
        missing = audit_brain_server_env({})
        self.assertFalse(missing.ok)
        self.assertIn("missing_OSIRIS_BRAIN_TOKEN", missing.findings)

        ok = audit_brain_server_env({"OSIRIS_BRAIN_TOKEN": "secret-tok", "BRAIN_HOST": "127.0.0.1"})
        self.assertTrue(ok.ok)
        self.assertEqual(ok.findings, [])

    def test_idempotency_deduplicates_until_ttl_expiry(self):
        guard = TaskIdempotencyGuard(ttl_sec=10.0, max_entries=32)
        is_new1, rec1 = guard.register_or_get("k-1", "task-a", now=100.0)
        is_new2, rec2 = guard.register_or_get("k-1", "task-b", now=105.0)
        self.assertTrue(is_new1)
        self.assertFalse(is_new2)
        self.assertEqual(rec2.task_id, rec1.task_id)

        is_new3, rec3 = guard.register_or_get("k-1", "task-c", now=111.0)
        self.assertTrue(is_new3)
        self.assertEqual(rec3.task_id, "task-c")


if __name__ == "__main__":
    unittest.main()
