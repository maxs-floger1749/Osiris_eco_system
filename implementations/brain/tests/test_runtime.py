"""Runtime loop contract: cycles, idleness, pause, isolation of failures."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.runtime import BrainRuntime  # noqa: E402


class BrainRuntimeTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def test_one_cycle_runs_every_project(self):
        self.brain.submit_goal("alpha", "План для alpha", use_model=False)
        self.brain.submit_goal("beta", "План для beta", use_model=False)
        runtime = BrainRuntime(self.brain, interval_sec=0)
        report = runtime.run_once(["alpha", "beta"])
        self.assertEqual([entry["project_id"] for entry in report.projects],
                         ["alpha", "beta"])
        self.assertEqual(report.projects[0]["run"]["completed"], 2)
        self.assertEqual(report.projects[1]["run"]["completed"], 2)
        self.assertEqual(self.brain.metrics("alpha")["tasks"]["completed"], 2)

    def test_idle_project_is_skipped(self):
        self.brain.ensure_project("alpha")
        runtime = BrainRuntime(self.brain, interval_sec=0)
        report = runtime.run_once(["alpha"])
        self.assertEqual(report.projects[0]["skipped"], "idle")

    def test_pause_stops_dispatch(self):
        self.brain.submit_goal("alpha", "План", use_model=False)
        self.brain.pause(True, actor="test")
        runtime = BrainRuntime(self.brain, interval_sec=0)
        report = runtime.run_once(["alpha"])
        self.assertEqual(report.projects[0]["skipped"], "paused")
        self.assertEqual(self.brain.store.task_counts("alpha")["queued"], 2)

    def test_broken_project_does_not_kill_the_cycle(self):
        self.brain.submit_goal("alpha", "План", use_model=False)
        runtime = BrainRuntime(self.brain, interval_sec=0)
        report = runtime.run_once(["alpha", "missing"])
        self.assertEqual(report.projects[0]["run"]["completed"], 2)
        self.assertIn("error", report.projects[1])
        self.assertIn("ProjectNotFound", report.projects[1]["error"])

    def test_run_forever_honours_max_cycles_and_stop(self):
        self.brain.submit_goal("alpha", "План", use_model=False)
        runtime = BrainRuntime(self.brain, interval_sec=0)
        reports = runtime.run_forever(["alpha"], max_cycles=2)
        self.assertEqual(len(reports), 2)
        self.assertEqual(reports[0].index, 0)
        self.assertEqual(reports[1].index, 1)
        self.assertEqual(reports[1].projects[0]["skipped"], "idle")

        self.brain.submit_goal("alpha", "Второй план", use_model=False)
        stopping = BrainRuntime(self.brain, interval_sec=0)
        seen = []
        stopping.run_forever(["alpha"], on_cycle=lambda report: stopping.stop())
        self.assertEqual(len(seen), 0)
        self.assertEqual(stopping.pending_projects(["alpha"]), [])

    def test_on_cycle_callback_receives_every_report(self):
        self.brain.submit_goal("alpha", "План", use_model=False)
        runtime = BrainRuntime(self.brain, interval_sec=0)
        collected = []
        runtime.run_forever(["alpha"], max_cycles=2, on_cycle=collected.append)
        self.assertEqual([report.index for report in collected], [0, 1])
        self.assertEqual(collected[0].projects[0]["run"]["completed"], 2)

    def test_runtime_requires_projects_and_valid_interval(self):
        with self.assertRaises(ValueError):
            BrainRuntime(self.brain, interval_sec=-1)
        runtime = BrainRuntime(self.brain, interval_sec=0)
        with self.assertRaises(ValueError):
            runtime.run_forever([], max_cycles=1)


if __name__ == "__main__":
    unittest.main()
