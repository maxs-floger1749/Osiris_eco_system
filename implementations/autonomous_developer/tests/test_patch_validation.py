import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from osiris_autonomous_developer.patch_validation import (
    ValidationLimits,
    validate_file_updates,
)


class PatchValidationTests(unittest.TestCase):
    def test_accepts_only_explicitly_allowlisted_text_files(self):
        result = validate_file_updates(
            {"src/worker.py": "print('safe')\n"},
            allowed_paths={"src/worker.py"},
        )
        self.assertEqual(result[0].path, "src/worker.py")
        self.assertEqual(result[0].size_bytes, len("print('safe')\n".encode()))

    def test_rejects_protected_path_even_if_allowlisted(self):
        with self.assertRaises(ValueError):
            validate_file_updates({}, allowed_paths={".osiris_data/secret.json"})

    def test_rejects_protected_target(self):
        with self.assertRaises(PermissionError):
            validate_file_updates(
                {".osiris_data/secret.json": "no"},
                allowed_paths={".osiris_data/secret.json"},
            )

    def test_rejects_path_outside_allowlist(self):
        with self.assertRaises(PermissionError):
            validate_file_updates({"src/other.py": "x"}, allowed_paths={"src/worker.py"})

    def test_rejects_traversal_and_duplicate_normalized_paths(self):
        with self.assertRaises(ValueError):
            validate_file_updates({"src/../other.py": "x"}, allowed_paths={"other.py"})
        with self.assertRaises(ValueError):
            validate_file_updates(
                {"src/worker.py": "a", "src\\worker.py": "b"},
                allowed_paths={"src/worker.py"},
            )

    def test_enforces_file_count_and_size_limits(self):
        with self.assertRaises(ValueError):
            validate_file_updates(
                {"a.py": "1", "b.py": "2"},
                allowed_paths={"a.py", "b.py"},
                limits=ValidationLimits(max_files=1),
            )
        with self.assertRaises(ValueError):
            validate_file_updates(
                {"a.py": "12345"},
                allowed_paths={"a.py"},
                limits=ValidationLimits(max_file_bytes=4),
            )

    def test_rejects_binary_and_non_text_payloads(self):
        with self.assertRaises(ValueError):
            validate_file_updates({"a.py": "a\x00b"}, allowed_paths={"a.py"})
        with self.assertRaises(ValueError):
            validate_file_updates({"a.py": b"bytes"}, allowed_paths={"a.py"})


if __name__ == "__main__":
    unittest.main()
