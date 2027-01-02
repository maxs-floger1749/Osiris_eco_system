"""Every project-scoped read over HTTP must ignore another project's rows.

The store filters by project id everywhere, but a new endpoint can forget that
filter and nothing notices. This sweep seeds one project with one row of each
kind and asks a second project for it.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402

try:
    from fastapi.testclient import TestClient

    from implementations.brain import server
except ImportError:  # pragma: no cover - optional dependency
    # Importing the server module needs fastapi itself, not just TestClient, so
    # both are optional here: without them this module skips instead of erroring,
    # which keeps the suite runnable on stdlib-only targets such as Termux.
    TestClient = None
    server = None

TOKEN = "test-token"
HEADERS = {"X-Osiris-Token": TOKEN}


@unittest.skipIf(TestClient is None, "fastapi/httpx are not installed")
class ProjectIsolationTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db, auth_token=TOKEN)
        server.set_brain(self.brain)
        self.client = TestClient(server.app)
        self.brain.ensure_project("alpha", "Alpha")
        self.brain.ensure_project("beta", "Beta")
        self._seed_alpha()

    def tearDown(self):
        server.set_brain(None)
        self.temp.cleanup()

    def _seed_alpha(self):
        brain = self.brain
        brain.store.add_task("alpha", "alpha-task", "status_report",
                             "Альфа секрет", {"goal": "приватная цель альфы"})
        brain.memory.remember("приватная заметка альфы", kind="observation",
                              project_id="alpha")
        brain.memory.record_decision("alpha", "Выбрали SQLite",
                                     "так проще", "Postgres отклонён")
        brain.add_spec("alpha", "requirement", "Только stdlib",
                       "приватное требование альфы")
        brain.add_claim("alpha", "Альфа утверждает: 2 + 2 = 4", kind="fact")
        alpha_source = brain.research_source(
            "alpha", "https://alpha.test/arm", title="Альфа источник",
            content="Приватный источник альфы: рука достаёт 40 см.")
        alpha_brief = brain.create_research_brief("alpha", "Приватный вопрос альфы")
        brain.add_research_finding(
            "alpha", alpha_brief["brief_id"], "Рука достаёт 40 см.",
            kind="sourced", quote="рука достаёт 40 см",
            cite=[alpha_source["source_id"]])
        self.alpha_brief = alpha_brief["brief_id"]
        alpha_run = brain.run_simulation("alpha", "schedule", {
            "tasks": [{"id": "alpha-only", "hours": 3}]})
        self.alpha_run = alpha_run["run_id"]
        alpha_scenario = brain.run_scenario("alpha", {
            "name": "alpha-only",
            "steps": [{"id": "a", "adapter": "units",
                       "parameters": {"expression": "1 m + 1 m", "value": "2 m"}}],
            "expect": [{"step": "a", "output": "value", "equals": 2.0}]})
        self.alpha_scenario = alpha_scenario["scenario_run_id"]
        alpha_proposal = brain.propose_change(
            "alpha", "self_modification", "Alpha only", "Alpha private reason",
            ["implementations/brain/report.py"], requested_by="agent-alpha")
        self.alpha_proposal = alpha_proposal["proposal_id"]
        alpha_draft = brain.draft_spec("alpha", "Alpha requirement. Не более 5 кг.")
        self.alpha_draft = alpha_draft["draft_id"]
        self.alpha_source = alpha_source["source_id"]
        self.alpha_approval = brain.request_gated_action(
            "alpha", "deploy", {"target": "alpha-only"})["approval_id"]
        brain.sync.register_device("laptop", "alpha")
        brain.sync.apply("alpha", "doc-1", "laptop", base_revision=0,
                         payload={"secret": "alpha"}, op_id="op-alpha-1")
        brain.store.log_event("alpha", "alpha_private_event", {"note": "alpha"})

    def _get(self, path: str, **params):
        params.setdefault("project_id", "beta")
        response = self.client.get(path, headers=HEADERS, params=params)
        self.assertEqual(response.status_code, 200, f"{path}: {response.text}")
        return response.json()

    def test_beta_sees_no_alpha_tasks(self):
        self.assertEqual(self._get("/tasks")["items"], [])
        status = self.client.get("/projects/beta/status", headers=HEADERS)
        self.assertEqual(status.json()["tasks"]["completed"], 0)
        self.assertEqual(status.json()["tasks"]["queued"], 0)

    def test_beta_sees_no_alpha_memory_decisions_or_specs(self):
        self.assertEqual(self._get("/memory")["items"], [])
        self.assertEqual(self._get("/spec")["items"], [])
        self.assertEqual(self.brain.memory.list_decisions("beta"), [])
        self.assertEqual(self.brain.memory.recall(project_id="beta"), [])

    def test_beta_sees_no_alpha_approvals_claims_or_sync(self):
        self.assertEqual(self._get("/approvals")["items"], [])
        self.assertEqual(self._get("/claims")["items"], [])
        self.assertEqual(self._get("/sync/documents")["documents"], [])

    def test_beta_sees_no_alpha_research(self):
        self.assertEqual(self._get("/research/sources")["items"], [])
        self.assertEqual(self._get("/research/briefs")["items"], [])
        for path in (f"/research/briefs/{self.alpha_brief}",
                     f"/research/briefs/{self.alpha_brief}/report"):
            response = self.client.get(path, headers=HEADERS,
                                       params={"project_id": "beta"})
            self.assertEqual(response.status_code, 404, f"{path}: {response.text}")
        refused = self.client.post(
            "/research/findings", headers=HEADERS,
            json={"project_id": "beta", "brief_id": self.alpha_brief,
                  "statement": "Чужой вывод", "kind": "hypothesis",
                  "basis": "потому что"})
        self.assertEqual(refused.status_code, 404, refused.text)

    def test_beta_sees_no_alpha_simulation_runs(self):
        self.assertEqual(self._get("/simulations")["items"], [])
        replay = self.client.post(
            f"/simulations/{self.alpha_run}/replay", headers=HEADERS,
            json={"project_id": "beta", "adapter": "schedule", "parameters": {}})
        self.assertEqual(replay.status_code, 404, replay.text)

    def test_beta_sees_no_alpha_scenario_runs(self):
        self.assertEqual(self._get("/scenarios")["items"], [])
        replay = self.client.post(
            f"/scenarios/{self.alpha_scenario}/replay", headers=HEADERS,
            json={"project_id": "beta", "scenario": {}})
        self.assertEqual(replay.status_code, 404, replay.text)

    def test_beta_sees_no_alpha_proposals(self):
        self.assertEqual(self._get("/proposals")["items"], [])
        response = self.client.get(f"/proposals/{self.alpha_proposal}",
                                   headers=HEADERS, params={"project_id": "beta"})
        self.assertEqual(response.status_code, 404, response.text)
        refused = self.client.post(
            f"/proposals/{self.alpha_proposal}/accept", headers=HEADERS,
            json={"project_id": "beta", "by": "owner"})
        self.assertEqual(refused.status_code, 404, refused.text)

    def test_beta_cannot_read_an_alpha_notebook(self):
        created = self.client.post("/notebooks", headers=HEADERS, json={
            "project_id": "alpha", "title": "Момент",
            "steps": [{"name": "mass", "expression": "2 kg"}]})
        self.assertEqual(created.status_code, 200, created.text)
        stolen = self.client.get("/notebooks/Момент", headers=HEADERS,
                                 params={"project_id": "beta"})
        self.assertEqual(stolen.status_code, 404, stolen.text)
        self.assertEqual(self._get("/notebooks")["notebooks"], [])

    def test_beta_cannot_answer_an_alpha_question(self):
        asked = self.client.post("/dialogue/questions", headers=HEADERS, json={
            "project_id": "alpha", "question": "Какой привод?",
            "options": [{"key": "a", "title": "A"}, {"key": "b", "title": "B"}]})
        self.assertEqual(asked.status_code, 200, asked.text)
        question_id = asked.json()["id"]
        stolen = self.client.post(f"/dialogue/questions/{question_id}/answer",
                                  headers=HEADERS, json={
                                      "project_id": "beta", "answer": "чужой",
                                      "chosen": "a"})
        self.assertEqual(stolen.status_code, 404, stolen.text)
        self.assertEqual(self._get("/dialogue")["questions"], [])

    def test_beta_deliverable_does_not_contain_alpha(self):
        alpha_doc = self._get("/deliverable", project_id="alpha")
        self.assertIn("alpha", alpha_doc["markdown"])
        beta_doc = self.client.get("/deliverable", headers=HEADERS,
                                   params={"project_id": "beta"}).json()
        self.assertNotIn("alpha", beta_doc["markdown"])
        self.assertNotEqual(alpha_doc["sha256"], beta_doc["sha256"])

    def test_beta_sees_no_alpha_spec_drafts(self):
        self.assertEqual(self._get("/spec/drafts")["items"], [])
        response = self.client.get(f"/spec/drafts/{self.alpha_draft}",
                                   headers=HEADERS, params={"project_id": "beta"})
        self.assertEqual(response.status_code, 404, response.text)
        applied = self.client.post(f"/spec/drafts/{self.alpha_draft}/apply",
                                   headers=HEADERS,
                                   json={"project_id": "beta"})
        self.assertEqual(applied.status_code, 404, applied.text)

    def test_beta_events_exclude_alpha_events(self):
        response = self.client.get("/events", headers=HEADERS,
                                   params={"project_id": "beta", "limit": 100})
        self.assertEqual(response.status_code, 200, response.text)
        frames = [json.loads(line[len("data: "):])
                  for line in response.text.splitlines()
                  if line.startswith("data: ")]
        self.assertEqual([frame for frame in frames
                          if frame.get("project_id") == "alpha"], [])
        self.assertTrue(all(frame.get("project_id") == "beta"
                            for frame in frames), frames)

    def test_beta_metrics_do_not_count_alpha_work(self):
        metrics = self._get("/metrics")
        self.assertEqual(set(metrics["tasks"].values()), {0}, metrics["tasks"])
        self.assertEqual(metrics["memory"]["memory"], 0, metrics["memory"])

    def test_alpha_approval_cannot_be_decided_from_beta(self):
        response = self.client.post("/approvals/decide", headers=HEADERS, json={
            "project_id": "beta", "approval_id": self.alpha_approval,
            "approved": True, "decided_by": "intruder"})
        self.assertIn(response.status_code, {403, 404, 409}, response.text)
        approval = self.brain.store.get_approval("alpha", self.alpha_approval)
        self.assertEqual(approval["status"], "pending")

    def test_alpha_task_cannot_be_cancelled_from_beta(self):
        response = self.client.post("/tasks/cancel", headers=HEADERS, json={
            "project_id": "beta", "task_id": "alpha-task"})
        self.assertIn(response.status_code, {403, 404, 409}, response.text)
        task = self.brain.store.get_task("alpha", "alpha-task")
        self.assertEqual(task["status"], "queued")

    def test_unknown_project_is_refused_rather_than_empty(self):
        for path in ("/tasks", "/claims", "/sync/documents"):
            response = self.client.get(path, headers=HEADERS,
                                       params={"project_id": "ghost"})
            self.assertEqual(response.status_code, 404, f"{path}: {response.text}")


if __name__ == "__main__":
    unittest.main()
