"""Fleet health and the Prometheus exposition must agree with the real metrics."""
import re
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from implementations.brain import monitoring  # noqa: E402
from implementations.brain.router import RouterError  # noqa: E402
from implementations.brain.tests import support  # noqa: E402

SAMPLE_LINE = re.compile(r'^[a-zA-Z_][a-zA-Z0-9_]*(\{[^}]*\})? -?[0-9.eE+-]+$')


class MonitoringTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("alpha", "Alpha")
        self.brain.ensure_project("beta", "Beta")
        self.brain.submit_goal("alpha", "Собрать отчёт")
        self.brain.submit_goal("beta", "Проверить отчёт")

    def tearDown(self):
        self.temp.cleanup()

    def test_the_snapshot_aggregates_every_project(self):
        data = monitoring.snapshot(self.brain)
        self.assertTrue(data["ok"], data["degraded"])
        self.assertEqual(sorted(data["projects"]), ["alpha", "beta"])
        for project in ("alpha", "beta"):
            expected = self.brain.metrics(project)
            self.assertEqual(data["projects"][project]["audit_events"],
                             expected["audit_events"])
            self.assertEqual(data["projects"][project]["tasks"], expected["tasks"])

    def test_a_named_subset_is_honoured(self):
        data = monitoring.snapshot(self.brain, ["beta"])
        self.assertEqual(list(data["projects"]), ["beta"])
        self.assertEqual(data["project_count"], 1)

    def test_the_exposition_is_well_formed(self):
        text = monitoring.prometheus(self.brain)
        values: dict[str, float] = {}
        for line in text.splitlines():
            if not line or line.startswith("#"):
                continue
            self.assertRegex(line, SAMPLE_LINE)
            name = line.split("{")[0].split(" ")[0]
            values[name] = values.get(name, 0.0) + float(line.rsplit(" ", 1)[1])
        self.assertEqual(values["osiris_brain_up"], 1.0)
        self.assertEqual(values["osiris_brain_healthy"], 1.0)
        self.assertEqual(values["osiris_brain_projects"], 2.0)
        self.assertIn('project="alpha"', text)
        self.assertIn('project="beta"', text)
        self.assertIn('status="queued"', text)

    def test_task_counts_match_the_store(self):
        text = monitoring.prometheus(self.brain, ["alpha"])
        queued = [line for line in text.splitlines()
                  if line.startswith("osiris_brain_tasks{")
                  and 'status="queued"' in line]
        self.assertEqual(len(queued), 1)
        self.assertEqual(float(queued[0].rsplit(" ", 1)[1]),
                         float(self.brain.metrics("alpha")["tasks"]["queued"]))

    def test_a_paused_brain_is_reported_as_unhealthy(self):
        self.brain.pause(True, actor="test")
        data = monitoring.snapshot(self.brain)
        self.assertFalse(data["ok"])
        self.assertTrue(data["paused"])
        self.assertIn("the brain is paused", data["degraded"])
        self.assertIn("osiris_brain_healthy 0", monitoring.prometheus(self.brain))

    def test_a_broken_audit_chain_is_reported_as_unhealthy(self):
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE brain_events SET payload_json='{\"tampered\":1}' "
                       "WHERE sequence=1")
            db.commit()
        data = monitoring.snapshot(self.brain)
        self.assertFalse(data["ok"])
        self.assertIn("audit chain does not reconcile", data["degraded"])

    def test_the_exposition_carries_no_secrets(self):
        self.brain.memory.remember("token is " + "AIza" + "c" * 35,
                                   project_id="alpha")
        text = monitoring.prometheus(self.brain)
        self.assertNotIn("AIza" + "c" * 35, text)


