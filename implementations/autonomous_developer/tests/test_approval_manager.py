import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from osiris_autonomous_developer.approval_manager import ApprovalManager
from osiris_autonomous_developer.store import StateStore


class ApprovalManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = StateStore(Path(self.temp.name) / "state.sqlite3")
        self.manager = ApprovalManager(self.store)

    def tearDown(self):
        self.temp.cleanup()

    def test_denied_action_never_becomes_approvable(self):
        result = self.manager.authorize("read_or_export_osiris_data", {})
        self.assertEqual(result.decision, "deny")

    def test_material_action_requires_explicit_matching_approval(self):
        action = "architecture_change"
        details = {"scope": "test"}
        self.assertEqual(self.manager.authorize(action, details).decision,
                         "approval_required")
        self.store.request_approval("A-1", action, details)
        self.store.decide_approval("A-1", True, "operator")
        self.assertEqual(self.manager.authorize(action, details, "A-1").decision,
                         "approved")
        self.manager.consume(action, "A-1", "worker")
        self.assertEqual(self.manager.authorize(action, details, "A-1").decision,
                         "approval_required")

    def test_approval_cannot_be_reused_for_different_scope(self):
        self.store.request_approval("A-2", "architecture_change",
                                    {"scope": "docs-only"})
        self.store.decide_approval("A-2", True, "operator")
        result = self.manager.authorize(
            "architecture_change", {"scope": "production-runtime"}, "A-2"
        )
        self.assertEqual(result.decision, "approval_required")
        self.assertIn("scope", result.reason)

    def test_approval_cannot_be_used_for_another_action(self):
        self.store.request_approval("A-3", "architecture_change", {"scope": "test"})
        self.store.decide_approval("A-3", True, "operator")
        self.assertEqual(
            self.manager.authorize("production_deployment", {"scope": "test"}, "A-3").decision,
            "approval_required",
        )


if __name__ == "__main__":
    unittest.main()
