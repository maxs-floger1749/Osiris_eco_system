"""One task with the evidence that names it, content-addressed."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.store import ProjectMismatch, TaskNotFound  # noqa: E402


class TaskExportTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        self.brain.ensure_project("lab", "Lab")
        self.brain.ensure_project("other", "Other")

    def tearDown(self):
        self.temp.cleanup()

    def a_task(self, project="lab", title="Check the pump"):
        task_id = f"t-{len(self.brain.store.list_tasks(project)) + 1}"
        self.brain.store.add_task(project, task_id, "analysis", title,
                                  {"body": "pump"})
        return task_id

    def test_the_bundle_carries_the_task_and_the_events_that_name_it(self):
        task_id = self.a_task()
        bundle = self.brain.export_task("lab", task_id)
        self.assertEqual(bundle["task"]["task_id"], task_id)
        self.assertEqual(bundle["task"]["status"], "queued")
        self.assertGreater(bundle["event_count"], 0)
        for event in bundle["events"]:
            self.assertIn(task_id, event["payload_json"])
        self.assertTrue(bundle["sha256"])
        self.assertIn("идентификатор задачи", bundle["basis"])

    def test_the_hash_is_stable_and_changes_with_the_task(self):
        task_id = self.a_task()
        first = self.brain.export_task("lab", task_id)
        second = self.brain.export_task("lab", task_id)
        self.assertEqual(first["sha256"], second["sha256"])
        self.brain.store.claim_task("lab", task_id, owner="w1")
        third = self.brain.export_task("lab", task_id)
        self.assertNotEqual(first["sha256"], third["sha256"])

    def test_a_task_from_another_project_is_refused(self):
        task_id = self.a_task("other")
        with self.assertRaises(ProjectMismatch):
            self.brain.export_task("lab", task_id)

    def test_an_unknown_task_is_refused(self):
        with self.assertRaises(TaskNotFound):
            self.brain.export_task("lab", "t-missing")

    def test_events_that_do_not_name_the_task_are_left_out(self):
        task_id = self.a_task()
        self.brain.store.add_task("lab", "t-unrelated", "analysis",
                                  "Unrelated work", {})
        bundle = self.brain.export_task("lab", task_id)
        for event in bundle["events"]:
            self.assertIn(task_id, event["payload_json"])

    def test_a_credential_in_the_payload_is_redacted_and_still_hashed(self):
        self.brain.store.add_task(
            "lab", "t-api", "command", "Call the api",
            {"body": "Authorization: Bearer sk-abcdefghijklmnopqrstuvwxyz012345"})
        task_id = "t-api"
        bundle = self.brain.export_task("lab", task_id)
        text = str(bundle)
        self.assertNotIn("sk-abcdefghijklmnopqrstuvwxyz012345", text)
        self.assertIn("redacted", text.lower())
        self.assertEqual(len(bundle["sha256"]), 64)

    def test_an_approval_bound_to_the_task_is_included(self):
        task_id = self.a_task()
        approval_id = "appr-1"
        self.brain.store.request_approval(
            "lab", approval_id, "money.spend",
            {"task_id": task_id, "amount": 10})
        bundle = self.brain.export_task("lab", task_id)
        self.assertEqual(bundle["approval_count"], 1)
        self.assertEqual(bundle["approvals"][0]["approval_id"], approval_id)

    def test_the_project_export_still_lists_every_task(self):
        self.a_task()
        self.a_task(title="Second")
        export = self.brain.export_project("lab")
        self.assertEqual(len(export["tasks"]), 2)


if __name__ == "__main__":
    unittest.main()
