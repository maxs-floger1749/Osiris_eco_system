"""Bounded unattended runtime: time budget, stop file, signals, audit."""
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.runtime import BrainRuntime  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]


class FakeClock:
    """A clock whose time only moves when the loop sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(float(seconds), 0.0)


class BoundedRuntimeTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.db = self.dir / "brain.db"
        self.brain = support.make_brain(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def _runtime_events(self, event_type=None):
        with sqlite3.connect(self.db) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute(
                "SELECT event_type, payload_json FROM brain_events "
                "WHERE event_type LIKE 'runtime_%' ORDER BY sequence").fetchall()
        events = [(row["event_type"], json.loads(row["payload_json"])) for row in rows]
        if event_type:
            events = [item for item in events if item[0] == event_type]
        return events

    def test_the_runtime_captures_the_fleet_series_when_asked(self):
        clock = FakeClock()
        runtime = BrainRuntime(self.brain, interval_sec=0.0, clock=clock,
                               sleep=lambda seconds: clock.sleep(seconds),
                               snapshot_every_sec=0.0)
        runtime.run_forever(["alpha"], max_cycles=2)
        self.assertEqual(runtime.snapshots_captured, 2)
        self.assertEqual(runtime.status()["snapshot_error"], "")
        from implementations.brain import monitoring
        self.assertEqual(monitoring.captures_status(self.brain)["count"], 2)

    def test_the_capture_interval_is_respected(self):
        clock = FakeClock()
        runtime = BrainRuntime(self.brain, interval_sec=0.0, clock=clock,
                               sleep=lambda seconds: clock.sleep(seconds),
                               snapshot_every_sec=3600.0)
        runtime.run_forever(["alpha"], max_cycles=3)
        self.assertEqual(runtime.snapshots_captured, 1)

    def test_captures_are_off_by_default(self):
        clock = FakeClock()
        runtime = BrainRuntime(self.brain, interval_sec=0.0, clock=clock,
                               sleep=lambda seconds: clock.sleep(seconds))
        runtime.run_forever(["alpha"], max_cycles=2)
        self.assertEqual(runtime.snapshots_captured, 0)
        self.assertIsNone(runtime.status()["snapshot_every_sec"])

    def test_a_failing_capture_does_not_stop_the_loop(self):
        from implementations.brain import monitoring
        original = monitoring.capture

        def broken(*_args, **_kwargs):
            raise RuntimeError("disk full")

        monitoring.capture = broken
        try:
            clock = FakeClock()
            runtime = BrainRuntime(self.brain, interval_sec=0.0, clock=clock,
                                   sleep=lambda seconds: clock.sleep(seconds),
                                   snapshot_every_sec=0.0)
            reports = runtime.run_forever(["alpha"], max_cycles=2)
        finally:
            monitoring.capture = original
        self.assertEqual(len(reports), 2)
        self.assertEqual(runtime.snapshots_captured, 0)
        self.assertIn("disk full", runtime.status()["snapshot_error"])

    def test_the_start_event_records_the_capture_setting(self):
        clock = FakeClock()
        runtime = BrainRuntime(self.brain, interval_sec=0.0, clock=clock,
                               sleep=lambda seconds: clock.sleep(seconds),
                               snapshot_every_sec=0.0)
        runtime.run_forever(["alpha"], max_cycles=1)
        started = self._runtime_events("runtime_started")[-1][1]
        self.assertEqual(started["snapshot_every_sec"], 0.0)

    def test_a_time_budget_ends_the_loop(self):
        clock = FakeClock()
        runtime = BrainRuntime(self.brain, interval_sec=2.0, clock=clock,
                               sleep=lambda seconds: clock.sleep(seconds))
        reports = runtime.run_forever(["alpha"], max_cycles=100, max_seconds=5)
        self.assertEqual(runtime.stop_reason, "max_seconds")
        self.assertEqual(len(reports), 3)
        self.assertEqual(runtime.status()["cycles"], 3)
        self.assertEqual(runtime.status()["stop_reason"], "max_seconds")

    def test_a_stop_file_ends_the_loop_after_one_cycle(self):
        stop_file = self.dir / "stop"
        runtime = BrainRuntime(self.brain, interval_sec=0, stop_file=stop_file)
        reports = runtime.run_forever(
            ["alpha"], max_cycles=10,
            on_cycle=lambda report: stop_file.write_text("stop"))
        self.assertEqual(len(reports), 1)
        self.assertEqual(runtime.stop_reason, "stop_file")
        self.assertTrue(runtime.status()["stop_requested"])

    def test_an_exit_hint_is_visible_from_the_start(self):
        stop_file = self.dir / "stop"
        stop_file.write_text("stop")
        runtime = BrainRuntime(self.brain, interval_sec=0, stop_file=stop_file)
        reports = runtime.run_forever(["alpha"], max_cycles=10)
        self.assertEqual(reports, [])
        self.assertEqual(runtime.stop_reason, "stop_file")
        self.assertTrue(runtime.status()["stop_requested"])

    def test_stop_before_the_first_cycle_honours_the_signal(self):
        runtime = BrainRuntime(self.brain, interval_sec=0)
        runtime.stop()
        self.assertEqual(runtime.run_forever(["alpha"], max_cycles=5), [])
        self.assertEqual(runtime.stop_reason, "stopped")

    def test_the_loop_is_audited_start_cycle_stop(self):
        runtime = BrainRuntime(self.brain, interval_sec=0)
        runtime.run_forever(["alpha"], max_cycles=2)
        started = self._runtime_events("runtime_started")
        cycles = self._runtime_events("runtime_cycle")
        stopped = self._runtime_events("runtime_stopped")
        self.assertEqual(len(started), 1)
        self.assertEqual(started[0][1]["projects"], ["alpha"])
        self.assertEqual([payload["index"] for _, payload in cycles], [0, 1])
        self.assertEqual(cycles[0][1]["projects"][0]["skipped"], "idle")
        self.assertEqual(len(stopped), 1)
        self.assertEqual(stopped[0][1]["reason"], "max_cycles")
        self.assertEqual(stopped[0][1]["cycles"], 2)
        self.assertTrue(self.brain.store.verify_audit_chain())

    def test_cycle_audit_can_be_turned_off(self):
        runtime = BrainRuntime(self.brain, interval_sec=0, cycle_audit=False)
        runtime.run_forever(["alpha"], max_cycles=2)
        self.assertEqual(self._runtime_events("runtime_cycle"), [])
        self.assertEqual(len(self._runtime_events("runtime_stopped")), 1)

    def test_runtime_events_do_not_disturb_reconciliation(self):
        self.brain.submit_goal("alpha", "План", use_model=False)
        BrainRuntime(self.brain, interval_sec=0).run_forever(["alpha"], max_cycles=2)
        from implementations.brain.replay import reconcile
        report = reconcile(self.brain.store, "alpha")
        self.assertTrue(report["ok"], report)
        self.assertEqual(report["unknown_events"], 0)

    def test_a_negative_time_budget_is_rejected(self):
        runtime = BrainRuntime(self.brain, interval_sec=0)
        with self.assertRaises(ValueError):
            runtime.run_forever(["alpha"], max_seconds=-1)


class WorkCommandTestCase(unittest.TestCase):
    """The CLI loop must stop on request and say why it stopped."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.db = self.dir / "brain.db"

    def tearDown(self):
        self.temp.cleanup()

    def _env(self):
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        return env

    def _init(self):
        subprocess.run([sys.executable, "-m", "implementations.brain", "--db",
                        str(self.db), "--offline", "init", "alpha"],
                       check=True, capture_output=True, env=self._env())

    def test_the_loop_stops_on_sigterm_and_records_why(self):
        self._init()
        process = subprocess.Popen(
            [sys.executable, "-m", "implementations.brain", "--db", str(self.db),
             "--offline", "work", "alpha", "--interval", "0.05", "--cycles", "10000"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self._env())
        try:
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                with sqlite3.connect(self.db) as db:
                    seen = db.execute(
                        "SELECT COUNT(*) FROM brain_events "
                        "WHERE event_type='runtime_cycle'").fetchone()[0]
                if seen >= 2:
                    break
                time.sleep(0.05)
            self.assertGreaterEqual(seen, 2)
            process.send_signal(signal.SIGTERM)
            stdout, stderr = process.communicate(timeout=30)
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate()
        self.assertEqual(process.returncode, 0, stderr.decode())
        payload = json.loads(stdout)
        self.assertEqual(payload["status"]["stop_reason"], "stopped")
        self.assertGreaterEqual(payload["status"]["cycles"], 2)
        with sqlite3.connect(self.db) as db:
            reason = db.execute(
                "SELECT payload_json FROM brain_events "
                "WHERE event_type='runtime_stopped'").fetchone()[0]
        self.assertEqual(json.loads(reason)["reason"], "stopped")

    def test_the_loop_stops_at_its_time_budget(self):
        self._init()
        started = time.monotonic()
        result = subprocess.run(
            [sys.executable, "-m", "implementations.brain", "--db", str(self.db),
             "--offline", "work", "alpha", "--interval", "0.05", "--cycles", "10000",
             "--seconds", "0.2"],
            capture_output=True, env=self._env(), timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        self.assertLess(time.monotonic() - started, 60)
        payload = json.loads(result.stdout)
        self.assertEqual(payload["status"]["stop_reason"], "max_seconds")


if __name__ == "__main__":
    unittest.main()
