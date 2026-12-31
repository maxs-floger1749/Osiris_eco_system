import sys
import unittest
from pathlib import Path

# Allow running the test suite directly from a source checkout.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from osiris_autonomous_developer.policy import (
    Decision,
    evaluate_action,
    is_protected_path,
    normalize_repo_path,
)


class PolicyTests(unittest.TestCase):
    def test_osiris_data_is_protected_at_any_depth(self):
        for path in (".osiris_data", ".osiris_data/private.json", "src/.osiris_data/x"):
            with self.subTest(path=path):
                self.assertTrue(is_protected_path(path))

    def test_sensitive_paths_are_protected(self):
        for path in (".env", "config/credentials/token", "src/my_secret.txt", ".git/config"):
            with self.subTest(path=path):
                self.assertTrue(is_protected_path(path))

    def test_safe_path_is_not_protected(self):
        self.assertFalse(is_protected_path("src/module.py"))

    def test_root_and_directory_paths_are_rejected(self):
        for path in ("", ".", "src/"):
            with self.subTest(path=path):
                with self.assertRaises(ValueError):
                    normalize_repo_path(path)


    def test_windows_drive_and_nul_paths_are_rejected(self):
        for path in ("C:/private/file.txt", "C:\\\\private\\\\file.txt", "src/\x00secret"):
            with self.subTest(path=repr(path)):
                with self.assertRaises(ValueError):
                    normalize_repo_path(path)

    def test_parent_traversal_is_rejected(self):
        with self.assertRaises(ValueError):
            normalize_repo_path("src/../../.osiris_data")

    def test_action_decisions_fail_closed(self):
        self.assertEqual(evaluate_action("analyze_source").decision, Decision.ALLOW)
        self.assertEqual(evaluate_action("merge_pull_request").decision, Decision.APPROVAL_REQUIRED)
        self.assertEqual(evaluate_action("read_or_export_osiris_data").decision, Decision.DENY)
        self.assertEqual(evaluate_action("unknown_action").decision, Decision.APPROVAL_REQUIRED)


if __name__ == "__main__":
    unittest.main()
