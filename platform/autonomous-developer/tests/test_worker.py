import tempfile
import unittest
from pathlib import Path

from osiris_autonomous_developer.store import StateStore
from osiris_autonomous_developer.worker import LeaseBoundWorker


class LeaseBoundWorkerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / "state.sqlite3")
        self.store.add_task("WORKER-001", "Stage a bounded change")
        self.store.set_enabled(True)

    def tearDown(self):
        self.temp.cleanup()

    def test_worker_stages_only_allowlisted_changes_in_disposable_workspace(self):
        worker = LeaseBoundWorker(self.store, "worker-test", lease_seconds=30)
        staged = worker.stage_next(
            allowed_paths={"src/app.py"},
            source_files={"src/app.py": "VALUE = 1\n"},
            updates={"src/app.py": "VALUE = 2\n"},
        )
        self.assertIsNotNone(staged)
        try:
            self.assertEqual(staged.changed_paths, ("src/app.py",))
            self.assertEqual(staged.workspace.read_text("src/app.py"), "VALUE = 2\n")
            self.assertEqual(self.store.next_queued_task(), None)
            with self.store._connect() as db:
                status = db.execute("SELECT status FROM tasks WHERE task_id=?",
                                    ("WORKER-001",)).fetchone()["status"]
            self.assertEqual(status, "in_progress")
        finally:
            staged.close()

    def test_worker_does_not_claim_when_kill_switch_is_off(self):
        self.store.set_enabled(False)
        worker = LeaseBoundWorker(self.store, "worker-test")
        with self.assertRaises(PermissionError):
            worker.stage_next(allowed_paths={"src/app.py"},
                              source_files={"src/app.py": "x"},
                              updates={"src/app.py": "y"})

    def test_worker_rejects_patch_outside_allowlist(self):
        worker = LeaseBoundWorker(self.store, "worker-test")
        with self.assertRaises(PermissionError):
            worker.stage_next(allowed_paths={"src/app.py"},
                              source_files={"src/app.py": "x"},
                              updates={"secrets.txt": "bad"})
        self.assertEqual(self.store.next_queued_task()["task_id"], "WORKER-001")


if __name__ == "__main__":
    unittest.main()
