"""Fleet health and the Prometheus exposition must agree with the real metrics."""
import re
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from implementations.brain import monitoring  # noqa: E402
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


if __name__ == "__main__":
    unittest.main()
