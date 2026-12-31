"""The shipped deployment must match the code and the safety rules."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from implementations.brain.deploy import (  # noqa: E402
    parse_unit,
    validate_unit_text,
    validate_units,
)

DEPLOY = ROOT / "deploy"

GOOD_SERVER = """[Unit]
Description=x
[Service]
Type=simple
User=osiris
EnvironmentFile=/etc/osiris/brain.env
Environment=OSIRIS_BRAIN_RATE_LIMIT_PER_MINUTE=600
ExecStart=/usr/bin/python3 /opt/osiris/osiris-brain.pyz --db /var/lib/osiris/brain.db server --host 127.0.0.1 --port 8090
Restart=on-failure
RestartSec=5s
NoNewPrivileges=yes
ProtectSystem=strict
PrivateTmp=yes
ProtectHome=yes
ReadWritePaths=/var/lib/osiris
[Install]
WantedBy=multi-user.target
"""


class ShippedUnitsTestCase(unittest.TestCase):
    def test_the_shipped_units_validate(self):
        report = validate_units(DEPLOY)
        self.assertTrue(report["ok"], report["problems"])
        names = {unit["unit"] for unit in report["units"]}
        self.assertIn("osiris-brain-server.service", names)
        self.assertIn("osiris-brain-worker@.service", names)

    def test_the_worker_unit_runs_a_bounded_scoped_loop(self):
        text = (DEPLOY / "osiris-brain-worker@.service").read_text()
        service = parse_unit(text)["Service"]
        for flag in ("--seconds", "--stop-file", "--allow-kind", "--cycles"):
            self.assertIn(flag, service["ExecStart"])
        self.assertEqual(service["Restart"], "on-failure")
        self.assertEqual(service["RuntimeDirectory"], "osiris")

    def test_the_server_unit_binds_loopback_and_takes_its_token_from_the_env(self):
        text = (DEPLOY / "osiris-brain-server.service").read_text()
        service = parse_unit(text)["Service"]
        self.assertIn("--host 127.0.0.1", service["ExecStart"])
        self.assertEqual(service["EnvironmentFile"], "/etc/osiris/brain.env")
        # The token must arrive through the environment file, never inline.
        self.assertNotIn("OSIRIS_BRAIN_TOKEN=", text)
        for line in text.splitlines():
            if line.strip().startswith("Environment="):
                self.assertNotIn("token", line.lower())

    def test_the_env_example_holds_no_real_secret(self):
        lines = (DEPLOY / "brain.env.example").read_text().splitlines()
        values = {}
        for line in lines:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
        self.assertEqual(values["OSIRIS_BRAIN_TOKEN"], "")
        self.assertEqual(values["OPENAI_API_KEY"], "")
        self.assertEqual(values["GEMINI_API_KEY"], "")
        self.assertNotIn("", values.keys())


class UnitRulesTestCase(unittest.TestCase):
    def test_parse_unit_splits_sections(self):
        sections = parse_unit(GOOD_SERVER)
        self.assertEqual(sections["Service"]["User"], "osiris")
        self.assertEqual(sections["Install"]["WantedBy"], "multi-user.target")

    def test_a_server_unit_without_a_rate_limit_is_rejected(self):
        text = GOOD_SERVER.replace(
            "Environment=OSIRIS_BRAIN_RATE_LIMIT_PER_MINUTE=600\n", "")
        problems = validate_unit_text(text, "bare.service")
        self.assertTrue(any("RATE_LIMIT" in problem for problem in problems),
                        problems)

    def test_a_good_server_unit_passes(self):
        self.assertEqual(validate_unit_text(GOOD_SERVER, "good.service"), [])

    def _problems(self, text: str) -> str:
        return " | ".join(validate_unit_text(text, "bad.service"))

    def test_running_as_root_is_rejected(self):
        text = GOOD_SERVER.replace("User=osiris", "User=root")
        self.assertIn("User=root", self._problems(text))

    def test_an_unknown_subcommand_is_rejected(self):
        text = GOOD_SERVER.replace(" server ", " serve ")
        self.assertIn("no known CLI subcommand", self._problems(text))

    def test_an_inline_token_is_rejected(self):
        text = GOOD_SERVER.replace("EnvironmentFile=/etc/osiris/brain.env",
                                   "Environment=OSIRIS_BRAIN_TOKEN=abc123")
        self.assertIn("embeds a secret", self._problems(text))

    def test_a_missing_restart_policy_is_rejected(self):
        text = GOOD_SERVER.replace("Restart=on-failure\n", "")
        self.assertIn("Restart=", self._problems(text))

    def test_a_database_outside_the_writable_paths_is_rejected(self):
        text = GOOD_SERVER.replace("/var/lib/osiris/brain.db", "/srv/elsewhere/brain.db")
        self.assertIn("outside ReadWritePaths", self._problems(text))

    def test_a_public_bind_address_is_rejected(self):
        text = GOOD_SERVER.replace("--host 127.0.0.1", "--host 0.0.0.0")
        self.assertIn("loopback", self._problems(text))

    def test_a_worker_without_a_time_budget_is_rejected(self):
        text = GOOD_SERVER.replace(
            "--db /var/lib/osiris/brain.db server --host 127.0.0.1 --port 8090",
            "--db /var/lib/osiris/brain.db work demo --stop-file /run/osiris/stop "
            "--allow-kind status_report")
        problems = self._problems(text)
        self.assertIn("--seconds", problems)
        self.assertIn("%i", problems)

    def test_a_missing_service_section_is_reported(self):
        self.assertIn("no [Service] section", self._problems("[Unit]\nDescription=x\n"))


class DeployCheckCliTestCase(unittest.TestCase):
    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "implementations.brain", "--offline", *args],
            cwd=ROOT, capture_output=True, text=True, timeout=120)

    def test_the_cli_accepts_the_shipped_units(self):
        result = self._run("deploy-check", "--dir", "deploy")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["ok"])

    def test_the_cli_rejects_a_broken_unit(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / "broken.service"
            broken.write_text(GOOD_SERVER.replace("User=osiris", "User=root"))
            result = self._run("deploy-check", "--dir", tmp)
            self.assertEqual(result.returncode, 1)
            payload = json.loads(result.stdout)
            self.assertFalse(payload["ok"])
            self.assertIn("User=root", " ".join(payload["problems"]))

    def test_an_empty_directory_is_not_silently_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self._run("deploy-check", "--dir", tmp)
            self.assertEqual(result.returncode, 1)
            self.assertIn("no *.service", json.loads(result.stdout)["problems"][0])


if __name__ == "__main__":
    unittest.main()
