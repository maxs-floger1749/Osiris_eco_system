import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.spec import SpecError, draft_items  # noqa: E402

GOAL = ("Собрать манипулятор с вылетом 45 см. Сначала разработать крепление,"
        " затем собрать узел. Не превышать бюджет 100000 рублей.")


class DraftItemsTestCase(unittest.TestCase):
    def test_a_goal_becomes_requirements_constraints_and_milestones(self):
        items = draft_items(GOAL)
        kinds = [item["kind"] for item in items]
        self.assertEqual(kinds.count("requirement"), 1)
        self.assertEqual(kinds.count("acceptance_criterion"), 1)
        self.assertEqual(kinds.count("constraint"), 1)
        self.assertEqual(kinds.count("milestone"), 1)
        keys = [item["key"] for item in items]
        self.assertEqual(len(keys), len(set(keys)))
        criterion = [item for item in items
                     if item["kind"] == "acceptance_criterion"][0]
        self.assertEqual(criterion["ref"], "r1")

    def test_every_requirement_gets_a_criterion(self):
        items = draft_items("Сделать A. Сделать B без воды. Сделать C")
        requirements = [item for item in items if item["kind"] == "requirement"]
        criteria = [item for item in items if item["kind"] == "acceptance_criterion"]
        self.assertEqual(len(requirements), len(criteria))
        self.assertEqual({item["ref"] for item in criteria},
                         {item["key"] for item in requirements})

    def test_a_constraint_keeps_its_limit_text(self):
        items = draft_items("Работать не более 45 минут")
        constraint = [item for item in items if item["kind"] == "constraint"][0]
        self.assertIn("45", constraint["title"])

    def test_an_empty_goal_is_refused(self):
        with self.assertRaises(SpecError):
            draft_items("   ")
        with self.assertRaises(SpecError):
            draft_items(".")

    def test_a_very_long_goal_is_refused_rather_than_truncated(self):
        with self.assertRaises(SpecError):
            draft_items("; ".join(f"Пункт {index}" for index in range(80)))

    def test_a_single_clause_goal_still_becomes_a_requirement(self):
        items = draft_items("Починить насос")
        self.assertEqual([item["kind"] for item in items],
                         ["requirement", "acceptance_criterion"])


class SpecWorkshopTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.store.create_project("arm", "Arm")
        self.brain.store.create_project("other", "Other")

    def tearDown(self):
        self.temp.cleanup()

    def applied(self, goal=GOAL):
        draft = self.brain.draft_spec("arm", goal)
        return self.brain.apply_spec("arm", draft["draft_id"])

    # ------------------------------------------------------------- drafting
    def test_a_draft_is_stored_with_its_goal_and_is_editable(self):
        draft = self.brain.draft_spec("arm", GOAL)
        self.assertEqual(draft["status"], "draft")
        self.assertEqual(draft["goal"], GOAL)
        self.assertEqual(len(draft["goal_sha256"]), 64)
        self.assertEqual(self.brain.spec_drafts("arm")[0]["draft_id"],
                         draft["draft_id"])

    def test_a_draft_can_be_retitled_dropped_and_extended(self):
        draft = self.brain.draft_spec("arm", GOAL)
        edited = self.brain.edit_spec_draft(
            "arm", draft["draft_id"],
            update={"r1": {"title": "Собрать манипулятор с вылетом 45 см"}},
            drop=["m1"],
            add=[{"key": "c9", "kind": "constraint",
                  "title": "Работать только от 12 В"}])
        titles = [item["title"] for item in edited["items"]]
        self.assertIn("Собрать манипулятор с вылетом 45 см", titles)
        self.assertNotIn("m1", [item["key"] for item in edited["items"]])
        self.assertIn("c9", [item["key"] for item in edited["items"]])

    def test_an_edit_that_breaks_the_rules_is_refused(self):
        draft = self.brain.draft_spec("arm", GOAL)
        cases = (
            {"drop": ["nope"]},
            {"update": {"nope": {"title": "x"}}},
            {"update": {"r1": {"unknown_field": "x"}}},
            {"update": {"r1": {"title": "   "}}},
            {"add": [{"kind": "requirement"}]},
            {"add": [{"kind": "nonsense", "title": "x"}]},
            {"add": [{"key": "r1", "kind": "requirement", "title": "dup"}]},
            {"add": [{"key": "z", "kind": "acceptance_criterion", "title": "x",
                      "ref": "ghost"}]},
        )
        for changes in cases:
            with self.assertRaises(SpecError, msg=str(changes)):
                self.brain.edit_spec_draft("arm", draft["draft_id"], **changes)

    # -------------------------------------------------------------- applying
    def test_applying_writes_the_specification_once(self):
        draft = self.brain.draft_spec("arm", GOAL)
        applied = self.brain.apply_spec("arm", draft["draft_id"])
        self.assertEqual(applied["status"], "applied")
        self.assertEqual(len(applied["spec_ids"]), len(draft["items"]))
        requirements = self.brain.memory.list_spec("arm", kind="requirement")
        criteria = self.brain.memory.list_spec("arm", kind="acceptance_criterion")
        constraints = self.brain.memory.list_spec("arm", kind="constraint")
        self.assertEqual(len(requirements), 1)
        self.assertEqual(len(criteria), 1)
        self.assertEqual(len(constraints), 1)
        self.assertEqual(str(criteria[0]["ref"]), "r1")
        with self.assertRaises(SpecError):
            self.brain.apply_spec("arm", draft["draft_id"])

    def test_an_applied_draft_cannot_be_edited(self):
        applied = self.applied()
        with self.assertRaises(SpecError) as caught:
            self.brain.edit_spec_draft("arm", applied["draft_id"], drop=["r1"])
        self.assertIn("applied", str(caught.exception))

    def test_dropping_a_requirement_alone_is_refused(self):
        draft = self.brain.draft_spec("arm", GOAL)
        with self.assertRaises(SpecError) as caught:
            self.brain.edit_spec_draft("arm", draft["draft_id"], drop=["r1"])
        self.assertIn("unknown item r1", str(caught.exception))

    def test_a_draft_without_a_requirement_is_not_applied(self):
        draft = self.brain.draft_spec("arm", GOAL)
        self.brain.edit_spec_draft("arm", draft["draft_id"], drop=["r1", "a1"])
        with self.assertRaises(SpecError) as caught:
            self.brain.apply_spec("arm", draft["draft_id"])
        self.assertIn("requirement", str(caught.exception))

    # ------------------------------------------------------------ evaluating
    def test_a_criterion_is_met_only_from_real_evidence(self):
        applied = self.applied()
        criterion_id = applied["spec_ids"]["a1"]

        with self.assertRaises(SpecError):
            self.brain.satisfy_criterion("arm", criterion_id, evidence={})
        with self.assertRaises(SpecError):
            self.brain.satisfy_criterion("arm", criterion_id,
                                         evidence={"kind": "wish", "id": 1})
        with self.assertRaises(SpecError) as caught:
            self.brain.satisfy_criterion("arm", criterion_id,
                                         evidence={"kind": "task", "id": "ghost"})
        self.assertIn("no task ghost", str(caught.exception))

        outcome = self.brain.submit_and_run("arm", "Подготовить узел")
        self.assertEqual(outcome["run"]["completed"], 2)
        task_id = [task["task_id"] for task in self.brain.store.list_tasks("arm")
                   if task["status"] == "completed"][0]
        met = self.brain.satisfy_criterion("arm", criterion_id,
                                           evidence={"kind": "task", "id": task_id})
        self.assertEqual(met["status"], "met")
        self.assertIn(f"task:{task_id}", met["evidence"])

    def test_a_queued_task_and_a_failing_scenario_are_not_evidence(self):
        applied = self.applied()
        criterion_id = applied["spec_ids"]["a1"]
        self.brain.store.add_task("arm", "waiting", "analysis", "Ожидает")
        with self.assertRaises(SpecError) as caught:
            self.brain.satisfy_criterion("arm", criterion_id,
                                         evidence={"kind": "task", "id": "waiting"})
        self.assertIn("not completed", str(caught.exception))

        failing = self.brain.run_scenario("arm", {
            "name": "failing",
            "steps": [{"id": "a", "adapter": "units",
                       "parameters": {"expression": "1 m", "value": "1 m"}}],
            "expect": [{"step": "a", "output": "value", "equals": 2.0}]})
        with self.assertRaises(SpecError) as caught:
            self.brain.satisfy_criterion(
                "arm", criterion_id,
                evidence={"kind": "scenario", "id": failing["scenario_run_id"]})
        self.assertIn("did not pass", str(caught.exception))

    def test_an_artifact_and_a_scenario_can_be_evidence(self):
        applied = self.applied()
        criterion_id = applied["spec_ids"]["a1"]
        pass_ = self.brain.run_scenario("arm", {
            "name": "passing",
            "steps": [{"id": "a", "adapter": "units",
                       "parameters": {"expression": "1 m", "value": "1 m"}}],
            "expect": [{"step": "a", "output": "value", "equals": 1.0}]})
        recorded = self.brain.satisfy_criterion(
            "arm", criterion_id,
            evidence={"kind": "scenario", "id": pass_["scenario_run_id"]})
        self.assertEqual(recorded["status"], "met")
        self.assertIn("scenario:", recorded["evidence"])

        artifact_id = self.brain.memory.remember("готово", kind="artifact",
                                                project_id="arm")
        other = self.applied("Сделать вторую вещь")
        criterion_two = other["spec_ids"]["a1"]
        with_artifact = self.brain.satisfy_criterion(
            "arm", criterion_two,
            evidence={"kind": "artifact", "id": artifact_id})
        self.assertEqual(with_artifact["status"], "met")

    def test_a_verified_claim_can_be_evidence(self):
        applied = self.applied()
        criterion_id = applied["spec_ids"]["a1"]
        claim_id = self.brain.add_claim("arm", "Вылет 45 см", kind="fact")
        with self.assertRaises(SpecError) as caught:
            self.brain.satisfy_criterion("arm", criterion_id,
                                         evidence={"kind": "claim", "id": claim_id})
        self.assertIn("not verified", str(caught.exception))
        self.brain.verify_claim("arm", claim_id, by="owner",
                                evidence="Сверено с чертежом")
        verified = self.brain.satisfy_criterion(
            "arm", criterion_id, evidence={"kind": "claim", "id": claim_id})
        self.assertEqual(verified["status"], "met")

    def test_a_failed_evaluation_is_recorded_as_failed(self):
        applied = self.applied()
        criterion_id = applied["spec_ids"]["a1"]
        self.brain.submit_and_run("arm", "Проверить")
        task_id = [task["task_id"] for task in self.brain.store.list_tasks("arm")
                   if task["status"] == "completed"][0]
        failed = self.brain.satisfy_criterion(
            "arm", criterion_id, evidence={"kind": "task", "id": task_id},
            met=False, note="Артефакт не показан")
        self.assertEqual(failed["status"], "failed")
        self.assertIn("Артефакт не показан", failed["evidence"])

    def test_only_a_criterion_can_be_evaluated(self):
        applied = self.applied()
        with self.assertRaises(SpecError):
            self.brain.satisfy_criterion(
                "arm", applied["spec_ids"]["r1"],
                evidence={"kind": "task", "id": "x"})

    # ---------------------------------------------------------------- progress
    def test_progress_comes_from_criteria_not_optimism(self):
        empty = self.brain.spec_coverage("arm")
        self.assertIsNone(empty["progress"])
        self.assertFalse(empty["honest"])

        applied = self.applied()
        coverage = self.brain.spec_coverage("arm")
        self.assertEqual(coverage["criteria"], 1)
        self.assertEqual(coverage["pending"], 1)
        self.assertEqual(coverage["progress"], 0.0)
        self.assertFalse(coverage["honest"])

        self.brain.submit_and_run("arm", "Сделать узел")
        task_id = [task["task_id"] for task in self.brain.store.list_tasks("arm")
                   if task["status"] == "completed"][0]
        self.brain.satisfy_criterion("arm", applied["spec_ids"]["a1"],
                                     evidence={"kind": "task", "id": task_id})
        coverage = self.brain.spec_coverage("arm")
        self.assertEqual(coverage["met"], 1)
        self.assertEqual(coverage["progress"], 1.0)
        self.assertTrue(coverage["honest"])

    def test_open_questions_are_reported_as_blockers(self):
        self.applied()
        question_id = self.brain.memory.ask_question(
            "arm", "Какое крепление используем?")
        coverage = self.brain.spec_coverage("arm")
        self.assertEqual(coverage["blockers"],
                         [{"id": question_id,
                           "question": "Какое крепление используем?"}])

    def test_the_report_states_progress_and_missing_evidence(self):
        self.applied()
        report = self.brain.spec_report("arm")
        self.assertIn("## Requirements", report)
        self.assertIn("## Acceptance criteria", report)
        self.assertIn("(pending)", report)
        self.assertIn("Progress: 0/1 criteria met", report)
        self.brain.memory.ask_question("arm", "Какой привод?")
        self.assertIn("## Open questions", self.brain.spec_report("arm"))

    def test_the_spec_is_project_scoped(self):
        applied = self.applied()
        self.assertEqual(self.brain.spec_drafts("other"), [])
        with self.assertRaises(KeyError):
            self.brain.get_spec_draft("other", applied["draft_id"])
        with self.assertRaises(Exception):
            self.brain.draft_spec("missing", GOAL)

    def test_the_draft_and_application_are_in_the_audit_log(self):
        applied = self.applied()
        events = [item["event_type"] for item in
                  self.brain.store.audit_events("arm")]
        self.assertIn("spec_draft_created", events)
        self.assertIn("spec_applied", events)
        recorded = [item for item in self.brain.store.audit_events("arm")
                    if item["event_type"] == "spec_applied"]
        self.assertEqual(len(recorded), 1)
        self.assertIn(applied["draft_id"], recorded[0]["payload_json"])
        self.assertTrue(self.brain.store.verify_audit_chain())


class SpecCliTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.store.create_project("arm", "Arm")

    def tearDown(self):
        self.temp.cleanup()

    def cli(self, *args):
        import contextlib
        import io

        from implementations.brain.cli import main

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--db", str(self.db), "--offline", *args])
        return code, out.getvalue().strip(), err.getvalue().strip()

    def test_a_goal_becomes_a_report_from_the_shell(self):
        code, body, err = self.cli("spec", "arm", "--goal", GOAL)
        self.assertEqual(code, 0, err)
        draft = json.loads(body)
        draft_id = draft["draft_id"]
        code, body, err = self.cli("spec", "arm", "--draft",
                                   draft_id, "--retitle", "r1=Собрать манипулятор")
        self.assertEqual(code, 0, err)
        code, body, err = self.cli("spec", "arm", "--apply", draft_id)
        self.assertEqual(code, 0, err)
        applied = json.loads(body)
        code, body, err = self.cli("spec", "arm", "--markdown")
        self.assertEqual(code, 0, err)
        self.assertIn("Собрать манипулятор", body)
        self.assertEqual(applied["status"], "applied")
        code, body, err = self.cli("spec", "arm", "--coverage")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(body)["criteria"], 1)

    def test_a_bad_evidence_flag_exits_non_zero(self):
        code, _body, err = self.cli("spec", "arm", "--criterion", "1",
                                    "--evidence", "not-json")
        self.assertEqual(code, 2, err)


if __name__ == "__main__":
    unittest.main()
