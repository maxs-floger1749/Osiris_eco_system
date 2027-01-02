import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.research import ResearchError  # noqa: E402

ARM_TEXT = ("Prototype arm: reach 40 cm, payload 500 g. The wrist joint uses a"
            " 12 V servo. Estimated cost is 120 EUR.")
TWIN_TEXT = ("Independent review: the prototype arm reaches 40 cm and lifts"
             " 500 g at full extension.")
SECOND_TEXT = ("A second lab reports that the arm reaches 40 cm with a 500 g"
               " load hanging from the wrist.")


class ResearchTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.store.create_project("robotics", "Robotics")
        self.brain.store.create_project("other", "Other")

    def tearDown(self):
        self.temp.cleanup()

    def source(self, text=ARM_TEXT, url="https://example.org/arm", project="robotics"):
        return self.brain.research_source(project, url, title="Arm", content=text)

    def brief(self, question="What does the arm reach?", project="robotics"):
        return self.brain.create_research_brief(project, question)

    # ---------------------------------------------------------------- sources
    def test_a_source_is_stored_redacted_with_its_hash(self):
        record = self.brain.research_source(
            "robotics", "https://example.org/secret", title="Leak",
            content="token ghp_" + "a" * 36 + " and a reach of 40 cm")
        self.assertNotIn("ghp_", record["content"])
        self.assertEqual(len(record["content_hash"]), 64)
        stored = self.brain.research_sources("robotics")
        self.assertEqual([item["source_id"] for item in stored], [record["source_id"]])
        self.assertNotIn("content", stored[0])

    def test_adding_the_same_text_twice_returns_the_same_source(self):
        first = self.source()
        second = self.source()
        self.assertEqual(first["source_id"], second["source_id"])
        self.assertEqual(len(self.brain.research_sources("robotics")), 1)

    def test_a_source_must_look_like_a_source(self):
        for url in ("", "arm.txt", "javascript:alert(1)"):
            with self.assertRaises(ResearchError):
                self.brain.research_source("robotics", url, content=ARM_TEXT)
        with self.assertRaises(ResearchError):
            self.brain.research_source("robotics", "https://x.test", content="   ")

    def test_an_oversized_source_is_refused(self):
        with self.assertRaises(ResearchError):
            self.brain.research_source("robotics", "https://x.test",
                                       content="a" * (64 * 1024 + 1))

    def test_a_source_can_be_read_from_a_file(self):
        path = Path(self.temp.name) / "arm.txt"
        path.write_text(ARM_TEXT, encoding="utf-8")
        record = self.brain.research_source("robotics", "file://arm.txt", path=path)
        self.assertIn("reach 40 cm", record["content"])
        with self.assertRaises(ResearchError):
            self.brain.research_source("robotics", "file://arm.txt",
                                       path=path, content=ARM_TEXT)

    # --------------------------------------------------------------- findings
    def test_a_quote_must_appear_in_the_source(self):
        source = self.source()
        brief = self.brief()
        with self.assertRaises(ResearchError) as caught:
            self.brain.add_research_finding(
                "robotics", brief["brief_id"], "The arm reaches 90 cm.",
                kind="sourced", quote="The arm reaches 90 cm.",
                cite=[source["source_id"]])
        self.assertIn("does not appear", str(caught.exception))
        self.assertEqual(self.brain.research_brief(
            "robotics", brief["brief_id"])["findings"], [])

    def test_a_sourced_finding_needs_a_source_and_a_quote(self):
        brief = self.brief()
        with self.assertRaises(ResearchError):
            self.brain.add_research_finding("robotics", brief["brief_id"], "claim",
                                            kind="sourced", quote="claim")
        source = self.source()
        with self.assertRaises(ResearchError):
            self.brain.add_research_finding("robotics", brief["brief_id"], "claim",
                                            kind="sourced",
                                            cite=[source["source_id"]])

    def test_a_verified_fact_needs_two_independent_sources(self):
        first = self.source()
        brief = self.brief()
        with self.assertRaises(ResearchError) as caught:
            self.brain.add_research_finding(
                "robotics", brief["brief_id"], "The arm reaches 40 cm.",
                kind="fact", quote="reach 40 cm", cite=[first["source_id"]])
        self.assertIn("two independent sources", str(caught.exception))

        same_host = self.source(text=TWIN_TEXT, url="https://example.org/review")
        with self.assertRaises(ResearchError) as caught:
            self.brain.add_research_finding(
                "robotics", brief["brief_id"], "The arm reaches 40 cm.",
                kind="fact", quote="40 cm",
                cite=[first["source_id"], same_host["source_id"]])
        self.assertIn("different sites", str(caught.exception))

        twin = self.source(text=TWIN_TEXT, url="https://review.test/arm")
        with self.assertRaises(ResearchError) as caught:
            self.brain.add_research_finding(
                "robotics", brief["brief_id"], "The arm reaches 40 cm.",
                kind="fact", quote="40 cm",
                cite=[same_host["source_id"], twin["source_id"]])
        self.assertIn("republished", str(caught.exception))

        second = self.source(text=SECOND_TEXT, url="https://review.test/arm")
        finding = self.brain.add_research_finding(
            "robotics", brief["brief_id"], "The arm reaches 40 cm.",
            kind="fact", quote="40 cm",
            cite=[first["source_id"], second["source_id"]])
        self.assertEqual(finding["confidence"], 1.0)
        self.assertEqual(sorted(finding["source_ids"]),
                         sorted([first["source_id"], second["source_id"]]))

    def test_a_quote_must_appear_in_every_cited_source(self):
        first = self.source()
        second = self.source(text="Unrelated text about batteries.",
                             url="https://review.test/arm")
        self.assertNotEqual(first["source_id"], second["source_id"])
        brief = self.brief()
        with self.assertRaises(ResearchError):
            self.brain.add_research_finding(
                "robotics", brief["brief_id"], "The arm reaches 40 cm.",
                kind="sourced", quote="reach 40 cm",
                cite=[first["source_id"], second["source_id"]])

    def test_confidence_is_capped_by_the_kind(self):
        source = self.source()
        brief = self.brief()
        sourced = self.brain.add_research_finding(
            "robotics", brief["brief_id"], "The arm reaches 40 cm.",
            kind="sourced", quote="reach 40 cm", confidence=1.0,
            cite=[source["source_id"]])
        self.assertEqual(sourced["confidence"], 0.8)
        hypothesis = self.brain.add_research_finding(
            "robotics", brief["brief_id"], "A longer arm may reach 60 cm.",
            kind="hypothesis", basis="The same servo with a longer link",
            confidence=0.99)
        self.assertEqual(hypothesis["confidence"], 0.4)
        suggestion = self.brain.add_research_finding(
            "robotics", brief["brief_id"], "Use a carbon link.",
            kind="suggestion", basis="Lower mass on the wrist")
        self.assertEqual(suggestion["confidence"], 0.2)

    def test_a_hypothesis_needs_its_basis(self):
        brief = self.brief()
        with self.assertRaises(ResearchError):
            self.brain.add_research_finding("robotics", brief["brief_id"], "Maybe 60 cm",
                                            kind="hypothesis")

    def test_a_calculation_is_recomputed_not_trusted(self):
        brief = self.brief()
        good = self.brain.add_research_finding(
            "robotics", brief["brief_id"], "The arm plus the gripper spans 45 cm",
            kind="calculation", expression="40 cm + 5 cm", value="45 cm")
        self.assertIn("0.45 m", good["method"])
        with self.assertRaises(ResearchError) as caught:
            self.brain.add_research_finding(
                "robotics", brief["brief_id"], "The arm plus the gripper spans 50 cm",
                kind="calculation", expression="40 cm + 5 cm", value="50 cm")
        self.assertIn("does not match", str(caught.exception))
        with self.assertRaises(ResearchError):
            self.brain.add_research_finding(
                "robotics", brief["brief_id"], "Nonsense", kind="calculation",
                expression="40 cm + 5 kg", value="45 cm")
        with self.assertRaises(ResearchError):
            self.brain.add_research_finding(
                "robotics", brief["brief_id"], "No expression", kind="calculation",
                value="45 cm")

    def test_an_unknown_kind_and_a_bad_brief_are_refused(self):
        brief = self.brief()
        with self.assertRaises(ResearchError):
            self.brain.add_research_finding("robotics", brief["brief_id"], "x",
                                            kind="rumour")
        with self.assertRaises(KeyError):
            self.brain.add_research_finding("robotics", "rb-000000000000", "x",
                                            kind="hypothesis", basis="why")

    # ------------------------------------------------------------------ brief
    def test_brief_confidence_is_computed_from_the_findings(self):
        source = self.source()
        brief = self.brief()
        empty = self.brain.research_brief("robotics", brief["brief_id"])
        self.assertIsNone(empty["confidence"])
        self.assertEqual(empty["findings"], [])

        self.brain.add_research_finding(
            "robotics", brief["brief_id"], "The arm reaches 40 cm.",
            kind="sourced", quote="reach 40 cm", cite=[source["source_id"]])
        self.brain.add_research_finding(
            "robotics", brief["brief_id"], "Maybe 60 cm", kind="hypothesis",
            basis="longer link")
        filled = self.brain.research_brief("robotics", brief["brief_id"])
        # (0.7 * 2 + 0.3 * 1) / 3
        self.assertAlmostEqual(filled["confidence"], 0.5667, places=4)
        self.assertEqual(filled["evidence_backed"], 1)
        self.assertEqual(filled["counts"]["hypothesis"], 1)
        self.assertEqual(filled["citations"], [source["source_id"]])

    def test_the_report_cites_the_quote_and_separates_the_guesses(self):
        source = self.source()
        brief = self.brief()
        self.brain.add_research_finding(
            "robotics", brief["brief_id"], "The arm reaches 40 cm.",
            kind="sourced", quote="reach 40 cm", cite=[source["source_id"]])
        self.brain.add_research_finding(
            "robotics", brief["brief_id"], "Maybe 60 cm", kind="hypothesis",
            basis="longer link")
        markdown = self.brain.research_report("robotics", brief["brief_id"])
        self.assertIn("# What does the arm reach?", markdown)
        self.assertIn("> reach 40 cm", markdown)
        self.assertIn(source["source_id"], markdown)
        self.assertIn("Hypotheses (not evidence)", markdown)
        self.assertLess(markdown.index("Sourced claims"),
                        markdown.index("Hypotheses (not evidence)"))

    def test_a_brief_cannot_be_read_from_another_project(self):
        brief = self.brief()
        self.source()
        with self.assertRaises(KeyError):
            self.brain.research_brief("other", brief["brief_id"])
        with self.assertRaises(KeyError):
            self.brain.add_research_finding("other", brief["brief_id"], "x",
                                            kind="hypothesis", basis="why")
        self.assertEqual(self.brain.research_briefs("other"), [])
        with self.assertRaises(Exception):
            self.brain.research_source("missing", "https://x.test", content="x")

    def test_a_source_from_another_project_cannot_be_cited(self):
        brief = self.brief()
        foreign = self.source(project="other")
        with self.assertRaises(KeyError):
            self.brain.add_research_finding(
                "robotics", brief["brief_id"], "The arm reaches 40 cm.",
                kind="sourced", quote="reach 40 cm", cite=[foreign["source_id"]])

    def test_every_step_is_written_to_the_audit_log(self):
        source = self.source()
        brief = self.brief()
        self.brain.add_research_finding(
            "robotics", brief["brief_id"], "The arm reaches 40 cm.",
            kind="sourced", quote="reach 40 cm", cite=[source["source_id"]])
        events = [item["event_type"] for item in
                  self.brain.store.audit_events("robotics")]
        for expected in ("research_source_added", "research_brief_created",
                         "research_finding_added"):
            self.assertIn(expected, events)
        self.assertTrue(self.brain.store.verify_audit_chain())


