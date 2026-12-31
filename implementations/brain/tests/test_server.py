import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover - optional dependency
    TestClient = None

from implementations.brain import server  # noqa: E402

TOKEN = "test-token"
HEADERS = {"X-Osiris-Token": TOKEN}


@unittest.skipIf(TestClient is None, "fastapi/httpx are not installed")
class ServerTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db, auth_token=TOKEN)
        server.set_brain(self.brain)
        self.client = TestClient(server.app)

    def tearDown(self):
        server.set_brain(None)
        self.temp.cleanup()

    def test_health_is_public_and_reports_configuration(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "ok")
        self.assertTrue(payload["auth_required"])

    def test_mutating_endpoints_require_the_api_token(self):
        self.assertEqual(self.client.post("/goals", json={
            "project_id": "api", "goal": "goal"}).status_code, 401)
        self.assertEqual(self.client.post(
            "/goals", json={"project_id": "api", "goal": "goal"},
            headers={"X-Osiris-Token": "wrong"}).status_code, 401)
        self.assertEqual(self.client.post(
            "/goals", json={"project_id": "api", "goal": "goal"},
            headers={"Authorization": f"Bearer {TOKEN}"}).status_code, 200)

    def test_goal_run_and_status_flow(self):
        goal = self.client.post("/goals", headers=HEADERS, json={
            "project_id": "api", "goal": "Подготовить план проекта"})
        self.assertEqual(goal.status_code, 200)
        body = goal.json()
        self.assertEqual(body["task_ids"], ["t1", "t2"])
        run = self.client.post("/run", headers=HEADERS, json={"project_id": "api"})
        self.assertEqual(run.status_code, 200)
        self.assertEqual(run.json()["completed"], 2)
        tasks = self.client.get("/tasks", headers=HEADERS,
                                params={"project_id": "api"})
        self.assertEqual(tasks.status_code, 200)
        self.assertEqual(len(tasks.json()["items"]), 2)
        status = self.client.get("/projects/api/status", headers=HEADERS)
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["tasks"]["completed"], 2)

    def test_unknown_project_and_missing_token_are_distinguished(self):
        self.assertEqual(self.client.get(
            "/tasks", headers=HEADERS,
            params={"project_id": "nope"}).status_code, 404)
        self.assertEqual(self.client.get(
            "/tasks", headers=HEADERS).status_code, 422)

    def test_approval_decision_endpoint(self):
        plan = self.brain.planner
        goal = self.client.post("/goals", headers=HEADERS, json={
            "project_id": "api", "goal": "Опубликовать отчёт"})
        self.assertEqual(goal.status_code, 200)
        pending = self.client.get("/approvals", headers=HEADERS,
                                  params={"project_id": "api"})
        self.assertEqual(pending.json()["items"], [])
        approval_id = self.brain.memory.request_approval(
            "publish_artifact", "publish", project_id="api")
        pending = self.client.get("/approvals", headers=HEADERS,
                                  params={"project_id": "api"}).json()["items"]
        self.assertEqual([item["approval_id"] for item in pending], [approval_id])
        decided = self.client.post("/approvals/decide", headers=HEADERS, json={
            "project_id": "api", "approval_id": approval_id, "approved": True,
            "decided_by": "reviewer"})
        self.assertEqual(decided.status_code, 200)
        self.assertEqual(decided.json()["status"], "approved")
        self.assertIsNotNone(plan)

    def test_pause_and_delete_memory_endpoints(self):
        self.client.post("/goals", headers=HEADERS,
                         json={"project_id": "api", "goal": "Цель"})
        paused = self.client.post("/runtime/pause", headers=HEADERS,
                                  json={"paused": True})
        self.assertTrue(paused.json()["paused"])
        self.assertEqual(self.client.post("/run", headers=HEADERS,
                                          json={"project_id": "api"}
                                          ).json()["stop_reason"], "paused")
        self.client.post("/runtime/pause", headers=HEADERS,
                         json={"paused": False})
        export = self.client.get("/export", headers=HEADERS,
                                 params={"project_id": "api"})
        self.assertEqual(export.status_code, 200)
        self.assertEqual(
            self.client.post("/memory/delete", headers=HEADERS,
                             json={"project_id": "api", "actor": "owner"}
                             ).status_code, 400)
        deleted = self.client.post("/memory/delete", headers=HEADERS,
                                   json={"project_id": "api", "actor": "owner",
                                         "confirm": True})
        self.assertEqual(deleted.status_code, 200)
        self.assertGreaterEqual(deleted.json()["deleted"]["memory"], 1)

    def test_api_closed_when_no_token_is_configured(self):
        brain = support.make_brain(self.db, auth_token="")
        server.set_brain(brain)
        self.assertEqual(self.client.post("/goals", json={
            "project_id": "api", "goal": "goal"}).status_code, 503)


if __name__ == "__main__":
    unittest.main()
