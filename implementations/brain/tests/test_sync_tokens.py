"""Device session tokens: issuance, enforcement, expiry, revocation."""
from __future__ import annotations

import hashlib
import pathlib
import sqlite3
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

import support  # noqa: E402
from implementations.brain.sync import SyncConflict  # noqa: E402

try:
    from fastapi.testclient import TestClient

    from implementations.brain import server
except ImportError:  # pragma: no cover - optional dependency
    TestClient = None
    server = None

TOKEN = "test-token"
HEADERS = {"X-Osiris-Token": TOKEN}


class DeviceTokenTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("p1")
        self.brain.sync.register_device("phone", "p1")
        self.sync = self.brain.sync

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, token=None, op_id="op-1"):
        return self.sync.apply("p1", "note:1", "phone", base_revision=0,
                               payload={"v": 1}, op_id=op_id, token=token)

    def _expire(self, device_id="phone"):
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE sync_devices SET token_expires=1 WHERE device_id=?",
                       (device_id,))

    def test_only_a_digest_is_stored(self):
        issued = self.brain.issue_device_token("p1", "phone")
        with sqlite3.connect(self.db) as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT token_hash FROM sync_devices WHERE device_id=?",
                             ("phone",)).fetchone()
        self.assertNotEqual(row["token_hash"], issued["token"])
        self.assertEqual(row["token_hash"],
                         hashlib.sha256(issued["token"].encode()).hexdigest())
        self.assertGreater(len(issued["token"]), 30)

    def test_a_device_without_a_token_keeps_working(self):
        self.assertEqual(self._write().status, "applied")
        self.assertFalse(self.sync.device_status("phone")["token_active"])

    def test_once_a_token_exists_every_write_must_present_it(self):
        issued = self.brain.issue_device_token("p1", "phone")
        with self.assertRaises(PermissionError) as caught:
            self._write()
        self.assertIn("must present its token", str(caught.exception))
        result = self._write(token=issued["token"])
        self.assertEqual(result.status, "applied")

    def test_a_wrong_token_is_refused(self):
        self.brain.issue_device_token("p1", "phone")
        with self.assertRaises(PermissionError) as caught:
            self._write(token="not-the-token")
        self.assertIn("wrong token", str(caught.exception))

    def test_a_revoked_token_is_refused_and_reported(self):
        issued = self.brain.issue_device_token("p1", "phone")
        self.brain.revoke_device_token("p1", "phone")
        status = self.sync.device_status("phone")
        self.assertTrue(status["token_revoked"])
        self.assertFalse(status["token_active"])
        self.assertFalse(self.sync.verify_token("phone", issued["token"]))
        with self.assertRaises(PermissionError) as caught:
            self._write(token=issued["token"])
        self.assertIn("revoked", str(caught.exception))

    def test_an_expired_token_is_refused(self):
        issued = self.brain.issue_device_token("p1", "phone")
        self.assertTrue(self.sync.verify_token("phone", issued["token"]))
        self._expire()
        self.assertFalse(self.sync.verify_token("phone", issued["token"]))
        with self.assertRaises(PermissionError) as caught:
            self._write(token=issued["token"])
        self.assertIn("expired", str(caught.exception))

    def test_issuing_for_a_revoked_or_unknown_device_is_refused(self):
        with self.assertRaises(KeyError):
            self.sync.issue_token("no-such-device")
        self.sync.revoke_device("phone")
        with self.assertRaises(PermissionError):
            self.sync.issue_token("phone")

    def test_an_absurd_ttl_is_refused(self):
        for ttl in (0, 59, 366 * 24 * 3600):
            with self.assertRaises(ValueError):
                self.sync.issue_token("phone", ttl_seconds=ttl)

    def test_resolving_a_conflict_also_needs_the_token(self):
        issued = self.brain.issue_device_token("p1", "phone")
        self._write(token=issued["token"])
        with self.assertRaises(SyncConflict):
            self.sync.apply("p1", "note:1", "phone", base_revision=0,
                            payload={"v": 2}, op_id="op-2", token=issued["token"])
        with self.assertRaises(PermissionError):
            self.sync.resolve("p1", "note:1", "phone", op_id="op-2",
                              resolution="client")
        resolved = self.sync.resolve("p1", "note:1", "phone", op_id="op-2",
                                     resolution="client", token=issued["token"])
        self.assertEqual(resolved.status, "resolved_client")

    def test_the_outbox_forwards_the_token(self):
        issued = self.brain.issue_device_token("p1", "phone")
        self.brain.outbox.enqueue("p1", "note:2", "phone", base_revision=0,
                                  payload={"v": 1}, op_id="outbox-1")
        blocked = self.brain.outbox.flush(self.sync, device_id="phone")
        self.assertEqual(blocked["applied"], [])
        self.assertTrue(blocked["failed"] or blocked["rejected"])
        applied = self.brain.outbox.flush(self.sync, device_id="phone",
                                          token=issued["token"])
        self.assertEqual(applied["applied"], ["outbox-1"])

    def test_token_events_reach_the_audit_chain(self):
        self.brain.issue_device_token("p1", "phone")
        self.brain.revoke_device_token("p1", "phone")
        events = [event["event_type"] for event in self.brain.store.audit_events("p1")]
        self.assertIn("device_token_issued", events)
        self.assertIn("device_token_revoked", events)
        self.assertTrue(self.brain.store.verify_audit_chain())

    def test_publishing_entities_needs_the_token_too(self):
        issued = self.brain.issue_device_token("p1", "phone")
        self.brain.store.add_task("p1", "t1", "status_report", "Look at the queue")
        with self.assertRaises(PermissionError):
            self.brain.sync_publish("p1", "phone")
        published = self.brain.sync_publish("p1", "phone",
                                            device_token=issued["token"])
        self.assertEqual(published["published"], ["task:t1"])


@unittest.skipIf(TestClient is None, "fastapi/httpx are not installed")
class DeviceTokenHttpTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("p1")
        self.brain.sync.register_device("phone", "p1")
        server.set_brain(self.brain)
        self.client = TestClient(server.app)

    def tearDown(self):
        self.temp.cleanup()

    def test_issue_then_write_with_the_header(self):
        issued = self.client.post("/sync/devices", headers=HEADERS,
                                  json={"project_id": "p1", "device_id": "phone",
                                        "issue_token": True})
        self.assertEqual(issued.status_code, 200)
        token = issued.json()["token"]
        body = {"project_id": "p1", "doc_id": "note:1", "device_id": "phone",
                "base_revision": 0, "payload": {"v": 1}, "op_id": "op-1"}
        refused = self.client.post("/sync/apply", headers=HEADERS, json=body)
        self.assertEqual(refused.status_code, 403)
        accepted = self.client.post(
            "/sync/apply", headers={**HEADERS, "X-Osiris-Device-Token": token},
            json=body)
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.json()["status"], "applied")

    def test_device_status_endpoint_reports_the_token(self):
        self.client.post("/sync/devices", headers=HEADERS,
                         json={"project_id": "p1", "device_id": "phone",
                               "issue_token": True})
        status = self.client.get("/sync/devices/phone", headers=HEADERS)
        self.assertEqual(status.status_code, 200)
        self.assertTrue(status.json()["token_active"])
        self.assertNotIn("token", {key for key in status.json() if key == "token"})


if __name__ == "__main__":
    unittest.main()
