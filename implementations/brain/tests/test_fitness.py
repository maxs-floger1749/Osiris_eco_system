"""Training journal: validation, weekly aggregates, trends, export."""
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from implementations.brain.fitness import (  # noqa: E402
    DISCLAIMER,
    Session,
    TrainingJournal,
    render_svg,
)

TODAY = date(2026, 12, 31)


class SessionValidationTestCase(unittest.TestCase):
    def test_valid_session(self):
        Session("anna", TODAY, "cardio", 45, distance_km=8.0, load=120).validate()

    def test_invalid_sessions_are_rejected(self):
        cases = (
            Session("", TODAY, "cardio", 30),
            Session("anna", TODAY, "yoga", 30),
            Session("anna", TODAY, "cardio", 0),
            Session("anna", TODAY, "cardio", 2000),
            Session("anna", TODAY, "cardio", 30, distance_km=-1),
            Session("anna", TODAY, "cardio", 30, load=-5),
        )
        for session in cases:
            with self.assertRaises(ValueError):
                session.validate()

    def test_bad_date_is_rejected(self):
        from implementations.brain.fitness import _parse_date

        with self.assertRaises(ValueError):
            _parse_date("31.12.2026")


class TrainingJournalTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.journal = TrainingJournal(Path(self.temp.name) / "fit.db")

    def tearDown(self):
        self.temp.cleanup()

    def _log(self, day: date, kind: str = "cardio", load: float = 100.0,
             distance: float | None = 5.0) -> int:
        return self.journal.log(Session("anna", day, kind, 40, distance_km=distance,
                                        load=load))

    def test_logged_sessions_are_returned_in_order(self):
        self._log(TODAY)
        self._log(TODAY - timedelta(days=3))
        days = [item["day"] for item in self.journal.sessions("anna")]
        self.assertEqual(days, sorted(days))
        self.assertEqual(len(days), 2)

    def test_athletes_are_isolated(self):
        self._log(TODAY)
        self.assertEqual(self.journal.sessions("boris"), [])

    def test_weekly_buckets_cover_the_requested_window(self):
        self._log(TODAY)
        self._log(TODAY - timedelta(days=7))
        weeks = self.journal.weekly("anna", weeks=4, today=TODAY)
        self.assertEqual(len(weeks), 4)
        self.assertEqual(sum(item["sessions"] for item in weeks), 2)
        self.assertEqual(weeks[-1]["week_start"], "2026-12-28")
        self.assertEqual(sum(item["load"] for item in weeks), 200.0)

    def test_weeks_must_be_positive(self):
        with self.assertRaises(ValueError):
            self.journal.weekly("anna", weeks=0)

    def test_personal_bests_per_kind(self):
        self._log(TODAY, "cardio", load=100, distance=10)
        self._log(TODAY, "cardio", load=150, distance=8)
        self._log(TODAY, "strength", load=200, distance=None)
        bests = self.journal.personal_bests("anna")
        self.assertEqual(bests["cardio"]["distance_km"], 10.0)
        self.assertEqual(bests["cardio"]["load"], 150.0)
        self.assertEqual(bests["strength"]["load"], 200.0)
        self.assertNotIn("distance_km", bests["strength"])

    def test_trend_reports_direction(self):
        for index in range(4):
            self._log(TODAY - timedelta(weeks=3 - index), load=50.0 * (index + 1))
        trend = self.journal.trend("anna", "load", weeks=4)
        self.assertGreater(trend["slope"], 0)
        self.assertEqual(trend["direction"], "растёт")
        self.assertEqual(len(trend["series"]), 4)

    def test_flat_trend_is_stable(self):
        for index in range(3):
            self._log(TODAY - timedelta(weeks=index), load=100.0)
        self.assertEqual(self.journal.trend("anna", "load", weeks=3)["direction"],
                         "стабильно")

    def test_unknown_metric_is_rejected(self):
        with self.assertRaises(ValueError):
            self.journal.trend("anna", "power")

    def test_load_summary_without_data(self):
        summary = self.journal.load_summary("anna", today=TODAY)
        self.assertIsNone(summary["ratio"])
        self.assertEqual(summary["band"], "нет данных")
        self.assertEqual(summary["disclaimer"], DISCLAIMER)

    def test_load_summary_bands(self):
        for offset in range(28):
            self._log(TODAY - timedelta(days=offset), load=70.0)
        summary = self.journal.load_summary("anna", today=TODAY)
        self.assertAlmostEqual(summary["ratio"], 1.0, places=2)
        self.assertEqual(summary["band"], "в привычном диапазоне")

    def test_deletion_requires_confirmation_and_is_scoped(self):
        self._log(TODAY)
        self.journal.log(Session("boris", TODAY, "cardio", 30, load=50))
        with self.assertRaises(ValueError):
            self.journal.delete_athlete("anna")
        self.assertEqual(len(self.journal.sessions("anna")), 1)
        removed = self.journal.delete_athlete("anna", confirm=True)
        self.assertEqual(removed["deleted"], 1)
        self.assertEqual(self.journal.sessions("anna"), [])
        self.assertEqual(len(self.journal.sessions("boris")), 1)

    def test_chart_renders_weekly_totals(self):
        self._log(TODAY)
        svg = self.journal.chart("anna", metric="load")
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn("polyline", svg)
        self.assertIn("Нагрузка", svg)
        monday = TODAY - timedelta(days=TODAY.weekday())
        self.assertIn(monday.isoformat()[5:], svg)
        self.assertEqual(svg.count("<text"), len(self.journal.weekly("anna")) + 1)
        empty = self.journal.chart("nobody")
        self.assertIn("нет данных", empty)
        with self.assertRaises(ValueError):
            self.journal.chart("anna", metric="pace")
        with self.assertRaises(ValueError):
            render_svg([], metric="load", width=40, height=40)

    def test_csv_export_has_header_and_rows(self):
        self._log(TODAY)
        self._log(TODAY - timedelta(days=1), "strength", load=80, distance=None)
        rows = self.journal.export_csv("anna").strip().splitlines()
        self.assertEqual(rows[0], "day,kind,duration_min,distance_km,load,notes")
        self.assertEqual(len(rows), 3)


if __name__ == "__main__":
    unittest.main()