class CliResult:
    def __init__(self, returncode: int, stdout: str, stderr: str) -> None:
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class ResearchCliTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        support.make_brain(self.db).store.create_project("robotics", "Robotics")

    def tearDown(self):
        self.temp.cleanup()

    def cli(self, *args):
        import contextlib
        import io

        from implementations.brain.cli import main

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(["--db", str(self.db), "--offline", *args])
        return CliResult(code, out.getvalue().strip(), err.getvalue().strip())

    def test_a_research_brief_can_be_built_from_the_shell(self):
        source = json.loads(self.cli(
            "source", "--project", "robotics", "--url", "https://example.org/arm",
            "--text", ARM_TEXT).stdout)
        brief = json.loads(self.cli(
            "research", "--project", "robotics",
            "--question", "What does the arm reach?").stdout)
        finding = json.loads(self.cli(
            "finding", "--project", "robotics", "--brief", brief["brief_id"],
            "--statement", "The arm reaches 40 cm.", "--kind", "sourced",
            "--quote", "reach 40 cm", "--cite", source["source_id"]).stdout)
        self.assertEqual(finding["confidence"], 0.7)
        report = self.cli("research", "--project", "robotics",
                          "--brief", brief["brief_id"], "--report")
        self.assertIn("> reach 40 cm", report.stdout)
        listed = json.loads(self.cli("research", "--project", "robotics",
                                     "--list").stdout)
        self.assertEqual(len(listed["briefs"]), 1)
        sources = json.loads(self.cli("research", "--project", "robotics",
                                      "--sources").stdout)
        self.assertEqual(len(sources["sources"]), 1)

    def test_a_refused_finding_exits_non_zero(self):
        source = json.loads(self.cli(
            "source", "--project", "robotics", "--url", "https://example.org/arm",
            "--text", ARM_TEXT).stdout)
        brief = json.loads(self.cli(
            "research", "--project", "robotics", "--question", "Q").stdout)
        refused = self.cli("finding", "--project", "robotics", "--brief",
                           brief["brief_id"], "--statement", "Reaches 90 cm",
                           "--quote", "Reaches 90 cm",
                           "--cite", source["source_id"])
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("does not appear", refused.stderr + refused.stdout)


if __name__ == "__main__":
    unittest.main()
