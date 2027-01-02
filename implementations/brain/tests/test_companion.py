"""EVA: consent before reading, provenance on every number, no diagnosis."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.companion import (  # noqa: E402
    DISCLAIMER, TRANSPARENCY, CompanionDesk, CompanionError, CompanionProfile,
    ConsentError, HealthObservation, MedicalBoundaryError, companion_system_prompt,
    medical_boundary, render_summary)
from implementations.brain.cli import main  # noqa: E402
from implementations.brain.guard import PERSONAS, persona_hint  # noqa: E402

DEVICE = HealthObservation(kind="resting_hr", value=58, unit="bpm",
                           measured_at="2026-12-30T08:00:00Z")
TYPED = HealthObservation(kind="resting_hr", value=61, unit="bpm",
                          measured_at="2026-12-30T20:00:00Z", source="user")


class CompanionDeskTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.desk = CompanionDesk(Path(self.temp.name) / "brain.db")
        self.desk.init()

    def tearDown(self):
        self.temp.cleanup()

    def reading_allowed(self, project: str = "me") -> None:
        self.desk.grant(project, "health_reading")

    def test_health_data_cannot_be_read_without_consent(self):
        with self.assertRaises(ConsentError) as caught:
            self.desk.timeline("me")
        self.assertIn("health_reading", str(caught.exception))
        with self.assertRaises(ConsentError):
            self.desk.record_observation("me", DEVICE)
        with self.assertRaises(ConsentError):
            self.desk.summary("me", "resting_hr")

    def test_consent_is_per_purpose(self):
        self.desk.grant("me", "notifications")
        with self.assertRaises(ConsentError):
            self.desk.timeline("me")
        self.assertTrue(self.desk.consent("me", "notifications")["granted"])
        self.assertFalse(self.desk.consent("me", "health_reading")["granted"])

    def test_revocation_stops_future_access(self):
        self.reading_allowed()
        self.desk.record_observation("me", DEVICE)
        self.desk.revoke("me", "health_reading")
        with self.assertRaises(ConsentError):
            self.desk.timeline("me")
        with self.assertRaises(ConsentError):
            self.desk.record_observation("me", DEVICE)
        self.assertEqual(self.desk.consent("me", "health_reading")["granted"],
                         False)

    def test_revoking_an_ungranted_purpose_is_reported(self):
        with self.assertRaises(CompanionError) as caught:
            self.desk.revoke("me", "microphone_session")
        self.assertIn("не выдавалось", str(caught.exception))

    def test_an_unknown_purpose_is_refused(self):
        with self.assertRaises(CompanionError) as caught:
            self.desk.grant("me", "everything")
        self.assertIn("health_reading", str(caught.exception))

    def test_an_observation_keeps_unit_time_and_provenance(self):
        self.reading_allowed()
        stored = self.desk.record_observation("me", DEVICE)
        self.assertEqual(stored["unit"], "bpm")
        self.assertEqual(stored["source"], "device")
        self.assertEqual(stored["measured_at"], "2026-12-30T08:00:00+00:00")
        self.desk.record_observation("me", TYPED)
        sources = [item["source"] for item in self.desk.timeline("me")]
        self.assertEqual(sorted(sources), ["device", "user"])

    def test_an_unknown_unit_is_refused(self):
        self.reading_allowed()
        with self.assertRaises(CompanionError) as caught:
            self.desk.record_observation("me", HealthObservation(
                kind="x", value=1, unit="furlong", measured_at="2026-12-30"))
        self.assertIn("unit", str(caught.exception))

    def test_a_future_measurement_is_refused(self):
        self.reading_allowed()
        with self.assertRaises(CompanionError) as caught:
            self.desk.record_observation("me", HealthObservation(
                kind="hr", value=60, unit="bpm", measured_at="2099-01-01"))
        self.assertIn("future", str(caught.exception))

    def test_a_summary_names_its_gaps_and_carries_the_disclaimer(self):
        self.reading_allowed()
        self.desk.record_observation("me", DEVICE)
        self.desk.record_observation("me", TYPED)
        summary = self.desk.summary("me", "resting_hr")
        self.assertEqual(summary["count"], 2)
        self.assertEqual(summary["by_source"]["device"], 1)
        self.assertEqual(summary["by_source"]["user"], 1)
        self.assertIsNone(summary["diagnosis"])
        self.assertEqual(summary["disclaimer"], DISCLAIMER)
        self.assertTrue(any("устройством" in gap for gap in summary["gaps"]))
        self.assertIn("не медицинское заключение", summary["disclaimer"])

    def test_a_summary_reports_staleness(self):
        self.reading_allowed()
        self.desk.record_observation("me", HealthObservation(
            kind="weight", value=80, unit="kg", measured_at="2026-01-01"))
        summary = self.desk.summary("me", "weight")
        self.assertTrue(summary["stale"])
        self.assertTrue(any("старше" in gap for gap in summary["gaps"]))

    def test_mixed_units_are_refused_rather_than_averaged(self):
        self.reading_allowed()
        self.desk.record_observation("me", DEVICE)
        self.desk.record_observation("me", HealthObservation(
            kind="resting_hr", value=58, unit="Hz",
            measured_at="2026-12-30T21:00:00Z"))
        with self.assertRaises(CompanionError) as caught:
            self.desk.summary("me", "resting_hr")
        self.assertIn("разных единицах", str(caught.exception))

    def test_an_empty_summary_says_there_is_no_data(self):
        self.reading_allowed()
        summary = self.desk.summary("me", "glucose")
        self.assertEqual(summary["count"], 0)
        self.assertIn("нет наблюдений", summary["gaps"])
        self.assertIn("наблюдений нет", render_summary(summary))

    def test_audit_records_the_action_but_no_health_value(self):
        self.reading_allowed()
        self.desk.record_observation("me", DEVICE)
        entries = self.desk.audit("me")
        actions = [item["action"] for item in entries]
        self.assertIn("consent_granted", actions)
        self.assertIn("observation_recorded", actions)
        # Only the descriptive fields matter: the timestamp legitimately can
        # contain "58", so the check is applied to what the audit says happened.
        described = json.dumps([{key: item[key] for key in ("action", "purpose",
                                                            "detail")}
                                for item in entries], ensure_ascii=False)
        self.assertNotIn("58", described)
        self.assertNotIn("value", described)
        self.assertIn("resting_hr/device", described)

    def test_export_returns_everything_and_delete_needs_consent(self):
        self.reading_allowed()
        self.desk.record_observation("me", DEVICE)
        exported = self.desk.export("me")
        self.assertEqual(len(exported["observations"]), 1)
        self.assertEqual(exported["observations"][0]["unit"], "bpm")
        with self.assertRaises(CompanionError):
            self.desk.delete("me")
        result = self.desk.delete("me", confirm=True)
        self.assertEqual(result["observations_removed"], 1)
        self.assertEqual(self.desk.export("me")["observations"], [])

    def test_the_default_profile_is_disclosed_as_ai(self):
        profile = self.desk.profile("me")
        self.assertFalse(profile["configured"])
        self.assertEqual(profile["name"], "EVA")
        self.assertTrue(profile["ai_disclosure"])
        self.assertIn(TRANSPARENCY, profile["persona"])

    def test_a_profile_edit_is_stored_and_audited(self):
        saved = self.desk.set_profile("me", CompanionProfile(
            name="Ева", language="ru", warmth=0.8, initiative=0.4,
            memory_preference="minimal"))
        self.assertEqual(saved["name"], "Ева")
        self.assertEqual(saved["warmth"], 0.8)
        self.assertTrue(saved["configured"])
        self.assertIn("Ева", saved["persona"])
        self.assertIn("profile_set", [item["action"]
                                      for item in self.desk.audit("me")])

    def test_ai_disclosure_cannot_be_turned_off(self):
        with self.assertRaises(CompanionError) as caught:
            self.desk.set_profile("me", CompanionProfile(ai_disclosure=False))
        self.assertIn("ИИ", str(caught.exception))

    def test_a_profile_outside_its_bounds_is_refused(self):
        with self.assertRaises(CompanionError):
            self.desk.set_profile("me", CompanionProfile(warmth=1.5))
        with self.assertRaises(CompanionError):
            self.desk.set_profile("me", CompanionProfile(memory_preference="all"))


class MedicalBoundaryTestCase(unittest.TestCase):
    def test_a_diagnosis_question_is_refused(self):
        with self.assertRaises(MedicalBoundaryError) as caught:
            medical_boundary("Какой у меня диагноз по этим данным?")
        self.assertIn("не ставит диагнозы", str(caught.exception))

    def test_a_dosage_question_is_refused(self):
        with self.assertRaises(MedicalBoundaryError):
            medical_boundary("какую дозу лекарства принять")

    def test_an_emergency_points_at_emergency_services(self):
        with self.assertRaises(MedicalBoundaryError) as caught:
            medical_boundary("у меня болит сердце и не могу дышать")
        self.assertIn("экстренной помощи", str(caught.exception))

    def test_an_ordinary_question_passes(self):
        medical_boundary("Напомни, когда я последний раз мерил пульс")

    def test_the_persona_prompt_states_the_limits(self):
        prompt = companion_system_prompt(CompanionProfile(warmth=0.9))
        self.assertIn("ИИ", prompt)
        self.assertIn(DISCLAIMER, prompt)
        self.assertIn("0.9", prompt)


class PersonaRegistryTestCase(unittest.TestCase):
    def test_eva_and_the_analyst_are_named_personas(self):
        self.assertIn("eva", PERSONAS)
        self.assertIn("analyst", PERSONAS)
        self.assertIn("компаньон", persona_hint("eva"))
        self.assertIn("источник", persona_hint("Analyst"))

    def test_an_unknown_persona_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            persona_hint("wizard")
        self.assertIn("analytical", str(caught.exception))


class ImportSamplesTestCase(unittest.TestCase):
    """A wearable export is imported whole, or not at all."""

    FIXTURE = Path(__file__).resolve().parent / "fixtures" / "wearable_export.json"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.store.create_project("health", "Health")
        self.brain.eva_consent("health", "health_reading", grant=True)

    def tearDown(self):
        self.temp.cleanup()

    def samples(self):
        data = json.loads(self.FIXTURE.read_text(encoding="utf-8"))
        return data["observations"]

    def test_a_fixture_export_is_imported_with_its_provenance(self):
        report = self.brain.import_health_samples("health", self.samples())
        self.assertEqual(report["received"], 4)
        self.assertEqual(report["imported"], 4)
        self.assertEqual(report["skipped_duplicates"], 0)
        self.assertEqual(report["kinds"], {"resting_hr": 3, "steps": 1})
        timeline = self.brain.health_timeline("health")["observations"]
        self.assertEqual({item["source"] for item in timeline},
                         {"device", "user"})
        self.assertEqual({item["unit"] for item in timeline}, {"bpm", "count"})

    def test_importing_the_same_export_twice_adds_nothing(self):
        self.brain.import_health_samples("health", self.samples())
        again = self.brain.import_health_samples("health", self.samples())
        self.assertEqual(again["imported"], 0)
        self.assertEqual(again["skipped_duplicates"], 4)
        self.assertEqual(len(self.brain.health_timeline("health")["observations"]),
                         4)

    def test_a_dry_run_writes_nothing(self):
        report = self.brain.import_health_samples("health", self.samples(),
                                                  dry_run=True)
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["imported"], 4)
        self.assertEqual(self.brain.health_timeline("health")["observations"], [])

    def test_one_bad_sample_stops_the_whole_import(self):
        samples = self.samples()
        samples[2] = dict(samples[2], unit="furlong")
        with self.assertRaises(CompanionError) as caught:
            self.brain.import_health_samples("health", samples)
        self.assertIn("sample 2", str(caught.exception))
        self.assertEqual(self.brain.health_timeline("health")["observations"], [])

    def test_a_future_timestamp_is_refused(self):
        samples = self.samples()
        samples[0] = dict(samples[0], measured_at="2099-01-01T00:00:00Z")
        with self.assertRaises(CompanionError) as caught:
            self.brain.import_health_samples("health", samples)
        self.assertIn("future", str(caught.exception))

    def test_an_unknown_source_is_refused(self):
        samples = self.samples()
        samples[0] = dict(samples[0], source="vendor-cloud")
        with self.assertRaises(CompanionError):
            self.brain.import_health_samples("health", samples)

    def test_import_without_consent_is_refused(self):
        self.brain.eva_consent("health", "health_reading", revoke=True)
        with self.assertRaises(ConsentError):
            self.brain.import_health_samples("health", self.samples())

    def test_an_empty_export_is_refused(self):
        with self.assertRaises(CompanionError):
            self.brain.import_health_samples("health", [])

    def test_the_audit_records_counts_and_no_values(self):
        self.brain.import_health_samples("health", self.samples())
        entries = self.brain.eva_audit("health")
        imported = [item for item in entries
                    if item["action"] == "observations_imported"]
        self.assertEqual(len(imported), 1)
        self.assertIn("4 imported", imported[0]["detail"])
        for value in ("58", "61", "8400", "bpm"):
            self.assertNotIn(value, imported[0]["detail"])

    def test_the_cli_imports_a_file(self):
        argv = ["--db", str(self.db), "--offline", "eva", "--project", "health",
                "--import", str(self.FIXTURE)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(argv)
        self.assertEqual(code, 0, out.getvalue())
        report = json.loads(out.getvalue())
        self.assertEqual(report["imported"], 4)


class BrainCompanionTestCase(unittest.TestCase):
    """The same rules hold through BrainCore, not only the desk."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(Path(self.temp.name) / "brain.db")
        self.brain.ensure_project("me", "Me")

    def tearDown(self):
        self.temp.cleanup()

    def test_a_health_record_needs_the_grant_through_the_brain(self):
        with self.assertRaises(ConsentError):
            self.brain.record_health_observation("me", {
                "kind": "resting_hr", "value": 58, "unit": "bpm",
                "measured_at": "2026-12-30T08:00:00Z"})
        self.brain.eva_consent("me", "health_reading", grant=True)
        stored = self.brain.record_health_observation("me", {
            "kind": "resting_hr", "value": 58, "unit": "bpm",
            "measured_at": "2026-12-30T08:00:00Z"})
        self.assertEqual(stored["unit"], "bpm")
        summary = self.brain.health_summary("me", "resting_hr")
        self.assertIn("resting_hr", summary["text"])
        self.assertIsNone(summary["diagnosis"])

    def test_the_audit_log_keeps_purpose_but_not_values(self):
        self.brain.eva_consent("me", "health_reading", grant=True)
        self.brain.record_health_observation("me", {
            "kind": "resting_hr", "value": 58, "unit": "bpm",
            "measured_at": "2026-12-30T08:00:00Z"})
        events = [event for event in self.brain.store.audit_events("me")
                  if event["event_type"].startswith("eva_")]
        payloads = [json.loads(event["payload_json"]) for event in events]
        self.assertIn("health_reading",
                      [item.get("purpose") for item in payloads])
        self.assertIn("resting_hr/device",
                      [item.get("detail") for item in payloads])
        for payload in payloads:
            self.assertNotIn("58", json.dumps(payload))
            self.assertNotIn("value", payload)

    def test_a_clinical_question_never_reaches_a_model(self):
        with self.assertRaises(MedicalBoundaryError):
            self.brain.ask_eva("me", "чем лечить повышенное давление?")

    def test_an_ordinary_question_returns_the_persona(self):
        answer = self.brain.ask_eva("me", "Как меня зовут в этом проекте?")
        self.assertFalse(answer["model_called"])
        self.assertIn("EVA", answer["persona"])

    def test_a_profile_change_survives_a_restart(self):
        self.brain.configure_eva("me", name="Ева", warmth=0.9,
                                 memory_preference="session")
        again = support.make_brain(Path(self.temp.name) / "brain.db")
        profile = again.eva_profile("me")
        self.assertEqual(profile["name"], "Ева")
        self.assertEqual(profile["warmth"], 0.9)
        self.assertEqual(profile["memory_preference"], "session")


if __name__ == "__main__":
    unittest.main()
