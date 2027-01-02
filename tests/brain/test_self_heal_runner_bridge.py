import sys
import tempfile
import unittest
from pathlib import Path

from core.brain.self_heal import SelfHealRunner
from core.brain.self_heal_staging import run_check_and_stage
from core.brain.staged_runner import StagedExecutionManager


class SelfHealRunnerBridgeTests(unittest.TestCase):
    def test_passing_check_does_not_stage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            healer = SelfHealRunner(root)
            mgr = StagedExecutionManager(root, state_file=root / "state.json")
            res = run_check_and_stage(
                runner=mgr,
                healer=healer,
                check_name="py_ok",
                command=[sys.executable, "-c", "print('ok')"],
                rel_path="scripts/patch.py",
                patch_content="print('patched')\n",
            )
            self.assertFalse(res.staged)
            self.assertEqual(res.reason, "diagnostic_ok")

    def test_failing_check_stages_pending_proposal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            healer = SelfHealRunner(root)
            mgr = StagedExecutionManager(root, state_file=root / "state.json")
            res = run_check_and_stage(
                runner=mgr,
                healer=healer,
                check_name="py_fail",
                command=[sys.executable, "-c", "import sys; sys.exit(2)"],
                rel_path="scripts/patch.py",
                patch_content="print('fixed')\n",
            )
            self.assertTrue(res.staged)
            self.assertIsNotNone(res.proposal)
            self.assertEqual(res.proposal.status, "pending")
            self.assertIn("py_fail: rc=2", res.proposal.summary)


if __name__ == "__main__":
    unittest.main()
