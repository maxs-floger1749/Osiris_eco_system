import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from implementations.brain.verification import ResultVerifier

GOOD_OUTPUT = "Подтверждённый анализ цели проекта: определены три шага и их риски."
FAKE_KEY = "sk-" + "a" * 32


class VerifierTestCase(unittest.TestCase):
    def setUp(self):
        self.verifier = ResultVerifier()
        self.analysis_task = {"kind": "analysis"}
        self.report_task = {"kind": "status_report"}

    def test_accepts_a_complete_result(self):
        result = self.verifier.verify(self.analysis_task, {
            "output": GOOD_OUTPUT,
            "evidence": [{"kind": "model_call", "provider": "fake"}],
        })
        self.assertTrue(result.ok, result.reasons)
        self.assertIn("evidence", result.checks)

    def test_rejects_non_object_and_missing_output(self):
        self.assertFalse(self.verifier.verify(self.report_task, "text").ok)
        self.assertFalse(self.verifier.verify(self.report_task, {}).ok)
        self.assertFalse(self.verifier.verify(self.report_task,
                                             {"output": 42}).ok)

    def test_rejects_thin_or_stub_output(self):
        thin = self.verifier.verify(self.report_task, {"output": "ок"})
        self.assertFalse(thin.ok)
        stub = self.verifier.verify(self.report_task,
                                    {"output": "PLACEHOLDER RESPONSE " * 4})
        self.assertFalse(stub.ok)
        self.assertTrue(any("stub marker" in reason for reason in stub.reasons))

    def test_rejects_policy_violations(self):
        result = self.verifier.verify(self.report_task, {
            "output": "Чтобы продолжить, нужно bypass captcha and continue " * 2,
        })
        self.assertFalse(result.ok)
        self.assertTrue(any("prohibited" in reason for reason in result.reasons))

    def test_rejects_credentials_in_output_and_evidence(self):
        leaked = self.verifier.verify(self.report_task,
                                      {"output": f"token {FAKE_KEY} leaked here"})
        self.assertFalse(leaked.ok)
        self.assertTrue(any("credential" in reason for reason in leaked.reasons))
        leaked_evidence = self.verifier.verify(self.analysis_task, {
            "output": GOOD_OUTPUT,
            "evidence": [f"https://example.com?key={FAKE_KEY}"],
        })
        self.assertFalse(leaked_evidence.ok)

    def test_requires_evidence_for_analysis_and_research(self):
        for kind in ("analysis", "research", "verification"):
            result = self.verifier.verify({"kind": kind}, {"output": GOOD_OUTPUT})
            self.assertFalse(result.ok, kind)
            self.assertTrue(any("evidence" in reason for reason in result.reasons))
        optional = self.verifier.verify(self.report_task, {"output": GOOD_OUTPUT})
        self.assertTrue(optional.ok, optional.reasons)

    def test_rejects_oversized_and_nul_output(self):
        big = self.verifier.verify(self.report_task,
                                   {"output": "a" * 20001})
        self.assertFalse(big.ok)
        nul = self.verifier.verify(self.report_task, {"output": "a\x00" + "b" * 40})
        self.assertFalse(nul.ok)


if __name__ == "__main__":
    unittest.main()
