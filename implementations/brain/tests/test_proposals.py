import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.proposals import (  # noqa: E402
    ProposalError, risk_of)
from implementations.brain.sim_scenarios import EXAMPLE_SCENARIO  # noqa: E402

SAFE_FILE = "implementations/brain/report.py"
CRITICAL_FILE = "implementations/brain/guard.py"


class ProposalTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.store.create_project("osiris", "Osiris")
        self.brain.store.create_project("other", "Other")
        self.scenario = self.brain.run_scenario("osiris", EXAMPLE_SCENARIO)

    def tearDown(self):
        self.temp.cleanup()

    def propose(self, files=(SAFE_FILE,), kind="self_modification", project="osiris",
                **kwargs):
        return self.brain.propose_change(
            project, kind, kwargs.pop("title", "Improve the report"),
            kwargs.pop("rationale", "The report omits the blockers"),
            list(files), requested_by=kwargs.pop("requested_by", "agent-1"), **kwargs)

    def approve(self, proposal):
        required = int(proposal["approval"]["required_approvals"])
        for voter in ("reviewer-a", "reviewer-b")[:required]:
            self.brain.store.decide_approval("osiris", proposal["approval_id"],
                                             True, voter)
        return self.brain.get_proposal("osiris", proposal["proposal_id"])

    # ------------------------------------------------------------- proposing
    def test_a_proposal_opens_an_approval_gate_with_one_approver(self):
        proposal = self.propose()
        self.assertEqual(proposal["status"], "proposed")
        self.assertEqual(proposal["risk"], "normal")
        self.assertEqual(proposal["approval"]["status"], "pending")
        self.assertEqual(proposal["approval"]["required_approvals"], 1)
        self.assertEqual(proposal["files"], [SAFE_FILE])
        self.assertFalse(proposal["scenario_run_id"])

    def test_a_change_to_a_safeguard_needs_two_approvers(self):
        proposal = self.propose(files=(CRITICAL_FILE, SAFE_FILE))
        self.assertEqual(proposal["risk"], "critical")
        self.assertEqual(proposal["approval"]["required_approvals"], 2)
        one_vote = self.brain.store.decide_approval(
            "osiris", proposal["approval_id"], True, "reviewer-a")
        self.assertEqual(one_vote["status"], "pending")
        second = self.brain.store.decide_approval(
            "osiris", proposal["approval_id"], True, "reviewer-b")
        self.assertEqual(second["status"], "approved")

    def test_the_same_approver_cannot_satisfy_a_quorum_alone(self):
        proposal = self.propose(files=(CRITICAL_FILE,))
        self.brain.store.decide_approval("osiris", proposal["approval_id"], True,
                                         "reviewer-a")
        with self.assertRaises(ValueError):
            self.brain.store.decide_approval("osiris", proposal["approval_id"], True,
                                             "reviewer-a")

    def test_the_requester_cannot_approve_its_own_proposal(self):
        proposal = self.propose(requested_by="agent-1")
        with self.assertRaises(ValueError) as caught:
            self.brain.store.decide_approval("osiris", proposal["approval_id"], True,
                                             "agent-1")
        self.assertIn("separation of duties", str(caught.exception))

    def test_a_proposal_needs_a_requester_a_title_and_a_rationale(self):
        with self.assertRaises(ProposalError):
            self.propose(requested_by="")
        with self.assertRaises(ProposalError):
            self.propose(title="")
        with self.assertRaises(ProposalError):
            self.propose(rationale="")
        with self.assertRaises(ProposalError):
            self.propose(files=())

    def test_replication_is_refused_unless_the_deployment_enables_it(self):
        with self.assertRaises(ProposalError) as caught:
            self.propose(kind="replication", files=(SAFE_FILE,))
        self.assertIn("replication", str(caught.exception))
        allowed = support.make_brain(Path(self.temp.name) / "rep.db",
                                     allow_replication=True)
        allowed.store.create_project("osiris", "Osiris")
        proposal = allowed.propose_change(
            "osiris", "replication", "Run a second copy", "Throughput",
            [SAFE_FILE], requested_by="agent-1")
        self.assertEqual(proposal["risk"], "critical")
        self.assertEqual(proposal["approval"]["required_approvals"], 2)

    def test_an_unsafe_path_is_refused(self):
        for path in ("/etc/passwd", "../outside.py", ".git/config",
                     ".osiris_data/brain.db", "implementations/brain/brain.db",
                     "implementations/brain/run.sh", ""):
            with self.assertRaises(ProposalError, msg=path):
                self.propose(files=(path,))

    def test_a_duplicate_or_oversized_file_list_is_refused(self):
        with self.assertRaises(ProposalError):
            self.propose(files=(SAFE_FILE, SAFE_FILE))
        with self.assertRaises(ProposalError):
            self.propose(files=tuple(f"implementations/brain/f{index}.py"
                                     for index in range(41)))

    def test_risk_is_computed_from_what_is_touched(self):
        self.assertEqual(risk_of("self_modification", [SAFE_FILE]), "normal")
        self.assertEqual(risk_of("self_modification", [CRITICAL_FILE]), "critical")
        self.assertEqual(risk_of("replication", [SAFE_FILE]), "critical")

    # -------------------------------------------------------------- simulate
    def test_a_passing_scenario_is_required_evidence(self):
        proposal = self.propose()
        updated = self.brain.simulate_proposal(
            "osiris", proposal["proposal_id"], self.scenario["scenario_run_id"])
        self.assertEqual(updated["status"], "simulated")
        self.assertEqual(updated["scenario_run_id"], self.scenario["scenario_run_id"])

    def test_a_failing_scenario_cannot_support_a_proposal(self):
        failing = self.brain.run_scenario("osiris", {
            "name": "failing",
            "steps": [{"id": "a", "adapter": "units",
                       "parameters": {"expression": "1 m", "value": "1 m"}}],
            "expect": [{"step": "a", "output": "value", "equals": 5.0}]})
        self.assertFalse(failing["ok"])
        proposal = self.propose()
        with self.assertRaises(ProposalError) as caught:
            self.brain.simulate_proposal("osiris", proposal["proposal_id"],
                                         failing["scenario_run_id"])
        self.assertIn("failed simulation", str(caught.exception))

    def test_an_unknown_scenario_run_is_refused(self):
        proposal = self.propose()
        with self.assertRaises(KeyError):
            self.brain.simulate_proposal("osiris", proposal["proposal_id"],
                                         "scn-000000000000")

    # ---------------------------------------------------------------- accept
    def test_accept_requires_simulation_and_an_approved_gate(self):
        proposal = self.propose()
        with self.assertRaises(ProposalError) as caught:
            self.brain.accept_proposal("osiris", proposal["proposal_id"],
                                       accepted_by="owner")
        self.assertIn("scenario run", str(caught.exception))

        self.brain.simulate_proposal("osiris", proposal["proposal_id"],
                                     self.scenario["scenario_run_id"])
        with self.assertRaises(ProposalError) as caught:
            self.brain.accept_proposal("osiris", proposal["proposal_id"],
                                       accepted_by="owner")
        self.assertIn("pending", str(caught.exception))

        self.approve(proposal)
        accepted = self.brain.accept_proposal("osiris", proposal["proposal_id"],
                                              accepted_by="owner")
        self.assertEqual(accepted["status"], "accepted")
        self.assertFalse(accepted["applied"])
        self.assertTrue(accepted["next_steps"])

    def test_a_rejected_gate_blocks_acceptance(self):
        proposal = self.propose()
        self.brain.simulate_proposal("osiris", proposal["proposal_id"],
                                     self.scenario["scenario_run_id"])
        self.brain.store.decide_approval("osiris", proposal["approval_id"],
                                         False, "reviewer-a")
        with self.assertRaises(ProposalError) as caught:
            self.brain.accept_proposal("osiris", proposal["proposal_id"],
                                       accepted_by="owner")
        self.assertIn("rejected", str(caught.exception))

    def test_accepting_twice_is_refused(self):
        proposal = self.propose()
        self.brain.simulate_proposal("osiris", proposal["proposal_id"],
                                     self.scenario["scenario_run_id"])
        self.approve(proposal)
        self.brain.accept_proposal("osiris", proposal["proposal_id"],
                                   accepted_by="owner")
        with self.assertRaises(ProposalError):
            self.brain.accept_proposal("osiris", proposal["proposal_id"],
                                       accepted_by="owner")

    def test_a_rejected_proposal_cannot_be_simulated_or_accepted(self):
        proposal = self.propose()
        rejected = self.brain.reject_proposal("osiris", proposal["proposal_id"],
                                              rejected_by="owner",
                                              reason="Not worth the risk")
        self.assertEqual(rejected["status"], "rejected")
        with self.assertRaises(ProposalError):
            self.brain.simulate_proposal("osiris", proposal["proposal_id"],
                                         self.scenario["scenario_run_id"])
        with self.assertRaises(ProposalError):
            self.brain.accept_proposal("osiris", proposal["proposal_id"],
                                       accepted_by="owner")

    def test_rejecting_needs_a_name(self):
        proposal = self.propose()
        with self.assertRaises(ProposalError):
            self.brain.reject_proposal("osiris", proposal["proposal_id"],
                                       rejected_by="")

    # ------------------------------------------------------------------ read
    def test_proposals_are_project_scoped(self):
        proposal = self.propose()
        self.assertEqual(self.brain.list_proposals("other"), [])
        with self.assertRaises(KeyError):
            self.brain.get_proposal("other", proposal["proposal_id"])
        with self.assertRaises(Exception):
            self.propose(project="missing")

    def test_the_summary_says_it_never_applies_changes(self):
        self.propose()
        self.propose(files=(CRITICAL_FILE,), title="Tighten the guard")
        summary = self.brain.proposal_summary("osiris")
        self.assertEqual(summary["proposals"], 2)
        self.assertEqual(summary["by_risk"], {"critical": 1, "normal": 1})
        self.assertFalse(summary["applies_changes"])
        self.assertFalse(summary["replication_allowed"])

    def test_the_whole_lifecycle_is_in_the_audit_log(self):
        proposal = self.propose()
        self.brain.simulate_proposal("osiris", proposal["proposal_id"],
                                     self.scenario["scenario_run_id"])
        self.approve(proposal)
        self.brain.accept_proposal("osiris", proposal["proposal_id"],
                                   accepted_by="owner")
        events = [item["event_type"] for item in
                  self.brain.store.audit_events("osiris")]
        for expected in ("proposal_created", "proposal_simulated",
                         "proposal_accepted"):
            self.assertIn(expected, events)
        self.assertTrue(self.brain.store.verify_audit_chain())


class ProposalCliTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.store.create_project("osiris", "Osiris")
        self.scenario = self.brain.run_scenario("osiris", EXAMPLE_SCENARIO)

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

    def test_a_proposal_walks_from_proposed_to_accepted(self):
        code, body, err = self.cli(
            "proposal", "--project", "osiris", "--propose",
            "--title", "Improve the report", "--rationale", "Blockers are missing",
            "--file", SAFE_FILE, "--requested-by", "agent-1")
        self.assertEqual(code, 0, err)
        proposal = json.loads(body)
        code, body, err = self.cli(
            "proposal", "--project", "osiris", "--id", proposal["proposal_id"],
            "--simulate", self.scenario["scenario_run_id"])
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(body)["status"], "simulated")
        code, body, err = self.cli(
            "proposal", "--project", "osiris", "--id", proposal["proposal_id"],
            "--accept", "--by", "owner")
        self.assertEqual(code, 2)
        self.assertIn("pending", err)
        code, body, err = self.cli(
            "proposal", "--project", "osiris", "--summary")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(body)["proposals"], 1)
        code, body, err = self.cli(
            "proposal", "--project", "osiris", "--list")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(json.loads(body)["items"]), 1)

    def test_replication_from_the_shell_is_refused(self):
        code, _body, err = self.cli(
            "proposal", "--project", "osiris", "--propose", "--kind", "replication",
            "--title", "Copy", "--rationale", "More throughput",
            "--file", SAFE_FILE, "--requested-by", "agent-1")
        self.assertEqual(code, 2, err)
        self.assertIn("replication", err)


if __name__ == "__main__":
    unittest.main()
