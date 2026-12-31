"""Device sync: revisions, idempotent operations, conflicts, revocation."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from implementations.brain.sync import (  # noqa: E402
    MAX_PAYLOAD_BYTES,
    SyncConflict,
    SyncStore,
)


class SyncStoreTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = SyncStore(Path(self.temp.name) / "sync.db")
        self.store.register_device("laptop", "p1")
        self.store.register_device("phone", "p1")

    def tearDown(self):
        self.temp.cleanup()

    def test_first_write_creates_revision_one(self):
        result = self.store.apply("p1", "notes", "laptop", base_revision=0,
                                  payload={"text": "v1"}, op_id="op-1")
        self.assertEqual(result.status, "applied")
        self.assertEqual(result.revision, 1)
        self.assertEqual(self.store.get("p1", "notes")["payload"], {"text": "v1"})

    def test_retried_operation_is_not_applied_twice(self):
        self.store.apply("p1", "notes", "laptop", base_revision=0,
                         payload={"text": "v1"}, op_id="op-1")
        again = self.store.apply("p1", "notes", "laptop", base_revision=0,
                                 payload={"text": "v1"}, op_id="op-1")
        self.assertTrue(again.duplicate)
        self.assertEqual(again.revision, 1)
        self.assertEqual(len(self.store.history("p1", "notes")), 1)

    def test_stale_base_is_a_conflict_with_server_state(self):
        self.store.apply("p1", "notes", "laptop", base_revision=0,
                         payload={"text": "v1"}, op_id="op-1")
        self.store.apply("p1", "notes", "phone", base_revision=1,
                         payload={"text": "v2"}, op_id="op-2")
        with self.assertRaises(SyncConflict) as caught:
            self.store.apply("p1", "notes", "laptop", base_revision=1,
                             payload={"text": "stale"}, op_id="op-3")
        self.assertEqual(caught.exception.server_revision, 2)
        self.assertEqual(caught.exception.server_payload, {"text": "v2"})
        self.assertEqual(self.store.get("p1", "notes")["payload"], {"text": "v2"})
        statuses = [item["status"] for item in self.store.history("p1", "notes")]
        self.assertIn("conflict", statuses)

    def test_conflict_can_be_resolved_towards_the_client(self):
        self.store.apply("p1", "notes", "laptop", base_revision=0,
                         payload={"text": "v1"}, op_id="op-1")
        with self.assertRaises(SyncConflict):
            self.store.apply("p1", "notes", "phone", base_revision=0,
                             payload={"text": "phone"}, op_id="op-2")
        resolved = self.store.resolve("p1", "notes", "phone", op_id="op-2",
                                      resolution="client")
        self.assertEqual(resolved.status, "resolved_client")
        self.assertEqual(resolved.revision, 2)
        self.assertEqual(self.store.get("p1", "notes")["payload"],
                         {"text": "phone"})

    def test_conflict_can_be_resolved_towards_the_server(self):
        self.store.apply("p1", "notes", "laptop", base_revision=0,
                         payload={"text": "v1"}, op_id="op-1")
        with self.assertRaises(SyncConflict):
            self.store.apply("p1", "notes", "phone", base_revision=0,
                             payload={"text": "phone"}, op_id="op-2")
        resolved = self.store.resolve("p1", "notes", "phone", op_id="op-2",
                                      resolution="server")
        self.assertEqual(resolved.revision, 1)
        self.assertEqual(self.store.get("p1", "notes")["payload"], {"text": "v1"})

    def test_resolution_validates_input(self):
        with self.assertRaises(ValueError):
            self.store.resolve("p1", "notes", "phone", op_id="missing",
                               resolution="both")
        with self.assertRaises(KeyError):
            self.store.resolve("p1", "notes", "phone", op_id="missing",
                               resolution="server")

    def test_revoked_device_loses_write_access(self):
        self.store.revoke_device("phone")
        with self.assertRaises(PermissionError):
            self.store.apply("p1", "notes", "phone", base_revision=0,
                             payload={"text": "x"}, op_id="op-9")
        self.assertTrue(self.store.apply("p1", "notes", "laptop", base_revision=0,
                                         payload={"text": "y"},
                                         op_id="op-10").status == "applied")

    def test_unregistered_or_foreign_device_is_refused(self):
        with self.assertRaises(PermissionError):
            self.store.apply("p1", "notes", "unknown", base_revision=0,
                             payload={}, op_id="op-1")
        self.store.register_device("other", "p2")
        with self.assertRaises(PermissionError):
            self.store.apply("p1", "notes", "other", base_revision=0,
                             payload={}, op_id="op-2")

    def test_payload_limits_and_serialisability(self):
        with self.assertRaises(ValueError):
            self.store.apply("p1", "notes", "laptop", base_revision=0,
                             payload={"blob": "x" * (MAX_PAYLOAD_BYTES + 1)},
                             op_id="op-1")
        with self.assertRaises(ValueError):
            self.store.apply("p1", "notes", "laptop", base_revision=0,
                             payload=object(), op_id="op-2")
        with self.assertRaises(ValueError):
            self.store.apply("p1", "notes", "laptop", base_revision=-1,
                             payload={}, op_id="op-3")

    def test_documents_are_isolated_per_project(self):
        self.store.register_device("other", "p2")
        self.store.apply("p1", "notes", "laptop", base_revision=0,
                         payload={"text": "one"}, op_id="op-1")
        self.store.apply("p2", "notes", "other", base_revision=0,
                         payload={"text": "two"}, op_id="op-2")
        self.assertEqual(self.store.get("p1", "notes")["payload"], {"text": "one"})
        self.assertEqual(self.store.get("p2", "notes")["payload"], {"text": "two"})
        self.assertEqual(len(self.store.list_documents("p1")), 1)

    def test_unknown_document_reads_as_revision_zero(self):
        document = self.store.get("p1", "absent")
        self.assertEqual(document["revision"], 0)
        self.assertIsNone(document["payload"])


if __name__ == "__main__":
    unittest.main()
