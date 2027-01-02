import tempfile
import unittest
from pathlib import Path

from core.brain.staged_runner import StagedExecutionManager


class StagedRunnerTests(unittest.TestCase):
    def test_stage_approve_and_run_script(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mgr = StagedExecutionManager(root, state_file=root / "state.json")
            prop = mgr.stage_file("scripts/hello.py", "print('OSIRIS_OK')\n", "print hello")
            with self.assertRaises(PermissionError):
                mgr.run_approved(prop.proposal_id)
            mgr.approve(prop.proposal_id)
            done = mgr.run_approved(prop.proposal_id)
            self.assertEqual(done.status, "executed")
            self.assertEqual(done.last_returncode, 0)
            self.assertIn("OSIRIS_OK", done.last_stdout)

    def test_blocks_protected_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mgr = StagedExecutionManager(root, state_file=root / "state.json")
            with self.assertRaises(PermissionError):
                mgr.stage_file(".osiris_data/leak.txt", "x", "bad")


if __name__ == "__main__":
    unittest.main()
