import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from osiris_autonomous_developer.config import RuntimeConfig


class RuntimeConfigTests(unittest.TestCase):
    def test_defaults_are_conservative(self):
        with patch.dict(os.environ, {}, clear=True):
            cfg = RuntimeConfig.from_env()
        self.assertFalse(cfg.autonomous_enabled)
        self.assertEqual(cfg.max_tasks_per_run, 1)

    def test_rejects_unbounded_interval(self):
        with patch.dict(os.environ, {"OSIRIS_CYCLE_INTERVAL": "1"}, clear=True):
            with self.assertRaises(ValueError):
                RuntimeConfig.from_env()

    def test_rejects_ambiguous_boolean(self):
        with patch.dict(os.environ, {"OSIRIS_AUTONOMOUS_ENABLED": "yes"}, clear=True):
            with self.assertRaises(ValueError):
                RuntimeConfig.from_env()


if __name__ == "__main__":
    unittest.main()
