"""Dimensional analysis and the typed claim ledger."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from implementations.brain.science import (  # noqa: E402
    Claim,
    ClaimLedger,
    Quantity,
    UnitError,
    dimensionless,
    parse_unit,
)


class UnitTestCase(unittest.TestCase):
    def test_simple_conversion(self):
        self.assertAlmostEqual(Quantity.of(1, "km").to("m").value, 1000.0)
        self.assertAlmostEqual(Quantity.of(72, "km/h").to("m/s").value, 20.0)
        self.assertAlmostEqual(Quantity.of(90, "min").to("h").value, 1.5)

    def test_temperature_offset(self):
        self.assertAlmostEqual(Quantity.of(0, "degC").to("K").value, 273.15)
        self.assertAlmostEqual(Quantity.of(273.15, "K").to("degC").value, 0.0)

    def test_incompatible_conversion_is_rejected(self):
        with self.assertRaises(UnitError):
            Quantity.of(1, "m").to("s")

    def test_addition_requires_same_dimension(self):
        total = Quantity.of(1, "m") + Quantity.of(50, "cm")
        self.assertAlmostEqual(total.value, 1.5)
        with self.assertRaises(UnitError):
            Quantity.of(1, "m") + Quantity.of(1, "s")

    def test_multiplication_and_division_compose_dimensions(self):
        force = Quantity.of(2, "kg") * Quantity.of(3, "m/s^2")
        self.assertEqual(force.unit.dimension, parse_unit("N").dimension)
        self.assertAlmostEqual(force.to("N").value, 6.0)
        speed = Quantity.of(10, "m") / Quantity.of(2, "s")
        self.assertAlmostEqual(speed.to("km/h").value, 18.0)

    def test_power_and_dimensionless(self):
        area = Quantity.of(3, "m") ** 2
        self.assertAlmostEqual(area.to("m^2").value, 9.0)
        ratio = Quantity.of(500, "m") / Quantity.of(1, "km")
        self.assertAlmostEqual(dimensionless(ratio), 0.5)
        with self.assertRaises(UnitError):
            dimensionless(Quantity.of(1, "m"))

    def test_invalid_expressions_are_rejected(self):
        for expression in ("furlong", "m^", "m//s", "kg^2^3"):
            with self.assertRaises(UnitError):
                parse_unit(expression)
        with self.assertRaises(UnitError):
            Quantity.of(1, "m") ** 0.5
        with self.assertRaises(UnitError):
            Quantity.of(1, "m") / 0

    def test_equality_compares_converted_values(self):
        self.assertEqual(Quantity.of(1, "m"), Quantity.of(100, "cm"))
        self.assertNotEqual(Quantity.of(1, "m"), Quantity.of(1, "s"))


class ClaimLedgerTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.ledger = ClaimLedger(Path(self.temp.name) / "science.db")

    def tearDown(self):
        self.temp.cleanup()

    def test_sourced_claim_requires_link_and_date(self):
        with self.assertRaises(ValueError):
            self.ledger.add("p", Claim("Утверждение", "sourced"))
        with self.assertRaises(ValueError):
            self.ledger.add("p", Claim("Утверждение", "sourced",
                                       source_url="https://example.org/x",
                                       source_date="31.12.2026"))
        claim_id = self.ledger.add("p", Claim(
            "Утверждение", "sourced", source_url="https://example.org/x",
            source_date="2026-12-31", confidence=0.8))
        self.assertGreater(claim_id, 0)

    def test_calculation_requires_method_and_inputs(self):
        with self.assertRaises(ValueError):
            self.ledger.add("p", Claim("2+2=4", "calculation"))
        with self.assertRaises(ValueError):
            self.ledger.add("p", Claim("2+2=4", "calculation", method="сложение"))
        claim_id = self.ledger.add("p", Claim("2+2=4", "calculation",
                                             method="сложение", inputs=("2", "2")))
        stored = self.ledger.list("p")[0]
        self.assertEqual(stored["id"], claim_id)
        self.assertEqual(stored["inputs"], ["2", "2"])

    def test_unknown_kind_is_rejected(self):
        with self.assertRaises(ValueError):
            self.ledger.add("p", Claim("x", "rumour"))
        with self.assertRaises(ValueError):
            self.ledger.list("p", kind="rumour")

    def test_confidence_bounds_are_enforced(self):
        with self.assertRaises(ValueError):
            self.ledger.add("p", Claim("x", "hypothesis", confidence=1.5))

    def test_hypothesis_cannot_be_verified(self):
        claim_id = self.ledger.add("p", Claim("Возможно, поможет", "hypothesis"))
        with self.assertRaises(ValueError):
            self.ledger.verify("p", claim_id, by="agent", evidence="похоже")
        self.assertFalse(self.ledger.list("p")[0]["verified"])

    def test_verification_records_who_and_evidence(self):
        claim_id = self.ledger.add("p", Claim("Проверяемое", "fact"))
        updated = self.ledger.verify("p", claim_id, by="operator",
                                     evidence="повторный прогон теста")
        self.assertTrue(updated["verified"])
        self.assertEqual(updated["verified_by"], "operator")
        self.assertIn("теста", updated["evidence"])
        with self.assertRaises(ValueError):
            self.ledger.verify("p", claim_id, by="", evidence="x")
        with self.assertRaises(KeyError):
            self.ledger.verify("p", 999, by="operator", evidence="x")

    def test_summary_counts_kinds_and_verification(self):
        self.ledger.add("p", Claim("факт", "fact"))
        self.ledger.add("p", Claim("источник", "sourced",
                                   source_url="https://example.org/a",
                                   source_date="2026-01-01"))
        self.ledger.add("p", Claim("гипотеза", "hypothesis"))
        summary = self.ledger.summary("p")
        self.assertEqual(summary["total"], 3)
        self.assertEqual(summary["by_kind"]["sourced"], 1)
        self.assertEqual(summary["verified"], 0)
        self.assertEqual(summary["unverified"], 3)

    def test_projects_are_isolated(self):
        self.ledger.add("a", Claim("только для a", "fact"))
        self.assertEqual(self.ledger.list("b"), [])


if __name__ == "__main__":
    unittest.main()
