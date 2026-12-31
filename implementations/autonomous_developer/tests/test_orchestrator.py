import tempfile
import unittest
from pathlib import Path

from osiris_autonomous_developer.orchestrator import Orchestrator, StagingRequest
from osiris_autonomous_developer.store import StateStore


class OrchestratorCycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / "state.sqlite3")
        self.store.add_task("TASK-1", "Stage a documentation fix")

    def tearDown(self):
        self.temp.cleanup()

    def status_of(self, task_id):
        with self.store._connect() as db:
            return db.execute("SELECT status FROM tasks WHERE task_id=?",
                              (task_id,)).fetchone()["status"]

    def test_disabled_kill_switch_stops_the_cycle(self):
        result = Orchestrator(self.store).run_one_cycle()
        self.assertEqual(result.status, "stopped")
        self.assertEqual(self.status_of("TASK-1"), "queued")

    def test_idle_when_queue_is_empty(self):
        self.store.set_enabled(True)
        self.store.set_task_status("TASK-1", "completed")
        result = Orchestrator(self.store).run_one_cycle()
        self.assertEqual(result.status, "idle")

    def test_missing_adapter_blocks_instead_of_looping(self):
        self.store.set_enabled(True)
        result = Orchestrator(self.store).run_one_cycle()
        self.assertEqual(result.status, "blocked")
        self.assertEqual(self.status_of("TASK-1"), "blocked")
        self.assertTrue(self.store.verify_audit_chain())
        events = [event["event_type"] for event in self.store.audit_events()]
        self.assertIn("task_lease_finished", events)

    def test_staging_provider_stages_validated_files_and_blocks_for_review(self):
        self.store.set_enabled(True)

        def provider(task):
            return StagingRequest(
                allowed_paths=frozenset({"docs/guide.md"}),
                source_files={"docs/guide.md": "old\n"},
                updates={"docs/guide.md": "new content\n"},
            )

        result = Orchestrator(self.store, staging_provider=provider).run_one_cycle()
        self.assertEqual(result.status, "staged")
        self.assertIn("docs/guide.md", result.message)
        self.assertEqual(self.status_of("TASK-1"), "blocked")

    def test_unsafe_staging_request_requeues_the_task(self):
        self.store.set_enabled(True)

        def provider(task):
            return StagingRequest(
                allowed_paths=frozenset({"docs/guide.md"}),
                source_files={"docs/guide.md": "old\n"},
                updates={"docs/other.md": "escape\n"},
            )

        orchestrator = Orchestrator(self.store, staging_provider=provider)
        with self.assertRaises(PermissionError):
            orchestrator.run_one_cycle()
        self.assertEqual(self.status_of("TASK-1"), "queued")

    def test_invalid_provider_output_is_rejected(self):
        self.store.set_enabled(True)
        orchestrator = Orchestrator(self.store, staging_provider=lambda task: None)
        with self.assertRaises(TypeError):
            orchestrator.run_one_cycle()


if __name__ == "__main__":
    unittest.main()
