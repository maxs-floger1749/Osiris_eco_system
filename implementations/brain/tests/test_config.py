"""Environment parsing: accept what operators actually type, refuse nonsense."""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from implementations.brain.config import _bool_env, _float_env, _int_env  # noqa: E402

FLAG = "OSIRIS_TEST_FLAG"


class EnvParsingTestCase(unittest.TestCase):
    def setUp(self):
        self.saved = os.environ.get(FLAG)

    def tearDown(self):
        if self.saved is None:
            os.environ.pop(FLAG, None)
        else:
            os.environ[FLAG] = self.saved

    def test_common_boolean_spellings_are_accepted(self):
        for raw, expected in (("true", True), ("1", True), ("YES", True),
                              ("on", True), ("false", False), ("0", False),
                              ("no", False), ("OFF", False)):
            os.environ[FLAG] = raw
            self.assertEqual(_bool_env(FLAG, not expected), expected, raw)

    def test_nonsense_booleans_are_refused(self):
        os.environ[FLAG] = "maybe"
        with self.assertRaises(ValueError):
            _bool_env(FLAG, True)

    def test_numbers_outside_the_range_are_refused(self):
        os.environ[FLAG] = "99"
        with self.assertRaises(ValueError):
            _int_env(FLAG, 4, 1, 32)
        os.environ[FLAG] = "not-a-number"
        with self.assertRaises(ValueError):
            _float_env(FLAG, 1.0, 0.0, 10.0)

    def test_the_default_applies_when_the_variable_is_absent(self):
        os.environ.pop(FLAG, None)
        self.assertTrue(_bool_env(FLAG, True))
        self.assertEqual(_int_env(FLAG, 7, 1, 32), 7)


if __name__ == "__main__":
    unittest.main()
