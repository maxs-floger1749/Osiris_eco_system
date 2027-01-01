"""One flow through the whole Brain: goal, evidence, simulation, proposal.

Every other test file checks one module. This one checks that the modules are
actually wired to each other: a goal becomes tasks and artifacts, a research
brief cites stored sources, a scenario turns a model into a persisted run, and a
proposal cannot be accepted until that run and the approval gate both agree.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.research import ResearchError  # noqa: E402

SOURCE_A = ("The arm reaches 45 cm at full extension, measured with the fixture"
            " on the bench.")
SOURCE_B = ("Bench measurements put the reach of the arm at 45 cm, with the"
            " fixture bolted down.")


class FullStackFlowTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.store.create_project("arm", "Arm")

    def tearDown(self):
        self.temp.cleanup()

    def test_a_goal_an_evidence_brief_a_scenario_and_a_proposal(self):
        brain = self.brain

        # 1. A goal runs through planner, dispatcher, verification and memory.
        outcome = brain.submit_and_run("arm", "Спланировать проверку манипулятора")
        self.assertEqual(outcome["run"]["completed"], 2, outcome["run"])
        artifacts = brain.memory.recall(project_id="arm", kind="artifact")
        self.assertEqual(len(artifacts), 2)

        # 2. Research: a fact needs two sites whose text differs, and the quote
        #    must exist in both stored sources.
        source_a = brain.research_source("arm", "https://bench.example.org/reach",
                                         title="Bench note", content=SOURCE_A)
        source_b = brain.research_source("arm", "https://lab.example.net/report",
                                         title="Lab report", content=SOURCE_B)
        brief = brain.create_research_brief("arm", "How far does the arm reach?")
        finding = brain.add_research_finding(
            "arm", brief["brief_id"], "The arm reaches 45 cm",
            kind="fact", quote="45 cm",
            cite=[source_a["source_id"], source_b["source_id"]])
        self.assertEqual(finding["kind"], "fact")
        self.assertEqual(len(finding["source_ids"]), 2)
        with self.assertRaises(ResearchError):
            brain.add_research_finding(
                "arm", brief["brief_id"], "The arm reaches 60 cm",
                kind="fact", quote="60 cm",
                cite=[source_a["source_id"], source_b["source_id"]])
        report = brain.research_report("arm", brief["brief_id"])
        self.assertIn("45 cm", report)
        self.assertIn("https://bench.example.org/reach", report)

        # 3. A scenario turns models into a persisted, replayable run.
        scenario = brain.run_scenario("arm", {
            "name": "reach-and-cost",
            "description": "The bench reach and the cost of the work.",
            "steps": [
                {"id": "reach", "adapter": "units",
                 "parameters": {"expression": "40 cm + 5 cm", "value": "45 cm"}},
                {"id": "plan", "adapter": "schedule", "depends_on": ["reach"],
                 "parameters": {"tasks": [{"id": "build", "hours": 6}],
                                "parallel": 2}},
                {"id": "cost", "adapter": "budget", "depends_on": ["plan"],
                 "parameters": {"tasks": 1, "tokens_per_task": 1000,
                                "price_per_1k_tokens": 0.5,
                                "hours_per_task": {"$ref": "plan.wall_clock_hours"},
                                "hourly_rate": 10}},
            ],
            "expect": [
                {"step": "reach", "output": "value", "close_to": 0.45},
                {"step": "cost", "output": "total_cost", "close_to": 60.5},
            ],
        })
        self.assertTrue(scenario["ok"], scenario["checks"])
        replay = brain.replay_scenario("arm", scenario["scenario_run_id"])
        self.assertTrue(replay["matches"])
        # The scenario's numbers are the same ones the research reported.
        self.assertEqual(scenario["steps"][0]["outputs"]["value"], 0.45)

        # 4. A proposal cannot be accepted on a scenario alone.
        proposal = brain.propose_change(
            "arm", "self_modification", "Raise the repair budget",
            "The bench run needs one more repair attempt",
            ["implementations/brain/dispatch.py"], requested_by="agent-1")
        self.assertEqual(proposal["risk"], "critical")
        with self.assertRaises(Exception):
            brain.accept_proposal("arm", proposal["proposal_id"], accepted_by="owner")
        brain.simulate_proposal("arm", proposal["proposal_id"],
                                scenario["scenario_run_id"])
        brain.store.decide_approval("arm", proposal["approval_id"], True, "reviewer-a")
        brain.store.decide_approval("arm", proposal["approval_id"], True, "reviewer-b")
        accepted = brain.accept_proposal("arm", proposal["proposal_id"],
                                        accepted_by="owner")
        self.assertEqual(accepted["status"], "accepted")
        self.assertFalse(accepted["applied"])

        # 5. Every step of the flow is in one hash-chained log, in order.
        status = brain.project_status("arm")
        self.assertTrue(status["audit_chain_valid"])
        self.assertEqual(status["pending_approvals"], [])
        events = [item["event_type"] for item in brain.store.audit_events("arm")]
        order = ["task_finished", "research_brief_created",
                 "simulation_run_recorded", "scenario_run_recorded",
                 "proposal_created", "proposal_simulated",
                 "approval_decided", "proposal_accepted"]
        positions = []
        for name in order:
            self.assertIn(name, events, f"{name} missing from {sorted(set(events))}")
            positions.append(events.index(name))
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(status["tasks"]["completed"], 2)

    def test_the_flow_does_not_leak_between_projects(self):
        brain = self.brain
        brain.store.create_project("other", "Other")
        source = brain.research_source("arm", "https://bench.example.org/reach",
                                       content=SOURCE_A)
        brief = brain.create_research_brief("arm", "Reach?")
        brain.add_research_finding("arm", brief["brief_id"], "Reach is 45 cm",
                                   kind="sourced", quote="reaches 45 cm",
                                   cite=[source["source_id"]])
        scenario = brain.run_scenario("arm", {
            "name": "one", "steps": [{"id": "a", "adapter": "units",
                                      "parameters": {"expression": "1 m",
                                                     "value": "1 m"}}],
            "expect": [{"step": "a", "output": "value", "equals": 1.0}]})
        proposal = brain.propose_change("arm", "self_modification", "T", "R",
                                        ["implementations/brain/report.py"],
                                        requested_by="agent-1")

        self.assertEqual(brain.research_sources("other"), [])
        self.assertEqual(brain.research_briefs("other"), [])
        self.assertEqual(brain.scenario_runs("other"), [])
        self.assertEqual(brain.simulation_runs("other"), [])
        self.assertEqual(brain.list_proposals("other"), [])
        with self.assertRaises(Exception):
            brain.simulate_proposal("other", proposal["proposal_id"],
                                    scenario["scenario_run_id"])
        self.assertEqual(
            [item["event_type"] for item in brain.store.audit_events("other")],
            ["project_created"])

    def test_a_restart_keeps_every_capability(self):
        brain = self.brain
        source = brain.research_source("arm", "https://bench.example.org/reach",
                                       content=SOURCE_A)
        brief = brain.create_research_brief("arm", "Reach?")
        finding = brain.add_research_finding(
            "arm", brief["brief_id"], "Reach is 45 cm", kind="sourced",
            quote="reaches 45 cm", cite=[source["source_id"]])
        scenario = brain.run_scenario("arm", {
            "name": "persisted", "steps": [
                {"id": "a", "adapter": "units",
                 "parameters": {"expression": "1 m + 1 m", "value": "2 m"}}],
            "expect": [{"step": "a", "output": "value", "equals": 2.0}]})
        proposal = brain.propose_change("arm", "self_modification", "T", "R",
                                        ["implementations/brain/report.py"],
                                        requested_by="agent-1")

        reopened = support.make_brain(self.db)
        self.assertEqual(len(reopened.research_sources("arm")), 1)
        self.assertEqual(
            reopened.research_brief("arm", brief["brief_id"])["findings"][0]["claim_id"],
            finding["claim_id"])
        self.assertEqual(reopened.scenario_runs("arm")[0]["run_id"],
                         scenario["scenario_run_id"])
        self.assertTrue(reopened.replay_scenario("arm",
                                                scenario["scenario_run_id"])["matches"])
        self.assertEqual(reopened.get_proposal("arm", proposal["proposal_id"])["status"],
                         "proposed")
        self.assertTrue(reopened.store.verify_audit_chain())


if __name__ == "__main__":
    unittest.main()
