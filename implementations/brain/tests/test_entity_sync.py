"""Project entities as sync documents: publish, pull, import."""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

import support  # noqa: E402
from implementations.brain.entity_sync import (  # noqa: E402
    EntitySync,
    describe_document,
    document_id,
    split_document_id,
)
from implementations.brain.sync import SyncConflict  # noqa: E402

try:
    from fastapi.testclient import TestClient

    from implementations.brain import server
except ImportError:  # pragma: no cover - optional dependency
    TestClient = None
    server = None

TOKEN = "test-token"
HEADERS = {"X-Osiris-Token": TOKEN}


class EntitySyncTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("p1")
        self.brain.sync.register_device("phone", "p1")
        self.sync = EntitySync(self.brain.store, self.brain.memory, self.brain.sync)

    def tearDown(self):
        self.temp.cleanup()

    def _seed(self):
        self.brain.store.add_task("p1", "t1", "status_report", "Look at the queue")
        self.brain.memory.remember("a note about the queue", project_id="p1")
        self.brain.memory.record_decision("use sqlite", reason="no server",
                                          project_id="p1")
        self.brain.memory.add_requirement("p1", "The brain must stay auditable")

    def _documents(self):
        return {row["doc_id"]: row["revision"]
                for row in self.brain.sync.list_documents("p1")}

    # ------------------------------------------------------------ publish
    def test_publish_writes_one_document_per_entity(self):
        self._seed()
        result = self.sync.publish("p1", "phone")
        self.assertEqual(result["published_count"], 4)
        self.assertEqual(result["unchanged_count"], 0)
        documents = self._documents()
        self.assertIn("task:t1", documents)
        self.assertIn("decision:1", documents)
        self.assertIn("spec:1", documents)
        memory_ids = [doc for doc in documents if doc.startswith("memory:")]
        self.assertEqual(len(memory_ids), 1)
        self.assertEqual(set(documents.values()), {1})

    def test_publish_without_changes_does_not_churn_revisions(self):
        self._seed()
        first = self.sync.publish("p1", "phone")
        second = self.sync.publish("p1", "phone")
        self.assertEqual(second["published_count"], 0)
        self.assertEqual(second["unchanged_count"], first["published_count"])
        self.assertEqual(set(self._documents().values()), {1})

    def test_only_the_changed_entity_bumps_its_document(self):
        self._seed()
        self.sync.publish("p1", "phone")
        before = self._documents()
        self.brain.store.cancel_task("p1", "t1", note="stop")
        result = self.sync.publish("p1", "phone")
        self.assertEqual(result["published"], ["task:t1"])
        after = self._documents()
        self.assertEqual(after["task:t1"], before["task:t1"] + 1)
        for doc_id in before:
            if doc_id != "task:t1":
                self.assertEqual(after[doc_id], before[doc_id])

    def test_publish_requires_a_registered_device(self):
        self._seed()
        with self.assertRaises(PermissionError):
            self.sync.publish("p1", "unknown-phone")

    def test_publish_refuses_a_revoked_device(self):
        self._seed()
        self.brain.sync.revoke_device("phone")
        with self.assertRaises(PermissionError):
            self.sync.publish("p1", "phone")

    def test_documents_of_one_project_never_leak_into_another(self):
        self._seed()
        self.sync.publish("p1", "phone")
        self.brain.ensure_project("p2")
        self.brain.sync.register_device("tablet", "p2")
        self.brain.store.add_task("p2", "other", "status_report", "Another queue")
        self.sync.publish("p2", "tablet")
        p2_docs = {row["doc_id"] for row in self.brain.sync.list_documents("p2")}
        self.assertEqual(p2_docs, {"task:other"})
        pulled = self.sync.pull("p2")
        self.assertEqual([doc["doc_id"] for doc in pulled["documents"]], ["task:other"])

    # --------------------------------------------------------------- pull
    def test_pull_returns_payloads_and_revisions(self):
        self._seed()
        self.sync.publish("p1", "phone")
        pulled = self.sync.pull("p1", doc_ids=["task:t1"])
        self.assertEqual(pulled["count"], 1)
        document = pulled["documents"][0]
        self.assertEqual(document["doc_id"], "task:t1")
        self.assertEqual(document["revision"], 1)
        self.assertEqual(document["payload"]["title"], "Look at the queue")
        self.assertEqual(document["payload"]["status"], "queued")

    def test_published_memory_carries_no_credentials(self):
        self.brain.memory.remember(
            "deploy key AKIAIOSFODNN7EXAMPLE must never travel", project_id="p1")
        self.sync.publish("p1", "phone")
        payload = json.dumps(self.sync.pull("p1")["documents"])
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", payload)

    # ------------------------------------------------------------- status
    def test_status_separates_missing_and_stale_documents(self):
        self._seed()
        self.sync.publish("p1", "phone")
        self.assertTrue(self.sync.status("p1")["in_sync"])
        self.brain.memory.remember("a brand new note", project_id="p1")
        self.brain.store.cancel_task("p1", "t1", note="stop")
        status = self.sync.status("p1")
        self.assertFalse(status["in_sync"])
        self.assertEqual(status["stale"], ["task:t1"])
        self.assertEqual(len(status["missing"]), 1)
        self.assertTrue(status["missing"][0].startswith("memory:"))

    # ------------------------------------------------------------- import
    def test_import_creates_the_task_once(self):
        document = {"kind": "analysis", "title": "from the phone",
                    "status": "queued", "priority": 2, "payload": {"q": "why"}}
        first = self.sync.import_document("p1", "task:phone-1", "phone",
                                          base_revision=0, op_id="op-1",
                                          payload=document)
        self.assertTrue(first["created"])
        self.assertEqual(first["task"]["task_id"], "phone-1")
        self.assertEqual(first["task"]["priority"], 2)
        self.assertEqual(first["sync"]["revision"], 1)
        status = self.sync.status("p1")
        self.assertNotIn("task:phone-1", status["stale"])
        second = self.sync.import_document("p1", "task:phone-1", "phone",
                                           base_revision=1, op_id="op-2",
                                           payload=document)
        self.assertFalse(second["created"])
        self.assertEqual(second["sync"]["revision"], 2)
        self.assertEqual(len(self.brain.store.list_tasks("p1")), 1)

    def test_import_refuses_a_stale_base(self):
        document = {"kind": "analysis", "title": "from the phone"}
        self.sync.import_document("p1", "task:phone-1", "phone",
                                  base_revision=0, op_id="op-1", payload=document)
        with self.assertRaises(SyncConflict) as caught:
            self.sync.import_document("p1", "task:phone-1", "phone",
                                      base_revision=0, op_id="op-2",
                                      payload={"kind": "analysis", "title": "again"})
        self.assertEqual(caught.exception.server_revision, 1)
        self.assertEqual(len(self.brain.store.list_tasks("p1")), 1)

    def test_import_refuses_entities_the_client_does_not_own(self):
        self.brain.memory.remember("server side note", project_id="p1")
        with self.assertRaises(ValueError) as caught:
            self.sync.import_document("p1", "memory:1", "phone",
                                      base_revision=0, op_id="op-1")
        self.assertIn("their own API", str(caught.exception))

    def test_import_refuses_execution_state(self):
        with self.assertRaises(ValueError) as caught:
            self.sync.import_document(
                "p1", "task:phone-2", "phone", base_revision=0, op_id="op-1",
                payload={"kind": "analysis", "title": "done already",
                         "status": "completed"})
        self.assertIn("queued", str(caught.exception))
        self.assertEqual(self.brain.store.list_tasks("p1"), [])

    def test_import_refuses_a_broken_document(self):
        with self.assertRaises(ValueError):
            self.sync.import_document("p1", "task:phone-3", "phone",
                                      base_revision=0, op_id="op-1",
                                      payload={"kind": "analysis"})
        with self.assertRaises(ValueError):
            self.sync.import_document("p1", "task:phone-3", "phone",
                                      base_revision=0, op_id="op-1",
                                      payload={"kind": "analysis", "title": "x",
                                               "max_attempts": 99})
        self.assertEqual(self.brain.store.list_tasks("p1"), [])

    def test_import_of_an_unknown_document_without_a_payload_is_refused(self):
        with self.assertRaises(KeyError):
            self.sync.import_document("p1", "task:missing", "phone",
                                      base_revision=0, op_id="op-1")

    # ------------------------------------------------------ id helpers
    def test_document_ids_round_trip_and_reject_unknown_kinds(self):
        self.assertEqual(split_document_id(document_id("task", "t1")), ("task", "t1"))
        for broken in ("tasks:t1", "t1", "task:", ""):
            with self.assertRaises(ValueError):
                split_document_id(broken)
        with self.assertRaises(ValueError):
            document_id("widget", 1)
        summary = describe_document("task:t1", {"title": "Look", "status": "queued"})
        self.assertEqual(summary["id"], "t1")
        self.assertEqual(summary["status"], "queued")


