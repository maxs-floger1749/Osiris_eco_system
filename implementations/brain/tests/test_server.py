import dataclasses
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

    def test_healthz_reports_every_project(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        response = self.client.get("/healthz", headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["ok"], body)
        self.assertIn("api", body["projects"])

    def test_the_alerts_endpoint_reports_the_fleet(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        response = self.client.get("/alerts", headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertTrue(body["ok"], body["alerts"])
        self.assertEqual(body["alerts"], [])
        self.assertIn("oldest_queued_seconds", body["thresholds"])

    def test_the_prometheus_endpoint_serves_text(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        response = self.client.get("/metrics.prom", headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("text/plain", response.headers["content-type"])
        self.assertIn("osiris_brain_up 1", response.text)
        self.assertIn('project="api"', response.text)

    def test_a_read_only_token_can_read_but_not_write(self):
        self.brain.config = dataclasses.replace(
            self.brain.config, readonly_tokens=("read-token",))
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        reader = {"X-Osiris-Token": "read-token"}
        self.assertEqual(self.client.get("/projects/api/status",
                                         headers=reader).status_code, 200)
        self.assertEqual(self.client.get("/health", headers=reader).status_code, 200)
        refused = self.client.post("/projects", headers=reader,
                                   json={"project_id": "nope", "name": "Nope"})
        self.assertEqual(refused.status_code, 403)
        self.assertIn("read-only", refused.json()["detail"])
        self.assertEqual(self.client.post("/goals", headers=reader,
                                          json={"project_id": "api",
                                                "goal": "Сделать отчёт"}).status_code,
                         403)
        self.assertEqual(self.client.delete("/tools/anything",
                                            headers=reader).status_code, 403)
        # The admin token keeps writing; the read-only role did not widen.
        self.assertEqual(self.client.post("/projects", headers=HEADERS,
                                          json={"project_id": "nope",
                                                "name": "Nope"}).status_code, 200)

    def test_an_unknown_token_is_still_rejected(self):
        self.brain.config = dataclasses.replace(
            self.brain.config, readonly_tokens=("read-token",))
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        self.assertEqual(self.client.get("/projects/api/status",
                                         headers={"X-Osiris-Token":
                                                  "guess"}).status_code, 401)

    def test_the_api_throttles_a_bursty_client(self):
        self.brain.config = dataclasses.replace(
            self.brain.config, rate_limit_per_minute=60, rate_limit_burst=2)
        statuses = [self.client.post("/projects", headers=HEADERS,
                                     json={"project_id": f"burst-{index}",
                                           "name": "Burst"}).status_code
                    for index in range(4)]
        self.assertEqual(statuses[:2], [200, 200], statuses)
        self.assertEqual(statuses[2:], [429, 429], statuses)
        blocked = self.client.post("/projects", headers=HEADERS,
                                   json={"project_id": "later", "name": "Later"})
        self.assertEqual(blocked.status_code, 429)
        self.assertIn("Retry-After", blocked.headers)
        self.assertGreaterEqual(int(blocked.headers["Retry-After"]), 1)

    def test_health_checks_are_not_throttled(self):
        self.brain.config = dataclasses.replace(
            self.brain.config, rate_limit_per_minute=60, rate_limit_burst=1)
        for _ in range(5):
            self.assertEqual(self.client.get("/health", headers=HEADERS).status_code,
                             200)
            self.assertEqual(self.client.get("/healthz", headers=HEADERS).status_code,
                             200)
            self.assertEqual(self.client.get("/metrics.prom",
                                             headers=HEADERS).status_code, 200)

    def test_one_client_cannot_spend_anothers_allowance(self):
        self.brain.config = dataclasses.replace(
            self.brain.config, rate_limit_per_minute=60, rate_limit_burst=1)
        self.assertEqual(self.client.post("/projects", headers=HEADERS,
                                          json={"project_id": "one",
                                                "name": "One"}).status_code, 200)
        self.assertEqual(self.client.post("/projects", headers=HEADERS,
                                          json={"project_id": "two",
                                                "name": "Two"}).status_code, 429)
        # A request without a token has its own bucket, so it reaches the auth
        # layer and is refused for the right reason (401, not 429).
        anonymous = self.client.post("/projects", json={"project_id": "two",
                                                       "name": "Two"})
        self.assertEqual(anonymous.status_code, 401)

    def test_audit_endpoint_replays_a_project(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        self.client.post("/goals", headers=HEADERS,
                         json={"project_id": "api", "goal": "Отчёт о состоянии"})
        self.client.post("/run", headers=HEADERS, json={"project_id": "api"})
        audit = self.client.get("/projects/api/audit", headers=HEADERS)
        self.assertEqual(audit.status_code, 200, audit.text)
        body = audit.json()
        self.assertTrue(body["ok"], body)
        self.assertTrue(body["audit_chain_ok"])
        self.assertGreaterEqual(body["tasks_replayed"], 1)

    def test_audit_endpoint_requires_a_known_project(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        missing = self.client.get("/projects/other/audit", headers=HEADERS)
        self.assertEqual(missing.status_code, 404, missing.text)
        anonymous = self.client.get("/projects/api/audit")
        self.assertEqual(anonymous.status_code, 401, anonymous.text)

    def test_calculate_endpoint_evaluates_units(self):
        ok = self.client.post("/calculate", json={"expression": "10 kg * 9.81 m/s^2"})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertAlmostEqual(ok.json()["value"], 98.1)
        self.assertEqual(ok.json()["unit"], "N")

        converted = self.client.post("/calculate",
                                     json={"expression": "1 h", "to": "min"})
        self.assertEqual(converted.json()["value"], 60.0)

        bad = self.client.post("/calculate", json={"expression": "3 m + 2 s"})
        self.assertEqual(bad.status_code, 400)

        empty = self.client.post("/calculate", json={"expression": ""})
        self.assertEqual(empty.status_code, 422)

    def test_decision_endpoints_track_supersession(self):
        first = self.client.post("/decisions", headers=HEADERS, json={
            "project_id": "api", "decision": "Use a CDN",
            "alternatives": "self-host", "rationale": "fastest to ship"})
        self.assertEqual(first.status_code, 200, first.text)
        first_id = first.json()["decision_id"]

        second = self.client.post("/decisions", headers=HEADERS, json={
            "project_id": "api", "decision": "Self-host the worker",
            "supersedes": first_id})
        self.assertEqual(second.status_code, 200, second.text)
        second_id = second.json()["decision_id"]

        full = self.client.get("/projects/api/decisions", headers=HEADERS)
        self.assertEqual(full.status_code, 200, full.text)
        body = full.json()
        self.assertEqual([item["id"] for item in body["items"]], [second_id, first_id])
        self.assertEqual(body["standing"], 1)

        standing = self.client.get("/projects/api/decisions", headers=HEADERS,
                                   params={"standing_only": True})
        self.assertEqual([item["id"] for item in standing.json()["items"]], [second_id])

        # A second supersede of the same decision is a conflict, not a silent edit.
        again = self.client.post("/decisions", headers=HEADERS, json={
            "project_id": "api", "decision": "Back to the CDN", "supersedes": first_id})
        self.assertGreaterEqual(again.status_code, 400)
        self.assertLess(again.status_code, 500)

        unknown = self.client.get("/projects/nope/decisions", headers=HEADERS)
        self.assertEqual(unknown.status_code, 404)

        anonymous = self.client.get("/projects/api/decisions")
        self.assertEqual(anonymous.status_code, 401)

    def test_spec_endpoints_roundtrip(self):
        created = self.client.post("/spec", headers=HEADERS, json={
            "project_id": "api", "kind": "requirement", "title": "Работать офлайн"})
        self.assertEqual(created.status_code, 200, created.text)
        record_id = created.json()["record_id"]
        self.client.post("/spec", headers=HEADERS, json={
            "project_id": "api", "kind": "constraint", "title": "Только stdlib"})

        listed = self.client.get("/spec", headers=HEADERS,
                                 params={"project_id": "api", "kind": "requirement"})
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(len(listed.json()["items"]), 1)

        updated = self.client.post("/spec/status", headers=HEADERS, json={
            "project_id": "api", "record_id": record_id, "status": "met"})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["status"], "met")

        bad = self.client.post("/spec", headers=HEADERS, json={
            "project_id": "api", "kind": "wish", "title": "x"})
        self.assertEqual(bad.status_code, 422)
        missing = self.client.get("/spec", headers=HEADERS,
                                  params={"project_id": "ghost"})
        self.assertEqual(missing.status_code, 404)

    def test_metrics_endpoint_reports_runtime_state(self):
        self.client.post("/goals", headers=HEADERS,
                         json={"project_id": "api", "goal": "План", "use_model": False})
        self.client.post("/run", headers=HEADERS, json={"project_id": "api"})
        response = self.client.get("/metrics", headers=HEADERS,
                                   params={"project_id": "api"})
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["tasks"]["completed"], 2)
        self.assertTrue(payload["audit_chain_valid"])
        self.assertIn("python", payload["sandbox_allowlist"])
        self.assertEqual(self.client.get("/metrics", headers=HEADERS,
                                         params={"project_id": "ghost"}).status_code, 404)

    def test_goal_idempotency_key_is_honoured_over_http(self):
        body = {"project_id": "api", "goal": "План", "use_model": False,
                "idempotency_key": "http-1"}
        first = self.client.post("/goals", headers=HEADERS, json=body)
        self.assertEqual(first.status_code, 200, first.text)
        second = self.client.post("/goals", headers=HEADERS, json=body)
        self.assertTrue(second.json()["duplicate"])
        self.assertEqual(second.json()["task_ids"], first.json()["task_ids"])
        tasks = self.client.get("/tasks", headers=HEADERS,
                                params={"project_id": "api"}).json()["items"]
        self.assertEqual(len(tasks), 2)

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

    def test_a_run_time_limit_is_validated_and_forwarded(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        for bad in (0, -5, 90000):
            refused = self.client.post("/run", headers=HEADERS,
                                       json={"project_id": "api",
                                             "max_seconds": bad})
            self.assertEqual(refused.status_code, 422, (bad, refused.text))
        accepted = self.client.post("/run", headers=HEADERS,
                                    json={"project_id": "api",
                                          "max_seconds": 30})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertIn("stop_reason", accepted.json())

    def test_a_research_brief_is_built_and_rendered_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        source = self.client.post("/research/sources", headers=HEADERS, json={
            "project_id": "api", "url": "https://example.org/arm",
            "title": "Arm", "text": "Prototype arm: reach 40 cm."})
        self.assertEqual(source.status_code, 200, source.text)
        source_id = source.json()["source_id"]

        brief = self.client.post("/research/briefs", headers=HEADERS, json={
            "project_id": "api", "question": "What does the arm reach?"})
        self.assertEqual(brief.status_code, 200, brief.text)
        brief_id = brief.json()["brief_id"]

        finding = self.client.post("/research/findings", headers=HEADERS, json={
            "project_id": "api", "brief_id": brief_id,
            "statement": "The arm reaches 40 cm.", "kind": "sourced",
            "quote": "reach 40 cm", "cite": [source_id]})
        self.assertEqual(finding.status_code, 200, finding.text)
        self.assertEqual(finding.json()["confidence"], 0.7)

        refused = self.client.post("/research/findings", headers=HEADERS, json={
            "project_id": "api", "brief_id": brief_id,
            "statement": "The arm reaches 90 cm.", "kind": "sourced",
            "quote": "reach 90 cm", "cite": [source_id]})
        self.assertEqual(refused.status_code, 400, refused.text)
        self.assertIn("does not appear", refused.json()["detail"])

        body = self.client.get(f"/research/briefs/{brief_id}", headers=HEADERS,
                               params={"project_id": "api"})
        self.assertEqual(body.status_code, 200, body.text)
        self.assertEqual(body.json()["counts"]["sourced"], 1)
        report = self.client.get(f"/research/briefs/{brief_id}/report",
                                 headers=HEADERS, params={"project_id": "api"})
        self.assertEqual(report.status_code, 200, report.text)
        self.assertIn("> reach 40 cm", report.json()["markdown"])
        missing = self.client.get("/research/briefs/rb-000000000000",
                                  headers=HEADERS, params={"project_id": "api"})
        self.assertEqual(missing.status_code, 404, missing.text)

    def test_a_simulation_run_is_recorded_and_replayed_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        adapters = self.client.get("/simulations/adapters", headers=HEADERS)
        self.assertEqual(adapters.status_code, 200, adapters.text)
        self.assertIn("schedule",
                      [item["name"] for item in adapters.json()["items"]])

        run = self.client.post("/simulations", headers=HEADERS, json={
            "project_id": "api", "adapter": "schedule",
            "parameters": {"tasks": [{"id": "a", "hours": 2},
                                     {"id": "b", "hours": 3, "depends_on": ["a"]}]}})
        self.assertEqual(run.status_code, 200, run.text)
        body = run.json()
        self.assertEqual(body["outputs"]["critical_path_hours"], 5.0)
        self.assertIn("not the world", body["notice"])

        replay = self.client.post(f"/simulations/{body['run_id']}/replay",
                                  headers=HEADERS,
                                  json={"project_id": "api", "adapter": "schedule",
                                        "parameters": {}})
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertTrue(replay.json()["matches"])

        refused = self.client.post("/simulations", headers=HEADERS, json={
            "project_id": "api", "adapter": "schedule",
            "parameters": {"tasks": [{"id": "a", "hours": 1,
                                      "depends_on": ["a"]}]}})
        self.assertEqual(refused.status_code, 400, refused.text)
        listed = self.client.get("/simulations", headers=HEADERS,
                                 params={"project_id": "api"})
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["summary"]["runs"], 1)

    def test_a_scenario_runs_and_replays_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        definition = {
            "name": "http-demo",
            "steps": [{"id": "reach", "adapter": "units",
                       "parameters": {"expression": "40 cm + 5 cm", "value": "45 cm"}}],
            "expect": [{"step": "reach", "output": "value", "close_to": 0.45}],
        }
        run = self.client.post("/scenarios", headers=HEADERS,
                               json={"project_id": "api", "scenario": definition})
        self.assertEqual(run.status_code, 200, run.text)
        body = run.json()
        self.assertTrue(body["ok"], body["checks"])
        replay = self.client.post(f"/scenarios/{body['scenario_run_id']}/replay",
                                  headers=HEADERS,
                                  json={"project_id": "api", "scenario": {}})
        self.assertEqual(replay.status_code, 200, replay.text)
        self.assertTrue(replay.json()["matches"])
        broken = dict(definition, name="broken", steps=[])
        refused = self.client.post("/scenarios", headers=HEADERS,
                                   json={"project_id": "api", "scenario": broken})
        self.assertEqual(refused.status_code, 400, refused.text)
        listed = self.client.get("/scenarios", headers=HEADERS,
                                 params={"project_id": "api"})
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertGreaterEqual(len(listed.json()["items"]), 2)

    def test_a_proposal_is_reviewed_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        run = self.client.post("/scenarios", headers=HEADERS, json={
            "project_id": "api",
            "scenario": {"name": "evidence",
                         "steps": [{"id": "a", "adapter": "units",
                                    "parameters": {"expression": "1 m",
                                                   "value": "1 m"}}],
                         "expect": [{"step": "a", "output": "value",
                                     "equals": 1.0}]}})
        self.assertEqual(run.status_code, 200, run.text)
        scenario_id = run.json()["scenario_run_id"]

        created = self.client.post("/proposals", headers=HEADERS, json={
            "project_id": "api", "kind": "self_modification",
            "title": "Guard rails", "rationale": "Tighten it",
            "files": ["implementations/brain/guard.py"],
            "requested_by": "agent-1"})
        self.assertEqual(created.status_code, 200, created.text)
        proposal = created.json()
        self.assertEqual(proposal["risk"], "critical")
        self.assertEqual(proposal["approval"]["required_approvals"], 2)

        simulated = self.client.post(f"/proposals/{proposal['proposal_id']}/simulate",
                                     headers=HEADERS,
                                     json={"project_id": "api", "by": "agent-1",
                                           "scenario_run_id": scenario_id})
        self.assertEqual(simulated.status_code, 200, simulated.text)
        self.assertEqual(simulated.json()["status"], "simulated")

        refused = self.client.post(f"/proposals/{proposal['proposal_id']}/accept",
                                   headers=HEADERS,
                                   json={"project_id": "api", "by": "owner"})
        self.assertEqual(refused.status_code, 400, refused.text)

        rejected = self.client.post(f"/proposals/{proposal['proposal_id']}/reject",
                                    headers=HEADERS,
                                    json={"project_id": "api", "by": "owner",
                                          "reason": "Too risky for now"})
        self.assertEqual(rejected.status_code, 200, rejected.text)
        self.assertEqual(rejected.json()["status"], "rejected")
        listed = self.client.get("/proposals", headers=HEADERS,
                                 params={"project_id": "api"})
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(listed.json()["summary"]["proposals"], 1)
        self.assertFalse(listed.json()["summary"]["applies_changes"])

    def test_a_specification_is_drafted_edited_applied_and_evaluated_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "api", "name": "Api"})
        drafted = self.client.post("/spec/drafts", headers=HEADERS, json={
            "project_id": "api",
            "goal": "Собрать узел. Не превышать бюджет 1000 рублей."})
        self.assertEqual(drafted.status_code, 200, drafted.text)
        draft = drafted.json()
        self.assertEqual(len(draft["items"]), 3)

        edited = self.client.patch(f"/spec/drafts/{draft['draft_id']}",
                                   headers=HEADERS,
                                   json={"project_id": "api",
                                         "update": {"r1": {"title": "Собрать узел A"}},
                                         "add": [{"key": "q1", "kind": "milestone",
                                                  "title": "Собрать узел B"}]})
        self.assertEqual(edited.status_code, 200, edited.text)
        self.assertEqual(edited.json()["items"][0]["title"], "Собрать узел A")

        applied = self.client.post(f"/spec/drafts/{draft['draft_id']}/apply",
                                   headers=HEADERS, json={"project_id": "api"})
        self.assertEqual(applied.status_code, 200, applied.text)
        criterion = applied.json()["spec_ids"]["a1"]

        coverage = self.client.get("/spec/coverage", headers=HEADERS,
                                   params={"project_id": "api"})
        self.assertEqual(coverage.status_code, 200, coverage.text)
        self.assertEqual(coverage.json()["pending"], 1)

        refused = self.client.post(f"/spec/criteria/{criterion}/evaluate",
                                   headers=HEADERS,
                                   json={"project_id": "api",
                                         "evidence": {"kind": "wish", "id": 1}})
        self.assertEqual(refused.status_code, 400, refused.text)

        unknown = self.client.post(f"/spec/criteria/{criterion}/evaluate",
                                   headers=HEADERS,
                                   json={"project_id": "api",
                                         "evidence": {"kind": "task",
                                                      "id": "ghost"}})
        self.assertEqual(unknown.status_code, 400, unknown.text)
        unauthenticated = self.client.get("/spec/coverage",
                                          params={"project_id": "api"})
        self.assertEqual(unauthenticated.status_code, 401)

    def test_an_analyst_brief_separates_evidence_from_hypothesis(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "robot", "name": "Robot"})
        brain = server.get_brain()
        source = brain.research_source(
            "robot", "https://example.org/arm", title="Arm",
            content="The prototype arm reaches 40 cm and lifts 500 g.")
        brief = brain.create_research_brief("robot", "What does it reach?")
        brain.add_research_finding(
            "robot", brief["brief_id"], "It reaches 40 cm.", kind="sourced",
            quote="reaches 40 cm", cite=[source["source_id"]])
        brain.add_research_finding(
            "robot", brief["brief_id"], "It may reach further.", kind="hypothesis",
            basis="a longer link would extend it")

        response = self.client.get(
            f"/research/briefs/{brief['brief_id']}/analyst", headers=HEADERS,
            params={"project_id": "robot"})
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual([item["statement"] for item in payload["bottom_line"]],
                         ["It reaches 40 cm."])
        self.assertEqual([item["kind"] for item in payload["not_evidence"]],
                         ["hypothesis"])
        self.assertEqual(payload["stale_sources"], [])
        self.assertIn("## Выводы", payload["text"])

    def test_retention_apply_can_archive_before_deleting_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "lab", "name": "Lab"})
        with self.brain.store._tx() as db:
            db.execute("INSERT INTO brain_simulation_runs(run_id, project_id,"
                       " adapter, adapter_version, schema_version, parameters,"
                       " outputs, assumptions, limitations, created)"
                       " VALUES(?,?,?,?,?,?,?,?,?,?)",
                       ("run-old", "lab", "heat", "1", 1, "{}", "{}", "[]",
                        "[]", "2020-01-01T00:00:00+00:00"))
        archive_dir = self.temp.name + "/archive"
        response = self.client.post("/retention/apply", headers=HEADERS,
                                    json={"project_id": "lab", "days": 30,
                                          "confirm": True,
                                          "archive_dir": archive_dir})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["archive"]["total"], 1)
        self.assertTrue(Path(body["archive"]["file"]).exists())

    def test_dashboard_covers_the_fleet_and_keeps_currencies_apart(self):
        for project in ("alpha", "beta"):
            self.client.post("/projects", headers=HEADERS,
                             json={"project_id": project, "name": project})
        self.brain.record_money("alpha", "expense", 50)
        self.brain.record_money("beta", "expense", 70, currency="USD")
        response = self.client.get("/dashboard", headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["fleet"]["project_count"], 2)
        self.assertEqual(body["fleet"]["money"]["RUB"]["spend"], 50.0)
        self.assertEqual(body["fleet"]["money"]["USD"]["spend"], 70.0)
        self.assertGreater(body["history"]["total"], 0)

    def test_snapshots_round_trip_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "alpha", "name": "Alpha"})
        self.brain.record_money("alpha", "expense", 40)
        first = self.client.post("/snapshots", headers=HEADERS)
        self.assertEqual(first.status_code, 200, first.text)
        self.brain.record_money("alpha", "expense", 10)
        second = self.client.post("/snapshots", headers=HEADERS)
        self.assertEqual(second.json()["prev_digest"], first.json()["digest"])
        listed = self.client.get("/snapshots", headers=HEADERS)
        self.assertEqual(listed.json()["status"]["count"], 2)
        trend = self.client.get("/snapshots/trend", headers=HEADERS,
                                params={"days": 30})
        self.assertEqual(trend.json()["delta"]["spend"], {"RUB": 10.0})
        verified = self.client.get("/snapshots/verify", headers=HEADERS)
        self.assertTrue(verified.json()["ok"])
        pruned = self.client.post("/snapshots/prune", headers=HEADERS,
                                  params={"keep_days": 0})
        self.assertEqual(pruned.status_code, 200, pruned.text)

    def test_dashboard_accepts_a_project_subset(self):
        for project in ("alpha", "beta"):
            self.client.post("/projects", headers=HEADERS,
                             json={"project_id": project, "name": project})
        response = self.client.get("/dashboard", headers=HEADERS,
                                   params={"projects": "beta"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual([row["project_id"] for row in response.json()["projects"]],
                         ["beta"])

    def test_task_export_returns_evidence_for_one_task(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "lab", "name": "Lab"})
        self.brain.store.add_task("lab", "t-1", "analysis", "Check the pump",
                                  {"body": "pump"})
        response = self.client.get("/tasks/t-1/export", headers=HEADERS,
                                   params={"project_id": "lab"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["task"]["task_id"], "t-1")
        self.assertGreater(body["event_count"], 0)
        self.assertEqual(len(body["sha256"]), 64)

    def test_task_export_of_a_missing_task_is_404(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "lab", "name": "Lab"})
        response = self.client.get("/tasks/t-ghost/export", headers=HEADERS,
                                   params={"project_id": "lab"})
        self.assertEqual(response.status_code, 404, response.text)

    def test_overview_returns_one_view_of_the_project(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "lab", "name": "Lab"})
        self.client.post("/money/entries", headers=HEADERS,
                         json={"project_id": "lab", "kind": "expense",
                               "amount": 120})
        response = self.client.get("/overview", headers=HEADERS,
                                   params={"project_id": "lab", "budget": 100})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["project_id"], "lab")
        self.assertTrue(body["budget"]["over_budget"])
        self.assertIn("budget_exceeded",
                      [item["name"] for item in body["attention"]])
        self.assertTrue(body["eva"]["withheld"])
        self.assertIn("events", body["retention"]["protected_domains"])

    def test_overview_for_an_unknown_project_is_404(self):
        response = self.client.get("/overview", headers=HEADERS,
                                   params={"project_id": "ghost"})
        self.assertEqual(response.status_code, 404, response.text)

    def test_budget_compares_booked_costs_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "shop", "name": "Shop"})
        self.client.post("/money/entries", headers=HEADERS,
                         json={"project_id": "shop", "kind": "expense",
                               "amount": 250})
        response = self.client.get("/budget", headers=HEADERS,
                                   params={"project_id": "shop",
                                           "budget": 1000})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["ledger"]["booked_spend"], 250.0)
        self.assertEqual(body["ledger"]["remaining"], 750.0)
        self.assertIn("в бюджет не зачтено", body["text"])

    def test_budget_for_an_unknown_project_is_404(self):
        response = self.client.get("/budget", headers=HEADERS,
                                   params={"project_id": "ghost",
                                           "budget": 10})
        self.assertEqual(response.status_code, 404, response.text)

    def _ontology_project(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "plant", "name": "Plant"})
        self.client.post("/eva/consent", headers=HEADERS,
                         params={"project_id": "plant"},
                         json={"purpose": "ontology_write", "granted": True})

    def test_ontology_objects_round_trip_over_http(self):
        self._ontology_project()
        created = self.client.post("/ontology/types", headers=HEADERS, json={
            "project_id": "plant", "type_name": "Asset",
            "properties": {"name": {"type": "string", "required": True},
                           "pressure": {"type": "number"}}})
        self.assertEqual(created.status_code, 200, created.text)
        put = self.client.post("/ontology/objects", headers=HEADERS, json={
            "project_id": "plant", "type_name": "Asset",
            "business_key": "pump-1",
            "properties": {"name": "Pump 1", "pressure": 4.2}})
        self.assertEqual(put.status_code, 200, put.text)
        listing = self.client.get("/ontology/objects", headers=HEADERS,
                                  params={"project_id": "plant"})
        self.assertEqual([item["business_key"]
                          for item in listing.json()["objects"]], ["pump-1"])
        single = self.client.get("/ontology/object", headers=HEADERS,
                                 params={"project_id": "plant",
                                         "object_id": "Asset:pump-1"})
        self.assertEqual(single.json()["properties"]["pressure"], 4.2)

    def test_ontology_function_round_trip_over_http(self):
        self._ontology_project()
        self.client.post("/ontology/types", headers=HEADERS, json={
            "project_id": "plant", "type_name": "Asset",
            "properties": {"name": {"type": "string", "required": True},
                           "pressure": {"type": "number"}}})
        self.client.post("/ontology/objects", headers=HEADERS, json={
            "project_id": "plant", "type_name": "Asset",
            "business_key": "pump-1",
            "properties": {"name": "Pump 1", "pressure": 4.2}})
        defined = self.client.post("/ontology/functions", headers=HEADERS, json={
            "project_id": "plant", "function_name": "over_pressure",
            "target_type": "Asset",
            "expression": {"op": "cmp", "cmp": "gt", "args": [
                {"op": "prop", "name": "pressure"},
                {"op": "const", "value": 4.0}]}})
        self.assertEqual(defined.status_code, 200, defined.text)
        listed = self.client.get("/ontology/functions", headers=HEADERS,
                                 params={"project_id": "plant"})
        self.assertEqual([item["function_name"]
                          for item in listed.json()["functions"]],
                         ["over_pressure"])
        computed = self.client.get("/ontology/compute", headers=HEADERS,
                                   params={"project_id": "plant",
                                           "function_name": "over_pressure",
                                           "object_id": "Asset:pump-1"})
        self.assertTrue(computed.json()["value"])
        single = self.client.get("/ontology/object", headers=HEADERS,
                                 params={"project_id": "plant",
                                         "object_id": "Asset:pump-1"})
        self.assertEqual(single.json()["computed"], {"over_pressure": True})
        deleted = self.client.delete("/ontology/functions/over_pressure",
                                     headers=HEADERS,
                                     params={"project_id": "plant"})
        self.assertTrue(deleted.json()["deleted"])

    def test_ontology_function_typo_is_a_client_error(self):
        self._ontology_project()
        self.client.post("/ontology/types", headers=HEADERS, json={
            "project_id": "plant", "type_name": "Asset",
            "properties": {"name": {"type": "string", "required": True}}})
        refused = self.client.post("/ontology/functions", headers=HEADERS, json={
            "project_id": "plant", "function_name": "broken",
            "target_type": "Asset",
            "expression": {"op": "prop", "name": "nothing"}})
        self.assertEqual(refused.status_code, 400, refused.text)

    def test_ontology_markings_hide_objects_over_http(self):
        self._ontology_project()
        self.client.post("/ontology/types", headers=HEADERS, json={
            "project_id": "plant", "type_name": "Asset",
            "properties": {"name": {"type": "string", "required": True}}})
        self.client.post("/ontology/markings", headers=HEADERS,
                         json={"project_id": "plant", "marking": "pii"})
        self.client.post("/ontology/objects", headers=HEADERS, json={
            "project_id": "plant", "type_name": "Asset",
            "business_key": "secret-1", "properties": {"name": "SECRET"},
            "markings": ["pii"]})
        self.client.post("/ontology/markings", headers=HEADERS,
                         json={"project_id": "plant", "marking": "pii",
                               "grant": False})
        listing = self.client.get("/ontology/objects", headers=HEADERS,
                                  params={"project_id": "plant"})
        self.assertEqual(listing.json()["objects"], [])
        self.assertEqual(listing.json()["hidden"], 1)

    def test_ontology_action_is_staged_over_http(self):
        self._ontology_project()
        self.client.post("/ontology/types", headers=HEADERS, json={
            "project_id": "plant", "type_name": "Asset",
            "properties": {"name": {"type": "string", "required": True},
                           "pressure": {"type": "number"}}})
        self.client.post("/ontology/actions", headers=HEADERS, json={
            "project_id": "plant", "action_name": "update_pressure",
            "target_type": "Asset"})
        self.client.post("/ontology/objects", headers=HEADERS, json={
            "project_id": "plant", "type_name": "Asset",
            "business_key": "pump-1",
            "properties": {"name": "Pump 1", "pressure": 4.2}})
        staged = self.client.post("/ontology/actions/apply", headers=HEADERS,
                                  json={"project_id": "plant",
                                        "action_name": "update_pressure",
                                        "object_id": "Asset:pump-1",
                                        "patch": {"pressure": 5.1}})
        self.assertEqual(staged.status_code, 200, staged.text)
        self.assertEqual(staged.json()["status"], "staged")

    def test_money_entries_are_booked_and_summarised(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "shop", "name": "Shop"})
        for payload in ({"kind": "revenue", "amount": 1000},
                        {"kind": "expense", "amount": 250}):
            response = self.client.post("/money/entries", headers=HEADERS,
                                        json={"project_id": "shop", **payload})
            self.assertEqual(response.status_code, 200, response.text)
        statement = self.client.get("/money/statement", headers=HEADERS,
                                    params={"project_id": "shop"})
        self.assertEqual(statement.status_code, 200, statement.text)
        body = statement.json()
        self.assertEqual(body["currencies"][0]["net"], 750.0)
        self.assertIn("деньги не двигаются", body["text"])

    def test_a_negative_amount_is_rejected_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "shop", "name": "Shop"})
        response = self.client.post("/money/entries", headers=HEADERS,
                                    json={"project_id": "shop",
                                          "kind": "expense", "amount": -5})
        self.assertEqual(response.status_code, 400, response.text)

    def test_retention_plan_lists_what_is_protected(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "lab", "name": "Lab"})
        response = self.client.get("/retention/plan", headers=HEADERS,
                                   params={"project_id": "lab", "days": 30})
        self.assertEqual(response.status_code, 200, response.text)
        plan = response.json()
        self.assertIn("simulation_runs",
                      [item["domain"] for item in plan["purgeable"]])
        protected = [item["domain"] for item in plan["protected"]]
        self.assertIn("events", protected)
        self.assertIn("approvals", protected)

    def test_retention_apply_requires_confirmation(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "lab", "name": "Lab"})
        response = self.client.post("/retention/apply", headers=HEADERS,
                                    json={"project_id": "lab", "days": 30})
        self.assertEqual(response.status_code, 400, response.text)
        self.assertIn("подтверждения", response.json()["detail"])
        confirmed = self.client.post("/retention/apply", headers=HEADERS,
                                     json={"project_id": "lab", "days": 30,
                                           "confirm": True})
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        self.assertEqual(confirmed.json()["total_removed"], 0)

    def test_retention_policies_are_public_to_authenticated_callers(self):
        response = self.client.get("/retention/policies", headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["purgeable"])

    def test_a_wearable_export_is_imported_over_http_once(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "health", "name": "Health"})
        self.client.post("/eva/consent", headers=HEADERS,
                         params={"project_id": "health"},
                         json={"purpose": "health_reading", "granted": True})
        payload = {"project_id": "health", "observations": [
            {"kind": "resting_hr", "value": 58, "unit": "bpm",
             "measured_at": "2026-12-30T07:10:00Z", "source": "device"}]}
        first = self.client.post("/eva/import", headers=HEADERS, json=payload)
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["imported"], 1)

        second = self.client.post("/eva/import", headers=HEADERS, json=payload)
        self.assertEqual(second.json()["imported"], 0)
        self.assertEqual(second.json()["skipped_duplicates"], 1)

    def test_eva_import_without_consent_is_forbidden(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "health", "name": "Health"})
        response = self.client.post("/eva/import", headers=HEADERS, json={
            "project_id": "health",
            "observations": [{"kind": "steps", "value": 100, "unit": "count",
                              "measured_at": "2026-12-30T07:10:00Z"}]})
        self.assertEqual(response.status_code, 403, response.text)

    def test_eva_refuses_a_health_read_until_consent_is_given(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "me", "name": "Me"})
        refused = self.client.get("/eva/timeline", headers=HEADERS,
                                  params={"project_id": "me"})
        self.assertEqual(refused.status_code, 403, refused.text)

        granted = self.client.post("/eva/consent", headers=HEADERS,
                                   params={"project_id": "me"},
                                   json={"purpose": "health_reading"})
        self.assertEqual(granted.status_code, 200, granted.text)
        self.assertTrue(granted.json()["granted"])

        stored = self.client.post("/eva/observations", headers=HEADERS,
                                  params={"project_id": "me"},
                                  json={"kind": "resting_hr", "value": 58,
                                        "unit": "bpm",
                                        "measured_at": "2026-12-30T08:00:00Z",
                                        "source": "device"})
        self.assertEqual(stored.status_code, 200, stored.text)
        self.assertEqual(stored.json()["unit"], "bpm")

        summary = self.client.get("/eva/summary", headers=HEADERS,
                                  params={"project_id": "me",
                                          "kind": "resting_hr"})
        self.assertEqual(summary.status_code, 200, summary.text)
        self.assertEqual(summary.json()["count"], 1)
        self.assertIsNone(summary.json()["diagnosis"])

        revoked = self.client.post("/eva/consent", headers=HEADERS,
                                   params={"project_id": "me"},
                                   json={"purpose": "health_reading",
                                         "granted": False})
        self.assertFalse(revoked.json()["granted"])
        again = self.client.get("/eva/timeline", headers=HEADERS,
                                params={"project_id": "me"})
        self.assertEqual(again.status_code, 403, again.text)

    def test_eva_declines_a_clinical_question_with_422(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "me", "name": "Me"})
        refused = self.client.post("/eva/ask", headers=HEADERS,
                                   params={"project_id": "me"},
                                   json={"question": "какую дозу принимать?"})
        self.assertEqual(refused.status_code, 422, refused.text)
        allowed = self.client.post("/eva/ask", headers=HEADERS,
                                   params={"project_id": "me"},
                                   json={"question": "Напомни мой пульс"})
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertIn("EVA", allowed.json()["persona"])
        self.assertFalse(allowed.json()["model_called"])

    def test_eva_deletion_needs_an_explicit_confirmation(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "me", "name": "Me"})
        self.client.post("/eva/consent", headers=HEADERS,
                         params={"project_id": "me"},
                         json={"purpose": "health_reading"})
        self.client.post("/eva/observations", headers=HEADERS,
                         params={"project_id": "me"},
                         json={"kind": "weight", "value": 80, "unit": "kg",
                               "measured_at": "2026-12-30T08:00:00Z"})
        refused = self.client.post("/eva/delete", headers=HEADERS,
                                   params={"project_id": "me"}, json={})
        self.assertEqual(refused.status_code, 400, refused.text)
        done = self.client.post("/eva/delete", headers=HEADERS,
                                params={"project_id": "me"},
                                json={"confirm": True})
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(done.json()["observations_removed"], 1)
        exported = self.client.get("/eva/export", headers=HEADERS,
                                   params={"project_id": "me"})
        self.assertEqual(exported.json()["observations"], [])

    def test_models_are_discovered_from_the_configured_provider(self):
        from implementations.brain.config import ProviderSpec
        from implementations.brain.router import ModelRouter

        spec = ProviderSpec(name="local", kind="openai_compatible", model="m",
                            base_url="http://127.0.0.1:11434/v1",
                            capabilities=("reasoning",))
        router = ModelRouter((spec,), transport=support.static_transport("ok"))
        brain = support.make_brain(self.db, router=router, auth_token=TOKEN)
        brain.discovery._get = lambda url, headers, timeout, max_bytes: {
            "data": [{"id": "qwen2.5:7b"}, {"id": "llama3.2:3b"}]}
        server.set_brain(brain)

        listing = self.client.get("/providers/local/models", headers=HEADERS)
        self.assertEqual(listing.status_code, 200, listing.text)
        self.assertEqual(listing.json()["models"], ["llama3.2:3b", "qwen2.5:7b"])

        discovered = self.client.post("/providers/local/discover", headers=HEADERS,
                                      json={"license_name": "apache-2.0",
                                            "price_model": "free"})
        self.assertEqual(discovered.status_code, 200, discovered.text)
        self.assertEqual(len(discovered.json()["registered"]), 2)
        self.assertFalse(discovered.json()["approved"])

        missing = self.client.get("/providers/nope/models", headers=HEADERS)
        self.assertEqual(missing.status_code, 400, missing.text)

        sync = self.client.post("/catalog/reliability", headers=HEADERS,
                                params={"provider": "local"})
        self.assertEqual(sync.status_code, 200, sync.text)
        self.assertEqual(sync.json()["unmeasured"][0]["provider"], "local")

        scored = self.client.get("/capabilities/local-qwen2.5-7b", headers=HEADERS)
        self.assertEqual(scored.status_code, 200, scored.text)
        self.assertEqual(scored.json()["capability"]["status"], "screened")

    def test_a_catalogue_refresh_passes_over_http_without_activating(self):
        from implementations.brain.config import ProviderSpec
        from implementations.brain.router import ModelRouter

        spec = ProviderSpec(name="local", kind="openai_compatible", model="m",
                            base_url="http://127.0.0.1:11434/v1",
                            capabilities=("reasoning",))
        router = ModelRouter((spec,), transport=support.static_transport("ok"))
        brain = support.make_brain(self.db, router=router, auth_token=TOKEN)
        brain.discovery._get = lambda url, headers, timeout, max_bytes: {
            "data": [{"id": "qwen2.5:7b"}]}
        server.set_brain(brain)

        response = self.client.post("/catalog/refresh", headers=HEADERS,
                                    json={"license_name": "apache-2.0",
                                          "price_model": "free"})
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["discovered"][0]["new"], ["local-qwen2.5-7b"])
        self.assertEqual(payload["activated"], [])
        self.assertEqual(payload["unreachable"], [])
        self.assertEqual(payload["providers"], ["local"])

        unauthorised = self.client.post("/catalog/refresh", json={})
        self.assertEqual(unauthorised.status_code, 401, unauthorised.text)

    def test_a_formula_pack_becomes_a_notebook_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "packs", "name": "Packs"})
        packs = self.client.get("/knowledge/packs", headers=HEADERS)
        self.assertEqual(packs.status_code, 200, packs.text)
        self.assertEqual(len(packs.json()["packs"]), 4)

        shown = self.client.get("/knowledge/packs/electronics", headers=HEADERS)
        self.assertEqual(shown.status_code, 200, shown.text)
        self.assertEqual(len(shown.json()["formulas"]), 4)
        self.assertEqual(self.client.get("/knowledge/packs/nope",
                                        headers=HEADERS).status_code, 400)

        built = self.client.post("/knowledge/packs/electronics/notebook",
                                 headers=HEADERS, json={
                                     "project_id": "packs",
                                     "values": {"voltage": "12 V",
                                                "current": "0.5 A",
                                                "time": "2 s"}})
        self.assertEqual(built.status_code, 200, built.text)
        values = {item["name"]: item["as_text"]
                  for item in built.json()["results"]}
        self.assertEqual(values["power"], "6 W")
        self.assertEqual(values["energy"], "12 J")

        refused = self.client.post("/knowledge/packs/electronics/notebook",
                                   headers=HEADERS, json={
                                       "project_id": "packs",
                                       "values": {"voltage": "12 V"}})
        self.assertEqual(refused.status_code, 400, refused.text)
        self.assertIn("current", refused.json()["detail"])

    def test_a_notebook_is_saved_re_run_and_read_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "calc", "name": "Calc"})
        created = self.client.post("/notebooks", headers=HEADERS, json={
            "project_id": "calc", "title": "Момент привода",
            "steps": [{"name": "mass", "expression": "2 kg"},
                      {"name": "g", "expression": "9.81 m/s^2"},
                      {"name": "force", "expression": "{{mass}} * {{g}}"}]})
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()["results"][2]["as_text"], "19.62 N")

        broken = self.client.post("/notebooks", headers=HEADERS, json={
            "project_id": "calc", "title": "Плохо",
            "steps": [{"name": "bad", "expression": "1 kg + 1 m"}]})
        self.assertEqual(broken.status_code, 400, broken.text)

        listed = self.client.get("/notebooks", headers=HEADERS,
                                 params={"project_id": "calc"})
        self.assertEqual(listed.status_code, 200, listed.text)
        self.assertEqual(len(listed.json()["notebooks"]), 1)

        run = self.client.post("/notebooks/Момент привода/run", headers=HEADERS,
                               params={"project_id": "calc"})
        self.assertEqual(run.status_code, 200, run.text)
        self.assertTrue(run.json()["reproducible"])

        shown = self.client.get("/notebooks/Момент привода", headers=HEADERS,
                                params={"project_id": "calc", "markdown": "true"})
        self.assertEqual(shown.status_code, 200, shown.text)
        self.assertIn("Расчётная тетрадь", shown.json()["markdown"])

        missing = self.client.get("/notebooks/none", headers=HEADERS,
                                  params={"project_id": "calc"})
        self.assertEqual(missing.status_code, 404, missing.text)

    def test_a_design_discussion_runs_over_http(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "talk", "name": "Talk"})
        asked = self.client.post("/dialogue/questions", headers=HEADERS, json={
            "project_id": "talk", "question": "Какой привод?",
            "because": "влияет на момент",
            "options": [{"key": "servo", "title": "Сервопривод",
                         "tradeoff": "дорого, точно"},
                        {"key": "stepper", "title": "Шаговый",
                         "tradeoff": "дешевле"}]})
        self.assertEqual(asked.status_code, 200, asked.text)
        question_id = asked.json()["id"]

        bad = self.client.post(f"/dialogue/questions/{question_id}/answer",
                               headers=HEADERS, json={
                                   "project_id": "talk", "answer": "гидравлика",
                                   "chosen": "hydraulic"})
        self.assertEqual(bad.status_code, 400, bad.text)

        answered = self.client.post(f"/dialogue/questions/{question_id}/answer",
                                    headers=HEADERS, json={
                                        "project_id": "talk",
                                        "answer": "Берём сервопривод.",
                                        "chosen": "servo", "reason": "точность"})
        self.assertEqual(answered.status_code, 200, answered.text)
        self.assertIsNotNone(answered.json()["decision_id"])

        threads = self.client.get("/dialogue", headers=HEADERS,
                                  params={"project_id": "talk"})
        self.assertEqual(threads.status_code, 200, threads.text)
        self.assertEqual(threads.json()["open"], [])
        self.assertEqual(len(threads.json()["rejected_options"]), 1)
        self.assertFalse(threads.json()["blocked"])

        unauthenticated = self.client.get("/dialogue",
                                         params={"project_id": "talk"})
        self.assertEqual(unauthenticated.status_code, 401)

    def test_the_deliverable_is_served_and_can_be_saved(self):
        self.client.post("/projects", headers=HEADERS,
                         json={"project_id": "doc", "name": "Doc"})
        plain = self.client.get("/deliverable", headers=HEADERS,
                                params={"project_id": "doc"})
        self.assertEqual(plain.status_code, 200, plain.text)
        body = plain.json()
        self.assertFalse(body["saved"])
        self.assertIn("# Отчёт: doc", body["markdown"])
        self.assertEqual(len(body["sha256"]), 64)

        saved = self.client.get("/deliverable", headers=HEADERS,
                                params={"project_id": "doc", "save": True})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertTrue(saved.json()["saved"])
        self.assertEqual(saved.json()["sha256"], body["sha256"])

        missing = self.client.get("/deliverable", headers=HEADERS,
                                  params={"project_id": "ghost"})
        self.assertEqual(missing.status_code, 404, missing.text)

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


    def test_sync_endpoints_require_token_and_record_conflicts(self):
        self.brain.ensure_project("api")
        registered = self.client.post("/sync/devices", headers=HEADERS, json={
            "project_id": "api", "device_id": "laptop"})
        self.assertEqual(registered.status_code, 200)
        self.assertEqual(self.client.post("/sync/devices", json={
            "project_id": "api", "device_id": "phone"}).status_code, 401)
        first = self.client.post("/sync/apply", headers=HEADERS, json={
            "project_id": "api", "doc_id": "notes", "device_id": "laptop",
            "base_revision": 0, "payload": {"text": "v1"}, "op_id": "op-1"})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["revision"], 1)
        stale = self.client.post("/sync/apply", headers=HEADERS, json={
            "project_id": "api", "doc_id": "notes", "device_id": "laptop",
            "base_revision": 0, "payload": {"text": "stale"}, "op_id": "op-2"})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["detail"]["server_revision"], 1)
        resolved = self.client.post("/sync/resolve", headers=HEADERS, json={
            "project_id": "api", "doc_id": "notes", "device_id": "laptop",
            "op_id": "op-2", "resolution": "client"})
        self.assertEqual(resolved.status_code, 200)
        document = self.client.get("/sync/documents", headers=HEADERS,
                                   params={"project_id": "api",
                                           "doc_id": "notes"})
        self.assertEqual(document.json()["payload"], {"text": "stale"})
        listing = self.client.get("/sync/documents", headers=HEADERS,
                                  params={"project_id": "api"})
        self.assertEqual(len(listing.json()["documents"]), 1)

    def test_sync_outbox_endpoints(self):
        self.brain.ensure_project("api")
        self.client.post("/sync/devices", headers=HEADERS, json={
            "project_id": "api", "device_id": "laptop"})
        self.brain.outbox.enqueue("api", "notes", "laptop", base_revision=0,
                                  payload={"text": "queued"}, op_id="op-q")
        self.assertEqual(self.client.get("/sync/outbox").status_code, 401)
        queued = self.client.get("/sync/outbox", headers=HEADERS,
                                 params={"device_id": "laptop"})
        self.assertEqual(queued.status_code, 200)
        self.assertEqual([item["op_id"] for item in queued.json()["pending"]],
                         ["op-q"])
        flushed = self.client.post("/sync/outbox/flush", headers=HEADERS, json={})
        self.assertEqual(flushed.status_code, 200)
        self.assertEqual(flushed.json()["applied"], ["op-q"])
        document = self.client.get("/sync/documents", headers=HEADERS,
                                   params={"project_id": "api", "doc_id": "notes"})
        self.assertEqual(document.json()["payload"], {"text": "queued"})

        self.brain.outbox.enqueue("api", "notes", "laptop", base_revision=0,
                                  payload={"text": "stale"}, op_id="op-stale")
        conflicted = self.client.post("/sync/outbox/flush", headers=HEADERS, json={})
        self.assertEqual(conflicted.json()["conflicts"], ["op-stale"])
        retried = self.client.post("/sync/outbox/retry", headers=HEADERS,
                                   json={"op_id": "op-stale"})
        self.assertEqual(retried.status_code, 200)
        self.assertEqual(retried.json()["base_revision"], 1)
        self.assertEqual(self.client.post("/sync/outbox/discard", headers=HEADERS,
                                          json={"op_id": "op-stale"}).status_code, 200)
        self.assertEqual(self.client.post("/sync/outbox/discard", headers=HEADERS,
                                          json={"op_id": "missing"}).status_code, 404)

    def test_sync_rejects_unregistered_device(self):
        self.brain.ensure_project("api")
        response = self.client.post("/sync/apply", headers=HEADERS, json={
            "project_id": "api", "doc_id": "notes", "device_id": "unknown",
            "base_revision": 0, "payload": {}, "op_id": "op-1"})
        self.assertEqual(response.status_code, 403)

    def test_capability_endpoints_expose_assessment_and_guard_approval(self):
        created = self.client.post("/capabilities", headers=HEADERS, json={
            "name": "api-tool", "kind": "tool", "version": "1.0.0",
            "license": "MIT", "source_url": "https://example.org/api-tool",
            "entrypoint": ["python3", "-c", "print(1)"],
            "price_model": "free", "reliability": 0.9, "confidence": 0.8})
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()["status"], "screened")

        listing = self.client.get("/capabilities", headers=HEADERS,
                                  params={"kind": "tool"})
        self.assertEqual([item["name"] for item in listing.json()["items"]],
                         ["api-tool"])

        detail = self.client.get("/capabilities/api-tool", headers=HEADERS)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.json()["assessment"]["recommendation"], "trial")

        premature = self.client.post("/capabilities/approve", headers=HEADERS,
                                     json={"name": "api-tool"})
        self.assertEqual(premature.status_code, 409, premature.text)

        refused = self.client.post("/capabilities", headers=HEADERS, json={
            "name": "no-license", "kind": "tool", "version": "1.0",
            "license": "", "source_url": "https://example.org/x"})
        self.assertEqual(refused.status_code, 422)

    def test_capability_trial_endpoint_runs_through_the_approval_gate(self):
        self.brain.ensure_project("api")
        self.client.post("/capabilities", headers=HEADERS, json={
            "name": "trial-tool", "kind": "tool", "version": "1.0.0",
            "license": "MIT", "source_url": "https://example.org/trial",
            "entrypoint": ["python3", "-c", "print(7)"]})
        request = self.client.post("/capabilities/trial", headers=HEADERS,
                                   json={"project_id": "api", "name": "trial-tool"})
        self.assertEqual(request.status_code, 200, request.text)
        approval_id = request.json()["approval_id"]

        blocked = self.client.post("/capabilities/trial", headers=HEADERS,
                                   json={"project_id": "api", "name": "trial-tool",
                                         "approval_id": approval_id})
        self.assertEqual(blocked.status_code, 403, blocked.text)

        self.brain.store.decide_approval("api", approval_id, True,
                                        decided_by="api-operator",
                                        note="trial ok")
        executed = self.client.post("/capabilities/trial", headers=HEADERS,
                                    json={"project_id": "api", "name": "trial-tool",
                                          "approval_id": approval_id})
        self.assertEqual(executed.status_code, 200, executed.text)
        self.assertTrue(executed.json()["sandbox"]["ok"])

        replay = self.client.post("/capabilities/trial", headers=HEADERS,
                                  json={"project_id": "api", "name": "trial-tool",
                                        "approval_id": approval_id})
        self.assertIn(replay.status_code, (403, 409))

    def test_claim_endpoints_record_and_verify_evidence(self):
        created = self.client.post("/claims", headers=HEADERS, json={
            "project_id": "api", "text": "Вода кипит при 100 °C на уровне моря",
            "kind": "fact", "source_url": "https://example.org/water",
            "source_date": "2026-01-05", "confidence": 0.9})
        self.assertEqual(created.status_code, 200, created.text)
        claim_id = created.json()["claim_id"]

        listing = self.client.get("/claims", headers=HEADERS,
                                  params={"project_id": "api"})
        self.assertEqual(len(listing.json()["items"]), 1)
        self.assertEqual(listing.json()["summary"]["total"], 1)

        verified = self.client.post("/claims/verify", headers=HEADERS, json={
            "project_id": "api", "claim_id": claim_id, "by": "reviewer",
            "evidence": "измерено в лаборатории"})
        self.assertEqual(verified.status_code, 200, verified.text)
        self.assertTrue(verified.json()["verified"])
        self.assertEqual(verified.json()["verified_by"], "reviewer")

        missing = self.client.post("/claims/verify", headers=HEADERS, json={
            "project_id": "api", "claim_id": 999, "by": "reviewer",
            "evidence": "нет"})
        self.assertEqual(missing.status_code, 404)

    def test_cancel_task_and_progress_endpoints(self):
        self.brain.ensure_project("api")
        task = self.brain.store.add_task("api", "t1", kind="status_report",
                                         title="wait")
        cancelled = self.client.post("/tasks/cancel", headers=HEADERS, json={
            "project_id": "api", "task_id": task["task_id"], "note": "stop"})
        self.assertEqual(cancelled.status_code, 200, cancelled.text)
        self.assertEqual(cancelled.json()["status"], "cancelled")

        progress = self.client.get("/progress", headers=HEADERS,
                                   params={"project_id": "api"})
        self.assertEqual(progress.status_code, 200, progress.text)
        self.assertEqual(progress.json()["tasks"].get("cancelled"), 1)
        self.assertEqual(self.client.get("/progress", headers=HEADERS,
                                        params={"project_id": "ghost"}).status_code,
                         404)
    def test_events_stream_is_cursor_based_and_resumable(self):
        self.brain.ensure_project("api")
        task = self.brain.store.add_task("api", "t1", kind="status_report",
                                         title="stream me")
        self.client.post("/tasks/cancel", headers=HEADERS, json={
            "project_id": "api", "task_id": task["task_id"]})

        with self.client.stream("GET", "/events", headers=HEADERS,
                                params={"project_id": "api"}) as response:
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.headers["content-type"].startswith(
                "text/event-stream"))
            body = "".join(response.iter_text())

        frames = [chunk for chunk in body.split("\n\n") if chunk.strip()]
        self.assertTrue(frames)
        ids = []
        for frame in frames:
            lines = dict(line.split(": ", 1) for line in frame.splitlines())
            ids.append(int(lines["id"]))
            payload = json.loads(lines["data"])
            self.assertEqual(int(payload["sequence"]), int(lines["id"]))
        self.assertEqual(ids, sorted(ids))
        self.assertEqual(len(ids), len(set(ids)))

        with self.client.stream("GET", "/events", headers=HEADERS,
                                params={"project_id": "api"}) as response:
            resumed = "".join(response.iter_text())
        self.assertEqual(resumed, body)

        with self.client.stream("GET", "/events", headers=HEADERS,
                                params={"project_id": "api", "after": ids[1]}) as response:
            tail = "".join(response.iter_text())
        tail_ids = [int(line.split(": ", 1)[1])
                    for line in tail.splitlines() if line.startswith("id: ")]
        self.assertEqual(tail_ids, ids[2:])

        with self.client.stream("GET", "/events", headers=HEADERS,
                                params={"project_id": "api"}) as response:
            self.assertEqual(response.status_code, 200)
        with self.client.stream("GET", "/events",
                                headers={**HEADERS, "Last-Event-ID": "nope"},
                                params={"project_id": "api"}) as response:
            self.assertEqual(response.status_code, 422)

    def test_events_stream_rejects_unknown_project_and_missing_token(self):
        with self.client.stream("GET", "/events",
                                params={"project_id": "ghost"}) as response:
            self.assertEqual(response.status_code, 401)
        with self.client.stream("GET", "/events", headers=HEADERS,
                                params={"project_id": "ghost"}) as response:
            self.assertEqual(response.status_code, 404)

    def test_tool_endpoints_scope_and_gate_execution(self):
        self.brain.ensure_project("api")
        self.brain.ensure_project("beta")
        created = self.client.post("/tools", headers=HEADERS, json={
            "name": "http-echo", "description": "prints a constant",
            "argv": ["python3", "-c", "print(5)"], "projects": ["api"]})
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()["actions"], ["run"])

        self.assertEqual([item["name"] for item in
                          self.client.get("/tools", headers=HEADERS).json()["items"]],
                         ["http-echo"])
        self.assertEqual(self.client.get("/tools/http-echo",
                                         headers=HEADERS).status_code, 200)
        self.assertEqual(self.client.get("/tools/ghost",
                                         headers=HEADERS).status_code, 404)
        self.assertEqual(self.client.post("/tools", headers=HEADERS, json={
            "name": "http-echo", "description": "dup",
            "argv": ["python3", "-c", "print(5)"]}).status_code, 422)

        request = self.client.post("/tools/request", headers=HEADERS, json={
            "project_id": "api", "name": "http-echo"})
        self.assertEqual(request.status_code, 200, request.text)
        approval_id = request.json()["approval_id"]

        blocked = self.client.post("/tools/run", headers=HEADERS, json={
            "project_id": "api", "name": "http-echo", "approval_id": approval_id})
        self.assertEqual(blocked.status_code, 403, blocked.text)

        self.brain.store.decide_approval("api", approval_id, True,
                                        decided_by="api-operator", note="ok")
        executed = self.client.post("/tools/run", headers=HEADERS, json={
            "project_id": "api", "name": "http-echo", "approval_id": approval_id})
        self.assertEqual(executed.status_code, 200, executed.text)
        self.assertEqual(executed.json()["sandbox"]["stdout"].strip(), "5")

        replay = self.client.post("/tools/run", headers=HEADERS, json={
            "project_id": "api", "name": "http-echo", "approval_id": approval_id})
        self.assertEqual(replay.status_code, 403, replay.text)

        other_project = self.client.post("/tools/request", headers=HEADERS, json={
            "project_id": "beta", "name": "http-echo"})
        self.assertEqual(other_project.status_code, 403, other_project.text)

        self.assertEqual(self.client.post("/tools/run", headers=HEADERS, json={
            "project_id": "api", "name": "http-echo"}).status_code, 422)
        self.assertEqual(self.client.delete("/tools/http-echo",
                                           headers=HEADERS).status_code, 200)
        self.assertEqual(self.client.get("/tools/http-echo",
                                        headers=HEADERS).status_code, 404)

    def test_resources_endpoint_reports_host_capacity(self):
        unauthenticated = self.client.get("/resources")
        self.assertEqual(unauthenticated.status_code, 401)
        response = self.client.get("/resources", headers=HEADERS)
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertIn(payload["status"], ("ok", "degraded", "critical"))
        self.assertGreater(payload["disk_total_bytes"], 0)
        self.assertGreaterEqual(payload["disk_free_bytes"], 0)
        self.assertIn("thresholds", payload)
        self.assertIn("resources", self.client.get("/health").json())

    def test_github_endpoints_enforce_scope_and_approval(self):
        from implementations.brain.github import GitHubClient

        calls = []

        def transport(method, url, body, headers, timeout):
            calls.append((method, url))
            return 201, b'{"number": 5}'

        self.brain.github = GitHubClient(transport=transport,
                                         token_provider=lambda: "test-token")
        self.brain.ensure_project("api")
        self.brain.ensure_project("beta")

        granted = self.client.post("/github/scope", headers=HEADERS, json={
            "project_id": "api", "repos": ["acme/app"], "write": True})
        self.assertEqual(granted.status_code, 200, granted.text)
        self.assertEqual(granted.json()["repos"], ["acme/app"])

        foreign = self.client.post("/github/request", headers=HEADERS, json={
            "project_id": "beta", "operation": "list_issues", "repo": "acme/app"})
        self.assertEqual(foreign.status_code, 403, foreign.text)

        unsupported = self.client.post("/github/request", headers=HEADERS, json={
            "project_id": "api", "operation": "delete_repo", "repo": "acme/app"})
        self.assertEqual(unsupported.status_code, 422, unsupported.text)

        request = self.client.post("/github/request", headers=HEADERS, json={
            "project_id": "api", "operation": "comment_issue", "repo": "acme/app",
            "params": {"number": 5, "body": "проверено"}})
        self.assertEqual(request.status_code, 200, request.text)
        approval_id = request.json()["approval_id"]
        blocked = self.client.post("/github/run", headers=HEADERS, json={
            "project_id": "api", "operation": "comment_issue", "repo": "acme/app",
            "approval_id": approval_id})
        self.assertEqual(blocked.status_code, 403, blocked.text)
        self.assertEqual(calls, [])

        self.brain.store.decide_approval("api", approval_id, True,
                                        decided_by="api-operator")
        executed = self.client.post("/github/run", headers=HEADERS, json={
            "project_id": "api", "operation": "comment_issue", "repo": "acme/app",
            "approval_id": approval_id})
        self.assertEqual(executed.status_code, 200, executed.text)
        self.assertTrue(executed.json()["ok"])
        self.assertEqual(calls[0][0], "POST")

        revoked = self.client.delete("/github/scope/api", headers=HEADERS)
        self.assertEqual(revoked.status_code, 200)
        self.assertTrue(revoked.json()["revoked"])
        after = self.client.post("/github/run", headers=HEADERS, json={
            "project_id": "api", "operation": "list_issues", "repo": "acme/app"})
        self.assertEqual(after.status_code, 403, after.text)

    def test_approval_quorum_endpoints(self):
        self.brain.ensure_project("api")
        created = self.client.post("/approvals/request", headers=HEADERS, json={
            "project_id": "api", "action": "deploy", "approval_id": "ap-api",
            "required_approvals": 2, "details": {"target": "prod"}})
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()["required_approvals"], 2)

        first = self.client.post("/approvals/decide", headers=HEADERS, json={
            "project_id": "api", "approval_id": "ap-api", "approved": True,
            "decided_by": "alice"})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(first.json()["status"], "pending")

        votes = self.client.get("/approvals/ap-api/votes",
                                headers=HEADERS, params={"project_id": "api"})
        self.assertEqual(votes.status_code, 200, votes.text)
        self.assertEqual(len(votes.json()["votes"]), 1)

        second = self.client.post("/approvals/decide", headers=HEADERS, json={
            "project_id": "api", "approval_id": "ap-api", "approved": True,
            "decided_by": "bob"})
        self.assertEqual(second.json()["status"], "approved")

        duplicate = self.client.post("/approvals/decide", headers=HEADERS, json={
            "project_id": "api", "approval_id": "ap-api", "approved": True,
            "decided_by": "carol"})
        self.assertEqual(duplicate.status_code, 400, duplicate.text)
        self.assertIn("no longer pending", duplicate.json()["detail"])

        invalid = self.client.post("/approvals/request", headers=HEADERS, json={
            "project_id": "api", "action": "deploy", "required_approvals": 99})
        self.assertEqual(invalid.status_code, 422, invalid.text)

    def test_a_requester_cannot_decide_its_own_approval_over_http(self):
        self.brain.ensure_project("api")
        created = self.client.post("/approvals/request", headers=HEADERS, json={
            "project_id": "api", "action": "publish_artifact",
            "approval_id": "ap-sod", "requested_by": "integration",
            "details": {"artifact": "release.md"}})
        self.assertEqual(created.status_code, 200, created.text)
        self.assertEqual(created.json()["requested_by"], "integration")

        refused = self.client.post("/approvals/decide", headers=HEADERS, json={
            "project_id": "api", "approval_id": "ap-sod", "approved": True,
            "decided_by": "integration"})
        self.assertEqual(refused.status_code, 400, refused.text)
        self.assertIn("separation of duties", refused.text)

        accepted = self.client.post("/approvals/decide", headers=HEADERS, json={
            "project_id": "api", "approval_id": "ap-sod", "approved": True,
            "decided_by": "operator"})
        self.assertEqual(accepted.status_code, 200, accepted.text)
        self.assertEqual(accepted.json()["status"], "approved")


if __name__ == "__main__":
    unittest.main()
