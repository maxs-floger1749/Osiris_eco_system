"""Bookkeeping: what was booked, what it adds up to, and what it does not do."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.cli import main  # noqa: E402
from implementations.brain.money import (  # noqa: E402
    KINDS, NOTICE, MoneyError, MoneyLedger, render_statement)


class MoneyValidationTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.ledger = MoneyLedger(Path(self.temp.name) / "money.db")
        self.ledger.init()

    def tearDown(self):
        self.temp.cleanup()

    def test_amounts_must_be_positive_and_finite(self):
        for amount in (0, -5, float("nan"), float("inf"), "much", None, True):
            with self.assertRaises(MoneyError, msg=str(amount)):
                self.ledger.record("p", "expense", amount)

    def test_kind_must_be_known(self):
        with self.assertRaises(MoneyError):
            self.ledger.record("p", "bribe", 10)
        self.assertEqual(KINDS, ("revenue", "expense", "infrastructure"))

    def test_currency_must_be_a_short_code(self):
        for code in ("", "r", "rubles!", "12", "  "):
            with self.assertRaises(MoneyError, msg=code):
                self.ledger.record("p", "expense", 10, currency=code)
        entry = self.ledger.record("p", "expense", 10, currency="usd")
        self.assertEqual(entry["currency"], "USD")
        self.assertEqual(self.ledger.record("p", "expense", 10,
                                            currency=None)["currency"], "RUB")

    def test_amounts_are_rounded_half_up_to_cents(self):
        self.assertEqual(self.ledger.record("p", "expense", 10.005)["amount"],
                         10.01)
        self.assertEqual(self.ledger.record("p", "expense", 10.004)["amount"],
                         10.0)
        self.assertEqual(self.ledger.record("p", "expense", "2.345")["amount"],
                         2.35)

    def test_a_bad_timestamp_is_refused(self):
        with self.assertRaises(MoneyError):
            self.ledger.record("p", "expense", 10, occurred="not-a-date")


class MoneyStatementTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.ledger = MoneyLedger(Path(self.temp.name) / "money.db")
        self.ledger.init()

    def tearDown(self):
        self.temp.cleanup()

    def test_a_statement_adds_kinds_and_reports_a_margin(self):
        self.ledger.record("p", "revenue", 1000, occurred="2026-12-01T10:00:00Z")
        self.ledger.record("p", "expense", 200, occurred="2026-12-02T10:00:00Z")
        self.ledger.record("p", "infrastructure", 50,
                           occurred="2026-12-03T10:00:00Z")
        statement = self.ledger.statement("p")
        totals = statement["currencies"][0]
        self.assertEqual(totals["revenue"], 1000)
        self.assertEqual(totals["expense"], 200)
        self.assertEqual(totals["infrastructure"], 50)
        self.assertEqual(totals["spend_total"], 250)
        self.assertEqual(totals["net"], 750)
        self.assertEqual(totals["margin_percent"], 75.0)
        self.assertEqual(statement["notice"], NOTICE)

    def test_currencies_are_never_added_together(self):
        self.ledger.record("p", "revenue", 1000, currency="RUB")
        self.ledger.record("p", "revenue", 20, currency="USD")
        statement = self.ledger.statement("p")
        self.assertTrue(statement["currencies_mixed"])
        self.assertEqual([item["currency"] for item in statement["currencies"]],
                         ["RUB", "USD"])
        self.assertEqual([item["net"] for item in statement["currencies"]],
                         [1000, 20])
        text = render_statement(statement)
        self.assertIn("Валюты не складывались", text)

    def test_a_project_without_revenue_has_no_margin(self):
        self.ledger.record("p", "expense", 300)
        totals = self.ledger.statement("p")["currencies"][0]
        self.assertIsNone(totals["margin_percent"])
        self.assertEqual(totals["net"], -300)

    def test_projects_are_isolated(self):
        self.ledger.record("one", "revenue", 100)
        self.ledger.record("two", "revenue", 900)
        self.assertEqual(self.ledger.statement("one")["currencies"][0]["revenue"],
                         100)
        self.assertEqual(len(self.ledger.entries("one")), 1)

    def test_since_limits_the_window(self):
        self.ledger.record("p", "revenue", 100, occurred="2026-01-01T00:00:00Z")
        self.ledger.record("p", "revenue", 200, occurred="2026-12-01T00:00:00Z")
        statement = self.ledger.statement("p", since="2026-06-01T00:00:00Z")
        self.assertEqual(statement["currencies"][0]["revenue"], 200)

    def test_entries_come_back_newest_first(self):
        self.ledger.record("p", "revenue", 1, occurred="2026-01-01T00:00:00Z")
        self.ledger.record("p", "revenue", 2, occurred="2026-02-01T00:00:00Z")
        amounts = [entry["amount"] for entry in self.ledger.entries("p")]
        self.assertEqual(amounts, [2, 1])

    def test_the_statement_says_it_is_not_a_payment(self):
        text = render_statement(self.ledger.statement("p"))
        self.assertIn("деньги не двигаются", text)

    def test_deletion_needs_confirmation(self):
        self.ledger.record("p", "expense", 10)
        with self.assertRaises(MoneyError):
            self.ledger.delete_project_entries("p")
        self.assertEqual(self.ledger.delete_project_entries("p",
                                                            confirm=True)["deleted"],
                         1)
        self.assertEqual(self.ledger.entries("p"), [])


class BrainMoneyTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("shop", "Shop")

    def tearDown(self):
        self.temp.cleanup()

    def test_a_booking_is_recorded_in_the_event_log(self):
        self.brain.record_money("shop", "revenue", 500, note="первый заказ")
        events = [event for event in self.brain.store.audit_events("shop")
                  if event["event_type"] == "money_recorded"]
        self.assertEqual(len(events), 1)
        payload = json.loads(events[0]["payload_json"])
        self.assertEqual(payload, {"kind": "revenue", "currency": "RUB",
                                   "amount": 500.0})

    def test_the_statement_keeps_measured_spend_separate(self):
        self.brain.record_money("shop", "expense", 100)
        statement = self.brain.money_statement("shop")
        self.assertEqual(statement["currencies"][0]["expense"], 100)
        self.assertIn("measured_model_spend", statement)
        self.assertIn("metered", statement["measured_model_spend"]["basis"])
        self.assertIn("Проект shop", statement["text"])

    def test_an_unknown_project_is_refused(self):
        with self.assertRaises(Exception):
            self.brain.record_money("nobody", "revenue", 10)

    def test_the_cli_books_and_reports(self):
        argv = ["--db", str(self.db), "--offline", "money", "--project", "shop"]
        out = io.StringIO()
        with _capture(out):
            code = main(argv + ["--revenue", "1000", "--expense", "250"])
        self.assertEqual(code, 0, out.getvalue())
        booked = json.loads(out.getvalue())
        self.assertEqual([entry["kind"] for entry in booked["entries"]],
                         ["revenue", "expense"])

        out = io.StringIO()
        with _capture(out):
            code = main(argv)
        self.assertEqual(code, 0, out.getvalue())
        statement = json.loads(out.getvalue())
        self.assertEqual(statement["currencies"][0]["net"], 750.0)

    def test_the_cli_refuses_a_booking_without_a_project(self):
        out = io.StringIO()
        err = io.StringIO()
        with _capture(out), _capture_err(err):
            code = main(["--db", str(self.db), "--offline", "money",
                         "--revenue", "10"])
        self.assertEqual(code, 2)
        self.assertIn("--project", err.getvalue())


def _capture(out):
    import contextlib
    return contextlib.redirect_stdout(out)


def _capture_err(err):
    import contextlib
    return contextlib.redirect_stderr(err)


if __name__ == "__main__":
    unittest.main()
