import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from implementations.brain.memory import BrainMemory
from implementations.brain.store import BrainStore

FAKE_GOOGLE_KEY = "AIza" + "b" * 35


class ConnectionHygieneTestCase(unittest.TestCase):
    def test_each_operation_closes_its_connection(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as temp:
            memory = BrainMemory(Path(temp) / "brain.db")
            memory.init()
            with memory._connect() as db:
                db.execute("SELECT 1")
            with self.assertRaises(sqlite3.ProgrammingError):
                db.execute("SELECT 1")


class MemoryTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.memory = BrainMemory(self.db)
        self.memory.init()
        self.store = BrainStore(self.db)
        self.store.create_project("alpha", "Alpha")
        self.store.create_project("beta", "Beta")

    def tearDown(self):
        self.temp.cleanup()

    def test_records_are_scoped_per_project(self):
        self.memory.remember("alpha fact about rockets", project_id="alpha")
        self.memory.remember("beta fact about taxes", project_id="beta")
        alpha = self.memory.recall(project_id="alpha")
        beta = self.memory.recall(project_id="beta")
        self.assertEqual(len(alpha), 1)
        self.assertEqual(len(beta), 1)
        self.assertIn("rockets", alpha[0]["content"])
        self.assertIn("taxes", beta[0]["content"])
        self.assertEqual(len(self.memory.recall(limit=10)), 2)

    def test_credentials_are_redacted_before_storage(self):
        self.memory.remember(f"token is {FAKE_GOOGLE_KEY}", project_id="alpha")
        stored = self.memory.recall(project_id="alpha")[0]["content"]
        self.assertNotIn(FAKE_GOOGLE_KEY, stored)
        self.assertIn("[REDACTED]", stored)
        decision_id = self.memory.record_decision(
            f"use {FAKE_GOOGLE_KEY}", project_id="alpha", reason="test"
        )
        exported = self.memory.export_project("alpha")
        self.assertNotIn(FAKE_GOOGLE_KEY, str(exported))
        self.assertTrue(any(row["id"] == decision_id
                            for row in exported["decisions"]))

    def test_relevance_recall_ranks_matching_memory(self):
        self.memory.remember("deploy pipeline for postgres backups", project_id="alpha")
        self.memory.remember("grocery list", project_id="alpha")
        ranked = self.memory.recall_relevant("alpha", "postgres backups")
        self.assertTrue(ranked)
        self.assertIn("postgres", ranked[0]["content"])

    def test_export_and_delete_are_project_local(self):
        self.memory.remember("alpha note", project_id="alpha")
        self.memory.remember("beta note", project_id="beta")
        exported = self.memory.export_project("alpha")
        self.assertEqual(exported["project_id"], "alpha")
        self.assertEqual(len(exported["memory"]), 1)
        deleted = self.memory.delete_project("alpha")
        self.assertEqual(deleted["memory"], 1)
        self.assertEqual(self.memory.recall(project_id="alpha"), [])
        self.assertEqual(len(self.memory.recall(project_id="beta")), 1)

    def test_decision_outcome_round_trip(self):
        decision_id = self.memory.record_decision("choose provider", project_id="alpha")
        self.memory.record_outcome(decision_id, "success", 1.0)
        row = self.memory.list_decisions("alpha")[0]
        self.assertEqual(row["outcome"], "success")
        self.assertEqual(row["actual_value"], 1.0)
        with self.assertRaises(KeyError):
            self.memory.record_outcome(999999, "success")

    def test_approval_helpers_use_the_atomic_gate(self):
        approval_id = self.memory.request_approval(
            "publish_artifact", "publish the report", project_id="alpha"
        )
        pending = self.memory.list_approvals(project_id="alpha")
        self.assertEqual([item["approval_id"] for item in pending], [approval_id])
        decided = self.store.decide_approval("alpha", approval_id, True, "reviewer")
        self.assertEqual(decided["status"], "approved")
        with self.assertRaises(KeyError):
            self.memory.request_approval("publish_artifact", "x",
                                         project_id="missing-project")

    def test_requirements_constraints_and_rejected_options(self):
        self.memory.add_requirement("alpha", "Работать офлайн")
        self.memory.add_constraint("alpha", "Только стандартная библиотека")
        rejected = self.memory.reject_option("alpha", "Docker", "тяжёлый рантайм")
        self.memory.add_requirement("beta", "Чужая цель")

        brief = self.memory.project_brief("alpha")
        self.assertEqual([row["title"] for row in brief["requirements"]],
                         ["Работать офлайн"])
        self.assertEqual([row["title"] for row in brief["constraints"]],
                         ["Только стандартная библиотека"])
        self.assertEqual([row["title"] for row in brief["rejected_options"]],
                         ["Docker"])

        updated = self.memory.set_spec_status("alpha", rejected, "revoked")
        self.assertEqual(updated["status"], "revoked")
        with self.assertRaises(ValueError):
            self.memory.set_spec_status("alpha", rejected, "active")
        with self.assertRaises(ValueError):
            self.memory.add_spec("alpha", "wish", "Любая идея")
        with self.assertRaises(KeyError):
            self.memory.set_spec_status("beta", rejected, "revoked")

        exported = self.memory.export_project("alpha")
        self.assertEqual(len(exported["specs"]), 3)
        self.assertEqual(self.memory.stats("alpha")["specs"], 3)
        self.memory.delete_project("alpha")
        self.assertEqual(self.memory.project_brief("alpha")["requirements"], [])

    def test_spec_titles_are_redacted(self):
        self.memory.add_requirement("alpha", f"Ключ {FAKE_GOOGLE_KEY}")
        stored = self.memory.list_spec("alpha")[0]["title"]
        self.assertNotIn(FAKE_GOOGLE_KEY, stored)
        with self.assertRaises(ValueError):
            self.memory.add_requirement("alpha", "   ")

    def test_stats_counts_only_the_project(self):
        self.memory.remember("one", project_id="alpha")
        self.memory.remember("two", project_id="alpha")
        self.memory.record_decision("d", project_id="alpha")
        self.assertEqual(self.memory.stats("alpha"),
                         {"memory": 2, "decisions": 1, "specs": 0})
        self.assertEqual(self.memory.stats("beta"),
                         {"memory": 0, "decisions": 0, "specs": 0})


if __name__ == "__main__":
    unittest.main()

class HybridRetrievalTestCase(unittest.TestCase):
    """Retrieval must survive inflection and typos, and stay deterministic."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.memory = BrainMemory(Path(self.temp.name) / "brain.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_an_inflected_query_finds_the_word(self):
        self.memory.remember("проверка целостности журнала аудита",
                             project_id="alpha")
        self.memory.remember("список покупок на неделю", project_id="alpha")
        ranked = self.memory.recall_relevant("alpha", "проверки журнала")
        self.assertTrue(ranked)
        self.assertIn("проверка", ranked[0]["content"])

    def test_a_typo_still_lands_near_its_word(self):
        self.memory.remember("deployment pipeline for postgres backups",
                             project_id="alpha")
        self.memory.remember("grocery list", project_id="alpha")
        ranked = self.memory.recall_relevant("alpha", "postgress backup")
        self.assertTrue(ranked)
        self.assertIn("postgres", ranked[0]["content"])

    def test_unrelated_memory_is_not_returned(self):
        self.memory.remember("grocery list", project_id="alpha")
        self.assertEqual(self.memory.recall_relevant("alpha", "kubernetes rollout"), [])

    def test_an_exact_match_outranks_a_near_match(self):
        self.memory.remember("проверка журнала: подробный отчёт", project_id="alpha")
        self.memory.remember("проверки журнала", project_id="alpha")
        ranked = self.memory.recall_relevant("alpha", "проверка журнала")
        self.assertIn("подробный", ranked[0]["content"])

    def test_ranking_is_stable_across_runs(self):
        for index in range(5):
            self.memory.remember(f"note {index} about deployment pipelines",
                                 project_id="alpha")
        first = [row["id"] for row in
                 self.memory.recall_relevant("alpha", "deployment pipeline")]
        second = [row["id"] for row in
                  self.memory.recall_relevant("alpha", "deployment pipeline")]
        self.assertEqual(first, second)
        self.assertTrue(first)

    def test_retrieval_stays_inside_the_project(self):
        self.memory.remember("deployment pipeline", project_id="alpha")
        self.memory.remember("deployment pipeline", project_id="beta")
        ranked = self.memory.recall_relevant("alpha", "deployment pipeline")
        self.assertTrue(all(row["project_id"] == "alpha" for row in ranked))

    def test_the_score_floor_is_validated(self):
        with self.assertRaises(ValueError):
            self.memory.recall_relevant("alpha", "x", min_score=2)


if __name__ == "__main__":
    unittest.main()
