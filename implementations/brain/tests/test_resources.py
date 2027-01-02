"""Resource monitoring and fail-closed preflight gating."""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

import support  # noqa: E402
from implementations.brain.resources import (  # noqa: E402
    DISK_CRITICAL_PERCENT,
    DISK_WARN_PERCENT,
    ResourceBlocked,
    ResourceSnapshot,
    _memory_from_proc,
    _probe_load,
    preflight,
    snapshot,
)
from implementations.brain.runtime import BrainRuntime  # noqa: E402

GIB = 1024 ** 3


def _probes(disk_used_percent=10.0, memory_used_percent=10.0, load=0.5,
            cores=4, total=100 * GIB):
    free = total * (100 - disk_used_percent) / 100
    memory_total = 16 * GIB
    available = memory_total * (100 - memory_used_percent) / 100
    return {
        "disk_usage": lambda path: (total, total - free, free),
        "memory_probe": lambda: (memory_total, available),
        "load_probe": lambda: (load, load, load),
        "cpu_count": lambda: cores,
    }


class SnapshotTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.tmp.name) / "brain.db"
        self.db.write_bytes(b"x" * 2048)

    def tearDown(self):
        self.tmp.cleanup()

    def test_healthy_host_is_ok_and_reports_the_database_size(self):
        current = snapshot(self.db, **_probes())
        self.assertEqual(current.status, "ok")
        self.assertEqual(current.warnings, ())
        self.assertEqual(current.db_bytes, 2048)
        self.assertEqual(current.cpu_count, 4)
        self.assertAlmostEqual(current.load_per_cpu, 0.125)
        self.assertIn("thresholds", current.to_dict())

    def test_disk_pressure_degrades_and_critical_pressure_blocks(self):
        degraded = snapshot(self.db, **_probes(disk_used_percent=DISK_WARN_PERCENT))
        self.assertEqual(degraded.status, "degraded")
        self.assertIn("disk", degraded.warnings[0])
        preflight(degraded)

        critical = snapshot(self.db, **_probes(disk_used_percent=DISK_CRITICAL_PERCENT))
        self.assertEqual(critical.status, "critical")
        with self.assertRaises(ResourceBlocked):
            preflight(critical)

    def test_memory_and_load_pressure_are_detected(self):
        memory = snapshot(self.db, **_probes(memory_used_percent=90.0))
        self.assertEqual(memory.status, "degraded")
        self.assertIn("memory", memory.warnings[0])

        load = snapshot(self.db, **_probes(load=9.0, cores=4))
        self.assertEqual(load.status, "degraded")
        self.assertIn("load", load.warnings[0])

        overloaded = snapshot(self.db, **_probes(load=20.0, cores=4))
        self.assertEqual(overloaded.status, "critical")

    def test_unknown_memory_probe_is_tolerated(self):
        probes = _probes()
        probes["memory_probe"] = lambda: (0, 0)
        current = snapshot(self.db, **probes)
        self.assertEqual(current.memory_used_percent, 0.0)
        self.assertEqual(current.status, "ok")

    def test_meminfo_parser_reads_kib_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "meminfo"
            path.write_text("MemTotal:       1000 kB\nMemAvailable:    250 kB\n",
                            encoding="utf-8")
            self.assertEqual(_memory_from_proc(str(path)), (1000 * 1024, 250 * 1024))
            self.assertEqual(_memory_from_proc(str(pathlib.Path(tmp) / "missing")),
                             (0, 0))

    def test_snapshot_of_a_missing_database_reports_zero_bytes(self):
        current = snapshot(pathlib.Path(self.tmp.name) / "absent.db", **_probes())
        self.assertEqual(current.db_bytes, 0)


class MissingLoadAverageTestCase(unittest.TestCase):
    """Android and Windows do not expose ``os.getloadavg``; the Brain must still run."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.tmp.name) / "brain.db"

    def tearDown(self):
        self.tmp.cleanup()

    def test_probe_refuses_clearly_when_the_platform_has_no_load_average(self):
        with mock.patch.object(sys.modules["os"], "getloadavg", None, create=True):
            with self.assertRaises(OSError):
                _probe_load()

    def test_snapshot_without_load_average_reports_zero_load(self):
        probes = _probes(load=0.0)
        probes.pop("load_probe")
        with mock.patch.object(sys.modules["os"], "getloadavg", None, create=True):
            current = snapshot(self.db, **probes)
        self.assertEqual(current.status, "ok")
        self.assertEqual(current.load_1m, 0.0)
        self.assertEqual(current.load_per_cpu, 0.0)


class RuntimePreflightTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(pathlib.Path(self.tmp.name) / "brain.db")
        self.brain.ensure_project("alpha")

    def tearDown(self):
        self.tmp.cleanup()

    def test_metrics_expose_resources(self):
        metrics = self.brain.metrics("alpha")
        self.assertIn("resources", metrics)
        self.assertIn(metrics["resources"]["status"], ("ok", "degraded", "critical"))

    def test_cycle_runs_work_when_resources_are_healthy(self):
        runtime = BrainRuntime(self.brain,
                               preflight=lambda: self.brain.preflight(**_probes()))
        report = runtime.run_once(["alpha"], index=1)
        self.assertEqual(report.resources["status"], "ok")
        self.assertEqual(report.projects, [{"project_id": "alpha",
                                            "skipped": "idle",
                                            "tasks": self.brain.store.task_counts("alpha")}])

    def test_cycle_starts_no_work_when_resources_are_critical(self):
        self.brain.store.add_task("alpha", "t1", kind="status_report", title="queued")
        runtime = BrainRuntime(self.brain, preflight=lambda: self.brain.preflight(
            **_probes(disk_used_percent=DISK_CRITICAL_PERCENT)))
        report = runtime.run_once(["alpha"], index=2)
        self.assertEqual(report.resources["status"], "critical")
        self.assertIn("blocked", report.resources)
        self.assertEqual(report.projects[0]["skipped"], "resources")
        self.assertEqual(self.brain.store.task_counts("alpha")["queued"], 1)
        self.assertEqual(self.brain.store.task_counts("alpha")["completed"], 0)

    def test_broken_probe_does_not_stop_the_cycle(self):
        def explode():
            raise RuntimeError("probe failed")

        runtime = BrainRuntime(self.brain, preflight=explode)
        report = runtime.run_once(["alpha"], index=3)
        self.assertEqual(report.resources["status"], "unknown")
        self.assertEqual(report.projects[0]["skipped"], "idle")

    def test_snapshot_serialises_without_private_state(self):
        value = ResourceSnapshot(disk_total_bytes=100, disk_free_bytes=50,
                                 memory_total_bytes=200, memory_available_bytes=100,
                                 cpu_count=2, load_1m=1.0, db_bytes=10)
        payload = value.to_dict()
        self.assertEqual(payload["disk_used_percent"], 50.0)
        self.assertEqual(payload["memory_used_percent"], 50.0)
        self.assertEqual(payload["load_per_cpu"], 0.5)
        self.assertEqual(payload["status"], "ok")


if __name__ == "__main__":
    unittest.main()
