"""The decision log: append-only, project-scoped, and readable after the fact."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402

from implementations.brain.memory import BrainMemory  # noqa: E402


class DecisionLogTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("alpha")
        self.brain.ensure_project("beta")
        self.memory: BrainMemory = self.brain.memory

    def tearDown(self):
        self.temp.cleanup()

    def test_a_recorded_decision_keeps_its_rationale_and_rejected_alternatives(self):
        decision_id = self.brain.record_decision(
            "alpha", "Self-host the map worker",
            reason="no CDN dependency", alternatives="CDN worker; bundler inline",
            rationale="the worker must load offline")

        entry = self.memory.get_decision("alpha", decision_id)
        self.assertEqual(entry["status"], "active")
        self.assertIsNone(entry["superseded_by"])
        self.assertEqual(entry["alternatives"], "CDN worker; bundler inline")
        self.assertEqual(entry["rationale"], "the worker must load offline")
        self.assertEqual(entry["reason"], "no CDN dependency")

    def test_the_log_is_newest_first_and_can_hide_replaced_decisions(self):
        first = self.brain.record_decision("alpha", "Use a CDN")
        second = self.brain.record_decision("alpha", "Self-host instead",
                                            supersedes=first)

        log = self.brain.decisions("alpha")
        self.assertEqual([item["id"] for item in log["items"]], [second, first])
        self.assertEqual(log["standing"], 1)

        standing = self.brain.decisions("alpha", include_superseded=False)
        self.assertEqual([item["id"] for item in standing["items"]], [second])

    def test_superseding_links_both_rows_and_is_atomic(self):
        old = self.brain.record_decision("alpha", "Use a CDN")
        new = self.brain.record_decision("alpha", "Self-host instead",
                                         supersedes=old)

        replaced = self.memory.get_decision("alpha", old)
        replacement = self.memory.get_decision("alpha", new)
        self.assertEqual(replaced["status"], "superseded")
        self.assertEqual(replaced["superseded_by"], new)
        self.assertEqual(replacement["status"], "active")

    def test_a_rejected_supersede_writes_nothing(self):
        old = self.brain.record_decision("alpha", "Use a CDN")
        self.brain.record_decision("alpha", "Self-host instead", supersedes=old)

        # `old` is already superseded, so this attempt must fail and leave no row.
        with self.assertRaises(ValueError):
            self.brain.record_decision("alpha", "Go back to the CDN", supersedes=old)
        self.assertEqual(len(self.brain.decisions("alpha")["items"]), 2)

    def test_a_decision_cannot_be_superseded_across_projects(self):
        alpha = self.brain.record_decision("alpha", "Use a CDN")

        with self.assertRaises(ValueError):
            self.brain.record_decision("beta", "Unrelated", supersedes=alpha)
        self.assertEqual(self.brain.decisions("beta")["count"], 0)
        self.assertEqual(self.memory.get_decision("alpha", alpha)["status"], "active")

    def test_an_unknown_decision_cannot_be_superseded(self):
        with self.assertRaises(KeyError):
            self.brain.record_decision("alpha", "Anything", supersedes=999)
        self.assertEqual(self.brain.decisions("alpha")["count"], 0)

    def test_an_empty_decision_is_refused(self):
        with self.assertRaises(ValueError):
            self.brain.record_decision("alpha", "   ")
        self.assertEqual(self.brain.decisions("alpha")["count"], 0)

    def test_credentials_in_a_decision_are_redacted_before_storage(self):
        decision_id = self.brain.record_decision(
            "alpha", "Use token ghp_0123456789abcdefghijABCDEFGHIJ0123456789",
            rationale="key AKIAIOSFODNN7EXAMPLE belongs to the old account")

        entry = self.memory.get_decision("alpha", decision_id)
        self.assertNotIn("ghp_0123456789abcdefghijABCDEFGHIJ0123456789", entry["decision"])
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", entry["rationale"])

    def test_reading_a_decision_log_of_an_unknown_project_fails(self):
        with self.assertRaises(Exception):
            self.brain.decisions("does-not-exist")

    def test_the_export_carries_the_decision_log(self):
        self.brain.record_decision("alpha", "Use a CDN", alternatives="self-host")

        exported = self.brain.export_project("alpha")
        decisions = exported["memory"]["decisions"]
        self.assertEqual(len(decisions), 1)
        self.assertEqual(decisions[0]["decision"], "Use a CDN")


if __name__ == "__main__":
    unittest.main()
