"""Repository secret scanning: findings must never contain the secret."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from implementations.brain.secrets import (  # noqa: E402
    MAX_FILE_BYTES,
    scan_paths,
    scan_text,
)

FAKE_GITHUB = "ghp_" + "a1B2c3D4" * 5
FAKE_PASSWORD = "hunter2-super-secret-value"


class ScanTextTestCase(unittest.TestCase):
    def test_detects_common_credentials(self):
        text = (f"token = '{FAKE_GITHUB}'\n"
                f'password = "{FAKE_PASSWORD}"\n'
                "-----BEGIN RSA PRIVATE KEY-----\n"
                "MIIBOgIBAAJBAKj34GkxFhD90vcNLYLInFEX6Ppy1tPf9Cnzj4p4WGeKLs1Pt8Qu\n")
        findings = scan_text(text, "config.py")
        kinds = {item.kind for item in findings}
        self.assertIn("github_token", kinds)
        self.assertIn("assigned_secret", kinds)
        self.assertIn("private_key_block", kinds)
        self.assertEqual({item.path for item in findings}, {"config.py"})

    def test_findings_never_echo_the_secret(self):
        text = f"api_key = '{FAKE_GITHUB}'\nsecret = '{FAKE_PASSWORD}'"
        payload = json.dumps([item.to_dict() for item in scan_text(text)])
        self.assertNotIn(FAKE_GITHUB, payload)
        self.assertNotIn(FAKE_PASSWORD, payload)
        self.assertIn("<redacted:", payload)

    def test_placeholders_are_ignored(self):
        text = ('api_key = "your_api_key_here"\n'
                'token = "<secret-hidden>"\n'
                'password = "changeme-please"\n'
                'aws = "AKIAIOSFODNN7EXAMPLE"\n')
        self.assertEqual(scan_text(text), [])

    def test_line_numbers_are_reported(self):
        findings = scan_text(f"clean line\n\n{FAKE_GITHUB}\n", "f.txt")
        self.assertEqual([item.line for item in findings], [3])

    def test_specific_match_suppresses_generic_one(self):
        findings = scan_text(f"token = '{FAKE_GITHUB}'", "f.txt")
        self.assertEqual([item.kind for item in findings], ["github_token"])


class ScanPathsTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_clean_tree_is_ok(self):
        (self.root / "a.py").write_text("print('hello')\n", encoding="utf-8")
        report = scan_paths([self.root], root=self.root)
        self.assertTrue(report.ok)
        self.assertEqual(report.files_scanned, 1)

    def test_protected_data_directory_is_never_read(self):
        protected = self.root / ".osiris_data"
        protected.mkdir()
        (protected / "state.txt").write_text(f"token = '{FAKE_GITHUB}'",
                                             encoding="utf-8")
        report = scan_paths([self.root, protected], root=self.root)
        self.assertTrue(report.ok)
        self.assertEqual(report.files_scanned, 0)
        self.assertTrue(report.skipped)

    def test_binary_and_large_files_are_skipped(self):
        (self.root / "image.png").write_bytes(FAKE_GITHUB.encode())
        (self.root / "big.txt").write_text("x" * (MAX_FILE_BYTES + 10),
                                           encoding="utf-8")
        (self.root / "real.txt").write_text(f"token = '{FAKE_GITHUB}'",
                                            encoding="utf-8")
        report = scan_paths([self.root], root=self.root)
        self.assertEqual(report.files_scanned, 1)
        self.assertFalse(report.ok)
        self.assertEqual(report.findings[0].path, "real.txt")

    def test_generated_ci_artifacts_are_skipped(self):
        # The simulation writes a fake token into .ci-artifacts, and CI scans
        # the repository right after: its own output must not fail the scan.
        generated = self.root / ".ci-artifacts" / "simulation" / "workspace"
        generated.mkdir(parents=True)
        (generated / "settings.py").write_text(f"token = '{FAKE_GITHUB}'",
                                               encoding="utf-8")
        (self.root / "src").mkdir()
        (self.root / "src" / "settings.py").write_text(f"token = '{FAKE_GITHUB}'",
                                                       encoding="utf-8")
        report = scan_paths([self.root], root=self.root)
        self.assertEqual([finding.path for finding in report.findings],
                         ["src/settings.py"])

    def test_report_counts_by_kind(self):
        (self.root / "a.txt").write_text(f"{FAKE_GITHUB}\n{FAKE_GITHUB}\n",
                                         encoding="utf-8")
        payload = scan_paths([self.root], root=self.root).to_dict()
        self.assertEqual(payload["counts"]["github_token"], 2)
        self.assertFalse(payload["ok"])

    def test_single_file_scan(self):
        path = self.root / "single.env"
        path.write_text(f'SECRET_KEY = "{FAKE_PASSWORD}"', encoding="utf-8")
        report = scan_paths([path], root=self.root)
        self.assertEqual(report.findings[0].path, "single.env")


if __name__ == "__main__":
    unittest.main()
