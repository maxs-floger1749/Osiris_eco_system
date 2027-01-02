"""Ontology: typed objects, governed actions, markings and lineage."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402
from implementations.brain.companion import ConsentError  # noqa: E402
from implementations.brain.ontology import MAX_DEPTH, OntologyError  # noqa: E402

ASSET = {
    "name": {"type": "string", "required": True},
    "pressure": {"type": "number"},
    "owner": {"type": "string", "marking": "pii"},
    "inspected": {"type": "boolean"},
    "installed_at": {"type": "datetime"},
}


class OntologyTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("plant", "Plant")
        self.brain.ensure_project("other", "Other")
        for project in ("plant", "other"):
            self.brain.eva_consent(project, "ontology_write", grant=True)
        self.ont = self.brain.ontology
        self.ont.define_object_type("plant", "Asset", ASSET,
                                    description="equipment")
        self.ont.define_object_type("other", "Asset", ASSET)
        self.ont.define_link_type("plant", "has_part", "Asset", "Asset")
        self.ont.define_action("plant", "update_pressure", "Asset",
                               requires_approval=True)

    def tearDown(self):
        self.temp.cleanup()

    def asset(self, key, **properties):
        defaults = {"name": key.upper(), "pressure": 1.0}
        defaults.update(properties)
        return self.ont.upsert_object("plant", "Asset", key, defaults)

    # ---------------------------------------------------------------- schema
    def test_a_type_needs_declared_property_types(self):
        with self.assertRaises(OntologyError):
            self.ont.define_object_type("plant", "Bad",
                                        {"x": {"type": "money"}})
        with self.assertRaises(OntologyError):
            self.ont.define_object_type("plant", "Empty", {})

    def test_unknown_types_are_refused_by_objects_and_links(self):
        with self.assertRaises(OntologyError):
            self.ont.upsert_object("plant", "Ghost", "g1", {"name": "g"})
        with self.assertRaises(OntologyError):
            self.ont.define_link_type("plant", "bad_link", "Asset", "Ghost")

    def test_link_endpoints_must_match_the_declared_types(self):
        self.asset("pump-1")
        self.ont.define_object_type("plant", "Part",
                                    {"name": {"type": "string"}})
        self.ont.upsert_object("plant", "Part", "seal-1", {"name": "Seal"})
        with self.assertRaises(OntologyError):
            self.ont.link_objects("plant", "has_part", "Asset:pump-1",
                                  "Part:seal-1")

    # --------------------------------------------------------------- objects
    def test_properties_are_validated_against_the_type(self):
        with self.assertRaises(OntologyError):
            self.ont.upsert_object("plant", "Asset", "p1", {"pressure": 1.0})
        with self.assertRaises(OntologyError):
            self.ont.upsert_object("plant", "Asset", "p1",
                                   {"name": "P", "unknown": 1})
        with self.assertRaises(OntologyError):
            self.ont.upsert_object("plant", "Asset", "p1",
                                   {"name": "P", "pressure": "high"})
        with self.assertRaises(OntologyError):
            self.ont.upsert_object("plant", "Asset", "p1",
                                   {"name": "P", "inspected": "yes"})
        with self.assertRaises(OntologyError):
            self.ont.upsert_object("plant", "Asset", "p1",
                                   {"name": "P", "installed_at": "yesterday"})

    def test_a_valid_object_round_trips_with_typed_values(self):
        created = self.asset("pump-1", pressure=4.2, inspected=True,
                             installed_at="2026-01-02T03:04:05+00:00")
        self.assertEqual(created["object_id"], "Asset:pump-1")
        fetched = self.ont.object("plant", "Asset:pump-1")
        self.assertEqual(fetched["properties"]["pressure"], 4.2)
        self.assertIs(fetched["properties"]["inspected"], True)
        self.assertEqual(fetched["properties"]["installed_at"],
                         "2026-01-02T03:04:05+00:00")

    def test_merge_updates_only_the_given_properties(self):
        self.asset("pump-1", pressure=4.2, inspected=False)
        self.ont.upsert_object("plant", "Asset", "pump-1", {"pressure": 9.0},
                               merge=True)
        merged = self.ont.object("plant", "Asset:pump-1")
        self.assertEqual(merged["properties"]["pressure"], 9.0)
        self.assertIs(merged["properties"]["inspected"], False)

    def test_replacement_without_merge_drops_missing_properties(self):
        self.asset("pump-1", pressure=4.2, inspected=True)
        self.ont.upsert_object("plant", "Asset", "pump-1",
                               {"name": "PUMP-1", "pressure": 3.0})
        replaced = self.ont.object("plant", "Asset:pump-1")
        self.assertNotIn("inspected", replaced["properties"])

    def test_projects_do_not_see_each_other(self):
        self.asset("pump-1")
        self.assertEqual(self.ont.objects("other")["objects"], [])
        with self.assertRaises(OntologyError):
            self.ont.object("other", "Asset:pump-1")

    def test_deletion_needs_confirmation_and_removes_links(self):
        self.asset("pump-1")
        self.asset("valve-1")
        self.ont.link_objects("plant", "has_part", "Asset:pump-1",
                              "Asset:valve-1")
        with self.assertRaises(OntologyError):
            self.ont.delete_object("plant", "Asset:pump-1")
        self.assertTrue(self.ont.delete_object("plant", "Asset:pump-1",
                                               confirm=True)["deleted"])
        self.assertEqual(self.ont.links("plant", "Asset:valve-1"), [])

    def test_search_matches_business_keys_and_string_properties(self):
        self.asset("pump-1", name="Feed pump")
        self.asset("valve-1", name="Isolation valve")
        hits = self.ont.search("plant", "valve")
        self.assertEqual([item["business_key"] for item in hits["results"]],
                         ["valve-1"])

    # -------------------------------------------------------------- markings
    def test_a_marked_object_is_withheld_until_clearance_exists(self):
        self.ont.grant_marking("plant", "pii")
        self.ont.upsert_object("plant", "Asset", "secret-1",
                               {"name": "SECRET", "owner": "anna"},
                               markings=["pii"])
        self.ont.revoke_marking("plant", "pii")
        listing = self.ont.objects("plant")
        self.assertEqual(listing["objects"], [])
        self.assertEqual(listing["hidden"], 1)
        with self.assertRaises(OntologyError) as caught:
            self.ont.object("plant", "Asset:secret-1")
        self.assertIn("скрыт", str(caught.exception))

    def test_writing_a_marked_object_needs_clearance_too(self):
        with self.assertRaises(OntologyError):
            self.ont.upsert_object("plant", "Asset", "secret-1",
                                   {"name": "SECRET"}, markings=["pii"])

    def test_a_marked_property_is_redacted_and_listed(self):
        self.ont.grant_marking("plant", "pii")
        self.asset("pump-1", owner="anna")
        self.ont.revoke_marking("plant", "pii")
        rendered = self.ont.object("plant", "Asset:pump-1")
        self.assertNotIn("owner", rendered["properties"])
        self.assertEqual(rendered["redacted"], ["owner"])
        self.ont.grant_marking("plant", "pii")
        self.assertEqual(self.ont.object("plant", "Asset:pump-1")["properties"]
                         ["owner"], "anna")

    def test_a_marked_property_cannot_be_written_without_clearance(self):
        with self.assertRaises(OntologyError):
            self.ont.upsert_object("plant", "Asset", "pump-1",
                                   {"name": "P", "owner": "anna"})

    # --------------------------------------------------------------- actions
    def test_an_action_is_staged_and_changes_nothing(self):
        self.asset("pump-1", pressure=4.2)
        staged = self.ont.apply_action("plant", "update_pressure",
                                       "Asset:pump-1", {"pressure": 5.1},
                                       requested_by="agent")
        self.assertEqual(staged["status"], "staged")
        self.assertEqual(self.ont.object("plant", "Asset:pump-1")["properties"]
                         ["pressure"], 4.2)
        pending = self.brain.store.list_approvals("plant", status="pending")
        self.assertEqual([item["approval_id"] for item in pending],
                         [staged["approval_id"]])

    def test_an_approved_action_applies_and_the_approval_is_single_use(self):
        self.asset("pump-1", pressure=4.2)
        staged = self.ont.apply_action("plant", "update_pressure",
                                       "Asset:pump-1", {"pressure": 5.1},
                                       requested_by="agent")
        self.brain.store.decide_approval("plant", staged["approval_id"], True,
                                         "operator")
        applied = self.ont.apply_action("plant", "update_pressure",
                                        "Asset:pump-1", {"pressure": 5.1},
                                        approval_id=staged["approval_id"])
        self.assertEqual(applied["status"], "applied")
        self.assertEqual(self.ont.object("plant", "Asset:pump-1")["properties"]
                         ["pressure"], 5.1)
        with self.assertRaises(Exception):
            self.ont.apply_action("plant", "update_pressure", "Asset:pump-1",
                                  {"pressure": 5.1},
                                  approval_id=staged["approval_id"])

    def test_an_approval_is_bound_to_the_patch_it_was_granted_for(self):
        self.asset("pump-1", pressure=4.2)
        staged = self.ont.apply_action("plant", "update_pressure",
                                       "Asset:pump-1", {"pressure": 5.1},
                                       requested_by="agent")
        self.brain.store.decide_approval("plant", staged["approval_id"], True,
                                         "operator")
        with self.assertRaises(Exception):
            self.ont.apply_action("plant", "update_pressure", "Asset:pump-1",
                                  {"pressure": 9.9},
                                  approval_id=staged["approval_id"])
        self.assertEqual(self.ont.object("plant", "Asset:pump-1")["properties"]
                         ["pressure"], 4.2)

    def test_an_action_cannot_touch_an_object_of_another_type(self):
        self.ont.define_object_type("plant", "Part",
                                    {"name": {"type": "string"}})
        self.ont.upsert_object("plant", "Part", "seal-1", {"name": "Seal"})
        with self.assertRaises(OntologyError):
            self.ont.apply_action("plant", "update_pressure", "Part:seal-1",
                                  {"name": "Seal"})

    def test_an_undeclared_property_in_a_patch_is_refused(self):
        self.asset("pump-1")
        with self.assertRaises(OntologyError):
            self.ont.apply_action("plant", "update_pressure", "Asset:pump-1",
                                  {"owner": "anna"})

    def test_an_action_without_approval_applies_immediately(self):
        self.ont.define_action("plant", "mark_inspected", "Asset",
                               requires_approval=False)
        self.asset("pump-1", inspected=False)
        applied = self.ont.apply_action("plant", "mark_inspected",
                                        "Asset:pump-1", {"inspected": True})
        self.assertEqual(applied["status"], "applied")
        self.assertIs(self.ont.object("plant", "Asset:pump-1")["properties"]
                      ["inspected"], True)

    def test_writing_the_ontology_needs_consent(self):
        self.brain.eva_consent("other", "ontology_write", revoke=True)
        with self.assertRaises(ConsentError):
            self.brain.ontology_put_object("other", "Asset", "x1",
                                           {"name": "X"})
        with self.assertRaises(ConsentError):
            self.brain.ontology_define_object_type("other", "Part",
                                                   {"name": {"type": "string"}})

    # -------------------------------------------------------------- traversal
    def test_traversal_is_bounded_and_returns_edges(self):
        self.asset("pump-1")
        self.asset("valve-1")
        self.asset("seal-1")
        self.ont.link_objects("plant", "has_part", "Asset:pump-1",
                              "Asset:valve-1")
        self.ont.link_objects("plant", "has_part", "Asset:valve-1",
                              "Asset:seal-1")
        one = self.ont.traverse("plant", "Asset:pump-1", depth=1)
        self.assertEqual({node["business_key"] for node in one["nodes"]},
                         {"pump-1", "valve-1"})
        two = self.ont.traverse("plant", "Asset:pump-1", depth=2)
        self.assertEqual(len(two["nodes"]), 3)
        self.assertEqual(len(two["edges"]), 2)
        with self.assertRaises(OntologyError):
            self.ont.traverse("plant", "Asset:pump-1", depth=MAX_DEPTH + 1)

    def test_traversal_does_not_leak_withheld_objects(self):
        self.asset("pump-1")
        self.ont.grant_marking("plant", "pii")
        self.ont.upsert_object("plant", "Asset", "secret-1",
                               {"name": "SECRET"}, markings=["pii"])
        self.ont.link_objects("plant", "has_part", "Asset:pump-1",
                              "Asset:secret-1")
        self.ont.revoke_marking("plant", "pii")
        reached = self.ont.traverse("plant", "Asset:pump-1", depth=1)
        self.assertEqual([node["business_key"] for node in reached["nodes"]],
                         ["pump-1"])

    # --------------------------------------------------------------- lineage
    def test_lineage_counts_objects_per_source(self):
        self.ont.register_source("plant", "scada", "external")
        self.asset("pump-1")
        self.ont.upsert_object("plant", "Asset", "pump-2",
                               {"name": "PUMP-2", "pressure": 2.0},
                               source_id="scada")
        self.ont.upsert_object("plant", "Asset", "pump-3",
                               {"name": "PUMP-3", "pressure": 3.0},
                               source_id="scada")
        lineage = self.ont.lineage("plant")
        self.assertEqual(lineage["sources"][0]["source_id"], "scada")
        self.assertEqual(lineage["sources"][0]["objects"], 2)
        self.assertEqual(lineage["unattributed"], {"Asset": 1})

    def test_unknown_source_kind_is_refused(self):
        with self.assertRaises(OntologyError):
            self.ont.register_source("plant", "s1", "telepathy")

    # -------------------------------------------------------------- auditing
    def test_every_change_is_in_the_hash_chained_log(self):
        self.asset("pump-1", pressure=4.2)
        staged = self.ont.apply_action("plant", "update_pressure",
                                       "Asset:pump-1", {"pressure": 5.1},
                                       requested_by="agent")
        self.brain.store.decide_approval("plant", staged["approval_id"], True,
                                         "operator")
        self.ont.apply_action("plant", "update_pressure", "Asset:pump-1",
                              {"pressure": 5.1},
                              approval_id=staged["approval_id"])
        kinds = [event["event_type"] for event
                 in self.brain.store.audit_events("plant")]
        for expected in ("ontology_type_defined", "ontology_action_defined",
                         "ontology_object_created", "ontology_action_applied"):
            self.assertIn(expected, kinds)
        self.assertTrue(self.brain.store.verify_audit_chain())

    def test_the_action_event_records_names_not_values(self):
        self.asset("pump-1", pressure=4.2)
        self.ont.define_action("plant", "direct", "Asset",
                               requires_approval=False)
        self.ont.apply_action("plant", "direct", "Asset:pump-1",
                              {"pressure": 7.7})
        payloads = [json.loads(event["payload_json"]) for event
                    in self.brain.store.audit_events("plant")
                    if event["event_type"] == "ontology_action_applied"]
        self.assertEqual(payloads[-1]["properties"], ["pressure"])
        self.assertNotIn("7.7", json.dumps(payloads[-1]))

    def test_the_summary_reports_withheld_objects(self):
        self.asset("pump-1")
        self.ont.grant_marking("plant", "pii")
        self.ont.upsert_object("plant", "Asset", "secret-1",
                               {"name": "SECRET"}, markings=["pii"])
        self.ont.revoke_marking("plant", "pii")
        summary = self.ont.summary("plant")
        self.assertEqual(summary["objects"], 2)
        self.assertEqual(summary["marked_objects"], 1)
        self.assertEqual(summary["objects_withheld"], 1)


if __name__ == "__main__":
    unittest.main()