@unittest.skipIf(TestClient is None, "fastapi/httpx are not installed")
class EntitySyncHttpTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("p1")
        self.brain.sync.register_device("phone", "p1")
        self.brain.store.add_task("p1", "t1", "status_report", "Look at the queue")
        server.set_brain(self.brain)
        self.client = TestClient(server.app)

    def tearDown(self):
        self.temp.cleanup()

    def test_publish_then_pull_over_http(self):
        published = self.client.post("/sync/publish", headers=HEADERS,
                                     json={"project_id": "p1", "device_id": "phone"})
        self.assertEqual(published.status_code, 200)
        self.assertEqual(published.json()["published"], ["task:t1"])
        pulled = self.client.get("/sync/entities", headers=HEADERS,
                                 params={"project_id": "p1"})
        self.assertEqual(pulled.status_code, 200)
        self.assertEqual(pulled.json()["documents"][0]["payload"]["title"],
                         "Look at the queue")
        status = self.client.get("/sync/entities/status", headers=HEADERS,
                                 params={"project_id": "p1"})
        self.assertTrue(status.json()["in_sync"])

    def test_import_over_http_creates_a_task_and_reports_conflicts(self):
        body = {"project_id": "p1", "doc_id": "task:phone-1", "device_id": "phone",
                "base_revision": 0, "op_id": "op-1",
                "payload": {"kind": "analysis", "title": "from the phone"}}
        created = self.client.post("/sync/import", headers=HEADERS, json=body)
        self.assertEqual(created.status_code, 200)
        self.assertTrue(created.json()["created"])
        stale = self.client.post("/sync/import", headers=HEADERS,
                                 json={**body, "op_id": "op-2"})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["detail"]["server_revision"], 1)

    def test_entity_routes_require_a_token(self):
        for method, path in (("post", "/sync/publish"),
                             ("get", "/sync/entities"),
                             ("get", "/sync/entities/status"),
                             ("post", "/sync/import")):
            response = getattr(self.client, method)(path)
            self.assertIn(response.status_code, (401, 403, 422),
                          f"{method} {path} answered {response.status_code}")


if __name__ == "__main__":
    unittest.main()
