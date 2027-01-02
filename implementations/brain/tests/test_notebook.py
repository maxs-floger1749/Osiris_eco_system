"""A chain of unit-checked calculations, saved and re-run."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.notebook import NotebookError  # noqa: E402

STEPS = [
    {"name": "mass", "expression": "2 kg", "note": "масса звена"},
    {"name": "g", "expression": "9.81 m/s^2"},
    {"name": "force", "expression": "{{mass}} * {{g}}", "note": "вес"},
    {"name": "arm", "expression": "0.4 m"},
    {"name": "torque", "expression": "{{force}} * {{arm}}", "note": "момент"},
]


class NotebookTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("arm", "Arm")

    def tearDown(self):
        self.temp.cleanup()

    def test_a_chain_reuses_earlier_results_by_name(self):
        notebook = self.brain.create_notebook("arm", "Момент привода", STEPS)
        values = {item["name"]: item["as_text"] for item in notebook["results"]}
        self.assertEqual(values["mass"], "2 kg")
        self.assertEqual(values["force"], "19.62 N")
        self.assertEqual(values["torque"], "7.848 J")
        self.assertEqual(len(notebook["steps"]), 5)
        self.assertEqual(len(notebook["sha256"]), 64)
        force = [item for item in notebook["results"]
                 if item["name"] == "force"][0]
        self.assertEqual(force["resolved"], "2 kg * 9.81 m/s^2")

    def test_a_reference_to_a_later_step_is_refused(self):
        with self.assertRaises(NotebookError) as caught:
            self.brain.create_notebook("arm", "Плохо", [
                {"name": "a", "expression": "{{b}} * 2"},
                {"name": "b", "expression": "3 kg"}])
        self.assertIn("step a refers to b", str(caught.exception))

    def test_a_dimension_mismatch_is_refused_by_step_name(self):
        with self.assertRaises(NotebookError) as caught:
            self.brain.create_notebook("arm", "Плохо", [
                {"name": "weight", "expression": "1 kg + 1 m"}])
        self.assertIn("step weight", str(caught.exception))
        self.assertIn("dimension mismatch", str(caught.exception))

    def test_a_duplicate_step_name_is_refused(self):
        with self.assertRaises(NotebookError) as caught:
            self.brain.create_notebook("arm", "Плохо", [
                {"name": "a", "expression": "1 kg"},
                {"name": "a", "expression": "2 kg"}])
        self.assertIn("defined twice", str(caught.exception))

    def test_an_empty_or_untitled_notebook_is_refused(self):
        with self.assertRaises(NotebookError):
            self.brain.create_notebook("arm", "Пусто", [])
        with self.assertRaises(NotebookError):
            self.brain.create_notebook("arm", "", STEPS)
        with self.assertRaises(NotebookError):
            self.brain.create_notebook("arm", "Без выражения",
                                       [{"name": "a", "expression": ""}])
        with self.assertRaises(NotebookError):
            self.brain.create_notebook("arm", "Плохое имя",
                                       [{"name": "a b", "expression": "1 kg"}])

    def test_a_failed_step_saves_nothing(self):
        with self.assertRaises(NotebookError):
            self.brain.create_notebook("arm", "Плохо", [
                {"name": "ok", "expression": "1 kg"},
                {"name": "bad", "expression": "1 kg + 1 m"}])
        self.assertEqual(self.brain.list_notebooks("arm"), [])

    def test_a_saved_notebook_re_runs_to_the_same_numbers(self):
        self.brain.create_notebook("arm", "Момент привода", STEPS)
        run = self.brain.run_notebook("arm", "Момент привода")
        self.assertTrue(run["reproducible"], run)
        self.assertTrue(run["hash_matches"])
        self.assertIsNone(run["error"])
        self.assertTrue(all(item["matches"] for item in run["steps"]))
        self.assertEqual([item["recomputed"] for item in run["steps"]][2],
                         "19.62 N")

    def test_a_tampered_body_is_not_reproducible(self):
        saved = self.brain.create_notebook("arm", "Момент привода", STEPS)
        document = {"steps": STEPS,
                    "results": [{"name": "mass", "as_text": "3 kg"}]}
        self.brain.store.save_notebook("arm", saved["notebook_id"],
                                      "Момент привода",
                                      json.dumps(document), saved["sha256"])
        run = self.brain.run_notebook("arm", saved["notebook_id"])
        self.assertFalse(run["hash_matches"])
        self.assertFalse(run["reproducible"])
        mismatch = [item for item in run["steps"]
                    if item["name"] == "mass"][0]
        self.assertEqual(mismatch["recorded"], "3 kg")
        self.assertEqual(mismatch["recomputed"], "2 kg")
        self.assertFalse(mismatch["matches"])

    def test_a_changed_expression_is_not_reproducible(self):
        saved = self.brain.create_notebook("arm", "Момент привода", STEPS)
        changed = [dict(step) for step in STEPS]
        changed[0]["expression"] = "5 kg"
        document = {"steps": changed,
                    "results": json.loads(
                        self.brain.store.get_notebook("arm", saved["notebook_id"]
                                                      )["body"])["results"]}
        self.brain.store.save_notebook("arm", saved["notebook_id"],
                                      "Момент привода",
                                      json.dumps(document), saved["sha256"])
        run = self.brain.run_notebook("arm", saved["notebook_id"])
        self.assertFalse(run["reproducible"])
        values = {item["name"]: item for item in run["steps"]}
        self.assertEqual(values["mass"]["recomputed"], "5 kg")
        self.assertFalse(values["mass"]["matches"])

    def test_saving_again_replaces_the_document(self):
        self.brain.create_notebook("arm", "Момент привода", STEPS,
                                   notebook_id="torque-check")
        self.brain.create_notebook("arm", "Момент привода", STEPS[:3],
                                   notebook_id="torque-check")
        shown = self.brain.notebook.get("arm", "torque-check")
        self.assertEqual(len(shown["steps"]), 3)
        self.assertEqual(len(self.brain.list_notebooks("arm")), 1)

    def test_the_markdown_table_carries_every_step_and_the_hash(self):
        saved = self.brain.create_notebook("arm", "Момент привода", STEPS)
        text = self.brain.notebook_markdown("arm", "Момент привода")
        self.assertIn("# Расчётная тетрадь: Момент привода", text)
        self.assertIn(saved["sha256"], text)
        self.assertIn("| torque | `{{force}} * {{arm}}` | 7.848 J | момент |", text)
        self.assertIn("проверкой размерности", text)

    def test_a_notebook_is_project_scoped(self):
        self.brain.ensure_project("other", "Other")
        saved = self.brain.create_notebook("arm", "Момент привода", STEPS)
        self.assertEqual(self.brain.list_notebooks("other"), [])
        with self.assertRaises(KeyError):
            self.brain.notebook.get("other", saved["notebook_id"])
        with self.assertRaises(KeyError):
            self.brain.run_notebook("other", saved["notebook_id"])
        self.assertEqual(len(self.brain.list_notebooks("arm")), 1)

    def test_the_notebook_survives_a_restart(self):
        saved = self.brain.create_notebook("arm", "Момент привода", STEPS)
        reopened = support.make_brain(self.db)
        run = reopened.run_notebook("arm", saved["notebook_id"])
        self.assertTrue(run["reproducible"])
        events = [item["event_type"]
                  for item in reopened.store.audit_events("arm")]
        self.assertIn("notebook_saved", events)
        self.assertIn("notebook_run", events)
        self.assertTrue(reopened.store.verify_audit_chain())


class NotebookCliTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"

    def tearDown(self):
        self.temp.cleanup()

    def _run(self, *args):
        import contextlib
        import io

        from implementations.brain.cli import main
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--db", str(self.db), "--offline", *args])
        return code, out.getvalue()

    def test_save_run_and_show_a_notebook(self):
        self._run("init", "arm", "--name", "Arm")
        code, out = self._run(
            "notebook", "arm", "--title", "Момент привода",
            "--step", "mass=2 kg:масса звена",
            "--step", "g=9.81 m/s^2",
            "--step", "force={{mass}} * {{g}}:вес")
        self.assertEqual(code, 0, out)
        saved = json.loads(out)
        self.assertEqual(saved["results"][2]["as_text"], "19.62 N")

        code, out = self._run("notebook", "arm", "--run", "Момент привода")
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["reproducible"])

        code, out = self._run("notebook", "arm", "--show", "Момент привода",
                              "--markdown")
        self.assertEqual(code, 0)
        self.assertIn("Расчётная тетрадь", out)

        code, out = self._run("notebook", "arm")
        self.assertEqual(code, 0)
        self.assertEqual(len(json.loads(out)), 1)

    def test_a_broken_chain_exits_two(self):
        self._run("init", "arm", "--name", "Arm")
        code, _ = self._run("notebook", "arm", "--title", "Плохо",
                            "--step", "bad=1 kg + 1 m")
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
