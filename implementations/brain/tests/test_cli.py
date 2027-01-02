"""Operator CLI: the documented commands must work on a real database."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from implementations.brain.cli import main  # noqa: E402


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.temp.name) / "brain.db")
        self.base = ["--offline"]

    def tearDown(self):
        self.temp.cleanup()

    def run_cli(self, *args: str) -> tuple[int, dict | list | None]:
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer), contextlib.redirect_stderr(io.StringIO()):
            code = main(["--db", self.db, *self.base, *args])
        text = buffer.getvalue().strip()
        return code, (json.loads(text) if text else None)

    def test_alerts_exit_code_follows_the_verdict(self):
        code, _ = self.run_cli("init", "demo", "--name", "Демо")
        self.assertEqual(code, 0)
        code, report = self.run_cli("alerts")
        self.assertEqual(code, 0)
        self.assertTrue(report["ok"], report["alerts"])
        self.assertEqual(report["alerts"], [])
        code, submission = self.run_cli("goal", "demo", "Подготовить план",
                                        "--no-model")
        self.assertEqual(code, 0)
        self.assertTrue(submission["task_ids"])
        code, report = self.run_cli("alerts", "--queue-seconds", "0.000001",
                                    "--strict")
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])
        self.assertEqual(report["alerts"][0]["name"], "queue_stalled")

    def test_init_goal_run_status_roundtrip(self):
        code, project = self.run_cli("init", "demo", "--name", "Демо")
        self.assertEqual(code, 0)
        self.assertEqual(project["project_id"], "demo")

        code, submission = self.run_cli("goal", "demo", "Подготовить план", "--no-model")
        self.assertEqual(code, 0)
        self.assertEqual(len(submission["task_ids"]), 2)
        self.assertFalse(submission["duplicate"])

        code, replay = self.run_cli("goal", "demo", "Подготовить план", "--no-model",
                                    "--idempotency-key", "k1")
        self.assertEqual(code, 0)
        code, replay = self.run_cli("goal", "demo", "Подготовить план", "--no-model",
                                    "--idempotency-key", "k1")
        self.assertTrue(replay["duplicate"])

        code, run = self.run_cli("run", "demo")
        self.assertEqual(code, 0)
        # two submissions (the original goal and the k1 goal) each queue two tasks
        self.assertEqual(run["completed"], 4)

        code, status = self.run_cli("status", "demo")
        self.assertEqual(code, 0)
        self.assertEqual(status["tasks"]["completed"], 4)
        self.assertTrue(status["audit_chain_valid"])

        code, metrics = self.run_cli("metrics", "demo")
        self.assertEqual(code, 0)
        self.assertTrue(metrics["audit_chain_valid"])
        self.assertIn("python", metrics["sandbox_allowlist"])

    def test_spec_commands(self):
        self.run_cli("init", "demo")
        code, record = self.run_cli("spec", "demo", "--kind", "requirement",
                                    "--title", "Работать офлайн")
        self.assertEqual(code, 0)
        self.assertEqual(record["kind"], "requirement")
        self.run_cli("spec", "demo", "--kind", "constraint", "--title", "Только stdlib")
        code, listed = self.run_cli("spec", "demo")
        self.assertEqual(len(listed["items"]), 2)
        code, updated = self.run_cli("spec", "demo", "--record-id",
                                     str(record["record_id"]), "--set-status", "met")
        self.assertEqual(updated["status"], "met")

    def test_approvals_and_pause(self):
        self.run_cli("init", "demo")
        code, paused = self.run_cli("pause", "on")
        self.assertTrue(paused["paused"])
        code, approvals = self.run_cli("approvals", "demo")
        self.assertEqual(approvals["items"], [])
        code, tasks = self.run_cli("tasks", "demo")
        self.assertEqual(tasks["items"], [])
        self.run_cli("pause", "off")

    def test_unknown_project_is_reported_not_crashed(self):
        code, _ = self.run_cli("status", "missing")
        self.assertEqual(code, 2)


    def test_calculate_evaluates_units_and_records_a_calculation_claim(self):
        self.run_cli("init", "demo")
        code, result = self.run_cli("calculate", "10 kg * 9.81 m/s^2")
        self.assertEqual(code, 0)
        self.assertAlmostEqual(result["value"], 98.1)
        self.assertEqual(result["unit"], "N")

        code, converted = self.run_cli("calculate", "3 m + 40 cm", "--to", "cm")
        self.assertEqual(code, 0)
        self.assertAlmostEqual(converted["value"], 340.0)

        code, recorded = self.run_cli("calculate", "9.81 m/s^2 * 2 s",
                                      "--project", "demo")
        self.assertEqual(code, 0)
        self.assertIn("claim_id", recorded)
        claims = self.run_cli("claim", "demo", "--kind", "calculation")[1]["claims"]
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]["method"], "brain calculate 9.81 m/s^2 * 2 s")
        self.assertIn("19.62 m/s", claims[0]["text"])

    def test_calculate_refuses_mismatched_dimensions(self):
        code, payload = self.run_cli("calculate", "3 m + 2 s")
        self.assertNotEqual(code, 0)

    def test_decision_log_reads_back_and_tracks_supersession(self):
        self.run_cli("init", "demo")
        first = self.run_cli("decision", "demo", "Use a CDN",
                             "--alternatives", "self-host")[1]["decision_id"]

        code, log = self.run_cli("decisions", "demo")
        self.assertEqual(code, 0)
        self.assertEqual(log["count"], 1)
        self.assertEqual(log["standing"], 1)
        self.assertEqual(log["items"][0]["alternatives"], "self-host")

        second = self.run_cli("decision", "demo", "Self-host the worker",
                              "--supersedes", str(first))[1]["decision_id"]
        code, log = self.run_cli("decisions", "demo", "--standing")
        self.assertEqual(code, 0)
        self.assertEqual([item["id"] for item in log["items"]], [second])

        code, log = self.run_cli("decisions", "demo")
        replaced = [item for item in log["items"] if item["id"] == first][0]
        self.assertEqual(replaced["status"], "superseded")
        self.assertEqual(replaced["superseded_by"], second)

    def test_report_clarify_decision_and_answer(self):
        self.run_cli("init", "demo")
        code, payload = self.run_cli("spec", "demo", "--kind", "milestone",
                                     "--title", "M1")
        self.assertEqual(code, 0)
        code, payload = self.run_cli("clarify", "demo")
        self.assertEqual(code, 0)
        self.assertTrue(payload["questions"])
        code, payload = self.run_cli("decision", "demo", "SQLite",
                                     "--alternatives", "Postgres")
        self.assertEqual(code, 0)
        self.assertIn("decision_id", payload)
        code, report = self.run_cli("report", "demo")
        self.assertEqual(code, 0)
        self.assertEqual(report["milestones"][0]["title"], "M1")
        self.assertEqual(report["recent_decisions"][0]["alternatives"], "Postgres")
        question_id = self.run_cli("spec", "demo", "--kind", "question",
                                   "--title", "Нужен ли Android?")[1]["record_id"]
        code, answered = self.run_cli("answer", "demo", str(question_id),
                                      "--text", "Позже")
        self.assertEqual(code, 0)
        self.assertEqual(answered["status"], "answered")

    def test_scan_secrets_reports_and_redacts(self):
        target = Path(self.db).parent / "leak.py"
        fake = "ghp_" + "Q7" * 12
        target.write_text(f"TOKEN = '{fake}'\n", encoding="utf-8")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(["--db", self.db, "--offline", "scan-secrets",
                         str(target)])
        self.assertEqual(code, 1)
        payload = json.loads(buffer.getvalue())
        self.assertFalse(payload["ok"])
        self.assertNotIn(fake, buffer.getvalue())
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(["--db", self.db, "--offline", "scan-secrets",
                         str(Path(self.db).parent / "missing.py")])
        self.assertEqual(code, 0)

    def test_tool_commands_register_list_request_and_delete(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(["--db", self.db, "--offline", "tool",
                         "--register", "cli-echo", "--description", "prints 1",
                         "--argv", "python3 -c print(1)"])
        self.assertEqual(code, 0, buffer.getvalue())
        self.assertEqual(json.loads(buffer.getvalue())["name"], "cli-echo")

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(main(["--db", self.db, "--offline", "tool"]), 0)
        self.assertEqual([item["name"] for item in json.loads(buffer.getvalue())["tools"]],
                         ["cli-echo"])

        with contextlib.redirect_stdout(io.StringIO()):
            main(["--db", self.db, "--offline", "init", "demo"])

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(main(["--db", self.db, "--offline", "tool",
                                   "--request", "cli-echo", "--project", "demo"]), 0)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(payload["status"], "pending")
        self.assertEqual(payload["details"]["payload"]["argv"],
                         ["python3", "-c", "print(1)"])

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            self.assertEqual(main(["--db", self.db, "--offline", "tool",
                                   "--delete", "cli-echo"]), 0)
        self.assertEqual(json.loads(buffer.getvalue()), {"deleted": "cli-echo"})

    def test_convert_and_claim_commands(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(["--db", self.db, "--offline", "convert", "72",
                         "km/h", "m/s"])
        self.assertEqual(code, 0)
        self.assertAlmostEqual(json.loads(buffer.getvalue())["value"], 20.0)
        self.run_cli("init", "demo")
        code, payload = self.run_cli("claim", "demo", "--add", "Проверено",
                                     "--kind", "fact")
        self.assertEqual(code, 0)
        claim_id = payload["claim_id"]
        code, payload = self.run_cli("claim", "demo")
        self.assertEqual(code, 0)
        self.assertEqual(payload["summary"]["total"], 1)
        code, payload = self.run_cli("claim", "demo", "--verify", str(claim_id),
                                     "--by", "operator", "--evidence", "тест")
        self.assertEqual(code, 0)
        self.assertTrue(payload["verified"])

    def test_budget_reports_recorded_spend(self):
        self.run_cli("init", "demo")
        code, payload = self.run_cli("budget", "demo", "--budget", "1.0")
        self.assertEqual(code, 0)
        self.assertEqual(payload["spent"]["cost"], 0.0)
        self.assertEqual(payload["remaining"], 1.0)

    def test_simulate_writes_and_verifies_a_run(self):
        run_dir = str(Path(self.db).parent / "run")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(["--db", self.db, "--offline", "simulate",
                         "--scenario", "greenfield", "--report-dir", run_dir])
        self.assertEqual(code, 0)
        payload = json.loads(buffer.getvalue())
        self.assertTrue(payload["artifacts"]["manifest"].endswith("manifest.json"))
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(["--db", self.db, "--offline", "verify-run", run_dir])
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(buffer.getvalue())["ok"])

    def test_benchmark_without_providers_fails_closed(self):
        self.run_cli("init", "demo")
        code, _ = self.run_cli("benchmark")
        self.assertEqual(code, 2)

    def test_report_markdown_is_human_readable(self):
        self.run_cli("init", "demo")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = main(["--db", self.db, *self.base, "report", "demo",
                         "--markdown"])
        self.assertEqual(code, 0)
        self.assertIn("# Отчёт: demo", buffer.getvalue())

    def test_providers_command_reports_and_resets_health(self):
        code, payload = self.run_cli("providers")
        self.assertEqual(code, 0)
        self.assertEqual(payload, {"items": {}})
        code, payload = self.run_cli("providers", "--reset")
        self.assertEqual(code, 0)
        self.assertEqual(payload, {})

    def test_worker_command_drains_the_queue(self):
        self.run_cli("init", "demo")
        self.run_cli("goal", "demo", "Проверь состояние проекта", "--no-model")
        code, output = self.run_cli("worker", "--project", "demo",
                                    "--workers", "2")
        self.assertEqual(code, 0)
        self.assertEqual(output["project_id"], "demo")
        self.assertGreaterEqual(output["completed"], 1, output)
        self.assertEqual(output["stop_reason"], "no_ready_tasks")
        _code, tasks = self.run_cli("tasks", "demo")
        self.assertTrue(all(task["status"] == "completed"
                            for task in tasks["items"]))

    def test_approve_quorum_requires_every_voter(self):
        self.run_cli("init", "demo")
        code, request = self.run_cli("approve", "demo", "ap-q", "--request",
                                     "deploy", "--quorum", "2",
                                     "--details", '{"target": "prod"}')
        self.assertEqual(code, 0)
        self.assertEqual(request["required_approvals"], 2)
        _code, first = self.run_cli("approve", "demo", "ap-q", "--by", "alice")
        self.assertEqual(first["status"], "pending")
        _code, second = self.run_cli("approve", "demo", "ap-q", "--by", "bob")
        self.assertEqual(second["status"], "approved")
        _code, votes = self.run_cli("approve", "demo", "ap-q", "--votes")
        self.assertEqual([vote["voter"] for vote in votes["votes"]],
                         ["alice", "bob"])
        code, _ = self.run_cli("approve", "demo", "ap-q", "--by", "carol")
        self.assertNotEqual(code, 0, "a third vote must be refused")


if __name__ == "__main__":
    unittest.main()
