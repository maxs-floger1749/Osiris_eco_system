import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from io import StringIO
from contextlib import redirect_stdout

from osiris_autonomous_developer.cli import main


class DoctorTests(unittest.TestCase):
    def test_doctor_reports_autonomous_blockers_and_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            output = StringIO()
            with patch.dict(os.environ, {"OSIRIS_AD_HOME": temp}, clear=True), \
                 patch("sys.argv", ["osiris-autonomous-developer", "--db",
                                    str(Path(temp) / "state.sqlite3"), "doctor"]), \
                 redirect_stdout(output):
                code = main()
            result = json.loads(output.getvalue())
        self.assertEqual(code, 2)
        self.assertEqual(result["status"], "not_ready_for_autonomous_execution")
        self.assertTrue(result["checks"]["audit_chain_valid"])
        self.assertTrue(result["checks"]["kill_switch_disabled"])
        self.assertIn("worker_executor_available", result["blockers"])
        self.assertIn("sandbox_available", result["blockers"])

    def test_doctor_rejects_enabled_autonomous_mode(self):
        with tempfile.TemporaryDirectory() as temp:
            output = StringIO()
            with patch.dict(os.environ, {"OSIRIS_AD_HOME": temp,
                                         "OSIRIS_AUTONOMOUS_ENABLED": "true"}, clear=True), \
                 patch("sys.argv", ["osiris-autonomous-developer", "--db",
                                    str(Path(temp) / "state.sqlite3"), "doctor"]), \
                 redirect_stdout(output):
                code = main()
            result = json.loads(output.getvalue())
        self.assertEqual(code, 2)
        self.assertFalse(result["checks"]["autonomous_execution_disabled"])
        self.assertIn("autonomous_execution_disabled", result["blockers"])

    def test_doctor_reports_invalid_config_as_json(self):
        with tempfile.TemporaryDirectory() as temp:
            output = StringIO()
            with patch.dict(os.environ, {"OSIRIS_AD_HOME": temp,
                                         "OSIRIS_CYCLE_INTERVAL": "invalid"}, clear=True), \
                 patch("sys.argv", ["osiris-autonomous-developer", "--db",
                                    str(Path(temp) / "state.sqlite3"), "doctor"]), \
                 redirect_stdout(output):
                code = main()
            result = json.loads(output.getvalue())
        self.assertEqual(code, 2)
        self.assertFalse(result["checks"]["configuration_valid"])
        self.assertIn("configuration_error", result)
        self.assertIn("configuration_valid", result["blockers"])


if __name__ == "__main__":
    unittest.main()
