"""End-to-end simulations: the Brain must pass every invariant without network."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from implementations.brain import simulation  # noqa: E402
from implementations.brain.dispatch import Dispatcher  # noqa: E402


class RunManifestTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "run"

    def tearDown(self):
        self.temp.cleanup()

    def test_manifest_is_written_next_to_the_report(self):
        report = simulation.run_scenario("greenfield", Path(self.temp.name) / "s")
        payload = {"ok": True, "scenarios": [report.to_dict()],
                   "checks_passed": len(report.checks), "checks_failed": []}
        paths = simulation.write_run(self.root, payload)
        self.assertTrue(paths["report"].is_file())
        self.assertTrue(paths["manifest"].is_file())
        manifest = json.loads(paths["manifest"].read_text(encoding="utf-8"))
        self.assertEqual(manifest["manifest_version"], simulation.MANIFEST_VERSION)
        self.assertEqual(manifest["scenarios"], ["greenfield"])
        self.assertEqual(manifest["checks_passed"], len(report.checks))
        self.assertTrue(manifest["python_version"])
        self.assertTrue(manifest["assumptions"])

    def test_stored_run_verifies(self):
        report = simulation.run_scenario("greenfield", Path(self.temp.name) / "s")
        payload = {"ok": True, "scenarios": [report.to_dict()],
                   "checks_passed": len(report.checks), "checks_failed": []}
        simulation.write_run(self.root, payload, seed=2026)
        result = simulation.verify_run(self.root)
        self.assertTrue(result["ok"], result["reasons"])
        self.assertEqual(result["manifest"]["seed"], 2026)

    def test_tampered_report_is_rejected(self):
        report = simulation.run_scenario("greenfield", Path(self.temp.name) / "s")
        payload = {"ok": True, "scenarios": [report.to_dict()],
                   "checks_passed": len(report.checks), "checks_failed": []}
        paths = simulation.write_run(self.root, payload)
        data = json.loads(paths["report"].read_text(encoding="utf-8"))
        data["ok"] = False
        paths["report"].write_text(json.dumps(data), encoding="utf-8")
        result = simulation.verify_run(self.root)
        self.assertFalse(result["ok"])
        self.assertIn("digest", " ".join(result["reasons"]))

    def test_missing_run_is_rejected(self):
        result = simulation.verify_run(self.root)
        self.assertFalse(result["ok"])
        self.assertIn("missing", " ".join(result["reasons"]))


class SimulationTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def _run(self, name):
        result = simulation.run_scenario(name, self.root / name)
        failures = [check for check in result.checks if not check.ok]
        self.assertTrue(result.ok, f"{name} failed: "
                                   f"{[(c.name, c.detail) for c in failures]}")
        return result

    def test_full_suite_passes_without_network(self):
        report = simulation.run_all(self.root / "all")
        self.assertTrue(report["ok"], report["checks_failed"])
        self.assertEqual(report["checks_failed"], [])
        self.assertGreaterEqual(report["checks_passed"], 80)
        self.assertEqual({item["scenario"] for item in report["scenarios"]},
                         set(simulation.SCENARIOS))

    def test_greenfield_runs_offline_with_dependency_order(self):
        result = self._run("greenfield")
        self.assertEqual(result.facts["completed"], 2)
        self.assertEqual(result.facts["stop_reason"], "no_ready_tasks")

    def test_diamond_branches_really_run_in_parallel(self):
        result = self._run("diamond_parallel")
        self.assertEqual(result.facts["completed"], 5)
        self.assertEqual(result.facts["statuses"], {task: "completed" for task in "abcde"})

    def test_outage_blocks_then_recovers(self):
        result = self._run("provider_outage")
        self.assertEqual(result.facts["outage"]["status"], "blocked")
        self.assertEqual(result.facts["recovery"]["completed"], 1)
        self.assertEqual(result.facts["recovery"]["requeued"], ["t1"])

    def test_approval_gate_never_runs_unapproved_commands(self):
        result = self._run("approval_gate")
        self.assertEqual(result.facts["before_approval"]["sandbox_calls"], 0)
        self.assertEqual(result.facts["after_denial"]["sandbox_calls"], 0)
        self.assertEqual(result.facts["after_approval"]["sandbox_calls"], 1)

    def test_crash_lease_is_recovered_once(self):
        result = self._run("crash_recovery")
        self.assertIn(result.facts["claimed"]["task"],
                      result.facts["recovered"]["requeued"])
        self.assertEqual(result.facts["recovered"]["attempts"], 2)

    def test_projects_stay_isolated(self):
        result = self._run("multi_project")
        self.assertEqual(result.facts["beta_spec"], ["Ограничение Beta"])

    def test_quota_parks_and_resumes_work(self):
        result = self._run("quota")
        self.assertEqual(result.facts["first_run"]["stop_reason"], "quota_exceeded")
        self.assertEqual(result.facts["resumed_run"]["completed"], 1)

    def test_verification_blocks_stub_answers(self):
        result = self._run("verification_rejects")
        self.assertEqual(result.facts["run"]["status"], "blocked")

    def test_restart_keeps_state(self):
        result = self._run("restart_continuity")
        self.assertGreater(result.facts["before"]["memory"], 0)

    def test_stress_load_finishes_every_task(self):
        result = self._run("stress_mixed")
        counts = result.facts["counts"]
        self.assertEqual(counts["completed"], 25, counts)
        self.assertEqual(counts["blocked"], 0, counts)
        self.assertEqual(result.facts["other_projects"], {"beta": 25, "gamma": 25})

    def test_unknown_scenario_is_rejected(self):
        with self.assertRaises(ValueError):
            simulation.run_scenario("does-not-exist", self.root)

    def test_harness_detects_a_serial_dispatcher(self):
        """Negative control: the parallel check must fail without parallelism."""
        original = Dispatcher.run

        def serial_run(self, project_id, max_parallel=None, **kwargs):
            return original(self, project_id, max_parallel=1, **kwargs)

        with mock.patch.object(Dispatcher, "run", serial_run):
            result = simulation.run_scenario("diamond_parallel", self.root / "serial")
        failing = {check.name for check in result.checks if not check.ok}
        self.assertFalse(result.ok)
        self.assertIn("both_branches_were_in_flight", failing)

    def test_cli_simulate_returns_json_report(self):
        from implementations.brain import cli

        with mock.patch("builtins.print") as fake_print:
            code = cli.main(["--offline", "simulate", "--scenario", "greenfield"])
        payload = json.loads(fake_print.call_args[0][0])
        self.assertEqual(code, 0)
        self.assertTrue(payload["ok"])

    def test_cli_simulate_fails_on_unknown_scenario(self):
        from implementations.brain import cli

        with mock.patch("sys.stderr"):
            code = cli.main(["--offline", "simulate", "--scenario", "nope"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