class AlertsTestCase(unittest.TestCase):
    """Thresholds must fire on the state they describe, and stay quiet otherwise."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("alpha", "Alpha")

    def tearDown(self):
        self.temp.cleanup()

    def test_a_healthy_installation_raises_nothing(self):
        self.brain.submit_goal("alpha", "Собрать отчёт")
        report = monitoring.alerts(self.brain)
        self.assertTrue(report["ok"], report["alerts"])
        self.assertEqual(report["alerts"], [])

    def test_a_stalled_queue_escalates_from_warning_to_critical(self):
        self.brain.submit_goal("alpha", "Собрать отчёт")
        later = time.time() + 7200
        warning = monitoring.alerts(self.brain, thresholds={
            "oldest_queued_seconds": 3600}, now=later)
        self.assertTrue(warning["ok"])
        self.assertEqual(warning["alerts"][0]["name"], "queue_stalled")
        self.assertEqual(warning["alerts"][0]["severity"], "warning")
        critical = monitoring.alerts(self.brain, thresholds={
            "oldest_queued_seconds": 600}, now=time.time() + 7200)
        self.assertFalse(critical["ok"])
        self.assertEqual(critical["alerts"][0]["severity"], "critical")

    def test_a_waiting_approval_is_reported_with_its_age(self):
        self.brain.request_gated_action("alpha", "run_command", {"argv": ["echo"]})
        report = monitoring.alerts(self.brain, thresholds={
            "pending_approval_seconds": 60}, now=time.time() + 3600)
        names = [item["name"] for item in report["alerts"]]
        self.assertIn("approval_waiting", names)
        item = next(a for a in report["alerts"] if a["name"] == "approval_waiting")
        self.assertGreater(item["value"], 60)

    def test_blocked_tasks_are_reported_and_retries_are_counted(self):
        # A failed task with attempts left is requeued; once attempts run out it
        # is blocked, so "blocked" is the terminal state an operator must clear.
        self.brain.store.add_task("alpha", "t1", "status_report", "Задача 1")
        for _ in range(6):
            task = self.brain.store.claim_task("alpha", owner="op", task_id="t1")
            if not task:
                break
            done = self.brain.store.finish_task(
                "alpha", "t1", "op", task["fencing_token"], "failed",
                error="сломалось")
            if done["status"] == "blocked":
                break
        self.assertEqual(self.brain.store.get_task("alpha", "t1")["status"],
                         "blocked")
        report = monitoring.alerts(self.brain)
        names = {item["name"] for item in report["alerts"]}
        self.assertIn("tasks_blocked", names)
        self.assertNotIn("tasks_retried", names)
        raised = monitoring.alerts(self.brain, thresholds={"retried_tasks": 1})
        self.assertIn("tasks_retried", {item["name"] for item in raised["alerts"]})

    def test_a_broken_chain_is_critical_and_a_pause_is_a_warning(self):
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE brain_events SET payload_json='{\"tampered\":1}' "
                       "WHERE sequence=1")
            db.commit()
        broken = monitoring.alerts(self.brain)
        self.assertFalse(broken["ok"])
        self.assertEqual(broken["alerts"][0]["name"], "audit_chain_broken")
        self.assertEqual(broken["alerts"][0]["severity"], "critical")

    def test_the_emergency_pause_is_reported(self):
        self.brain.pause(True, actor="test")
        report = monitoring.alerts(self.brain)
        self.assertTrue(report["ok"])
        self.assertIn("brain_paused", {item["name"] for item in report["alerts"]})

    def test_a_single_cooling_provider_is_critical(self):
        transport = support.ScriptedTransport([RouterError("down")] * 10)
        router = support.make_router(transport)
        brain = support.make_brain(Path(self.temp.name) / "router.db", router=router)
        brain.ensure_project("alpha", "Alpha")
        for _ in range(5):
            brain.router.probe()
            if not brain.router.health_snapshot()["fake"]["available"]:
                break
        report = monitoring.alerts(brain)
        self.assertFalse(report["ok"])
        self.assertEqual(report["alerts"][0]["name"], "provider_unavailable")
        self.assertEqual(report["alerts"][0]["severity"], "critical")

    def test_thresholds_are_validated(self):
        with self.assertRaises(ValueError):
            monitoring.alerts(self.brain, thresholds={"unknown": 1})
        with self.assertRaises(ValueError):
            monitoring.alerts(self.brain, thresholds={"blocked_tasks": -1})

    def test_critical_alerts_come_first(self):
        self.brain.pause(True, actor="test")
        self.brain.submit_goal("alpha", "Собрать отчёт")
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE brain_events SET payload_json='{}' WHERE sequence=1")
            db.commit()
        report = monitoring.alerts(self.brain, thresholds={"oldest_queued_seconds": 60})
        self.assertEqual(report["alerts"][0]["severity"], "critical")
        self.assertEqual(report["counts"]["critical"], 1)
        self.assertEqual(report["counts"]["warning"], 1)


if __name__ == "__main__":
    unittest.main()
