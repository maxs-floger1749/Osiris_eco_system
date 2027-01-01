import tempfile
import unittest
from types import SimpleNamespace
from pathlib import Path

from core.brain.self_heal_staging import stage_repair_proposal
from core.brain.staged_runner import StagedExecutionManager


class SelfHealStagingTests(unittest.TestCase):
    def test_skips_when_diagnostic_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mgr = StagedExecutionManager(root, state_file=root / "state.json")
            diag = SimpleNamespace(ok=True, summary="all ok")
            res = stage_repair_proposal(mgr, diag, "scripts/fix.py", "print('ok')\n")
            self.assertFalse(res.staged)
            self.assertEqual(res.reason, "diagnostic_ok")

    def test_stages_pending_and_blocks_protected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mgr = StagedExecutionManager(root, state_file=root / "state.json")
            diag = {"ok": False, "summary": "failed"}

            ok_res = stage_repair_proposal(mgr, diag, "scripts/fix.py", "print('fix')\n")
            self.assertTrue(ok_res.staged)
            self.assertIsNotNone(ok_res.proposal)
            self.assertEqual(ok_res.proposal.status, "pending")

            blocked = stage_repair_proposal(mgr, diag, ".osiris_data/secret.py", "x=1\n")
            self.assertFalse(blocked.staged)
            self.assertTrue(blocked.reason.startswith("blocked:"))


if __name__ == "__main__":
    unittest.main()
