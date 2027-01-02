"""Re-keying the sync store: all or nothing, and the old key stops working."""
import os
import pathlib
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

from implementations.brain.sync import SyncStore  # noqa: E402
from implementations.brain.sync_crypto import (  # noqa: E402
    InvalidTag,
    is_encrypted,
    master_key_from_secret,
)

OLD_KEY = master_key_from_secret("a" * 64)
NEW_KEY = master_key_from_secret("b" * 64)


class RotationTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "sync.db"
        self.old = SyncStore(self.db, crypto_key=OLD_KEY)
        self.old.init()
        for device, project, doc in (("phone", "p1", "note:1"),
                                     ("tab", "p2", "note:2")):
            self.old.register_device(device, project)
            self.old.apply(project, doc, device, base_revision=0,
                           payload={"text": f"hello {project}"},
                           op_id=f"op-{project}")
        self.new = SyncStore(self.db, crypto_key=NEW_KEY)

    def tearDown(self):
        self.temp.cleanup()

    def raw(self, table="sync_documents", column="payload_json"):
        with sqlite3.connect(self.db) as db:
            return [row[0] for row in
                    db.execute(f"SELECT {column} FROM {table}").fetchall()]

    def test_after_rotation_the_new_key_reads_everything(self):
        result = self.new.rotate_key(OLD_KEY)
        self.assertEqual(result["documents"], 2)
        self.assertEqual(result["operations"], 2)
        self.assertTrue(result["rotated"])
        self.assertEqual(self.new.get("p1", "note:1")["payload"],
                         {"text": "hello p1"})
        self.assertEqual(self.new.get("p2", "note:2")["payload"],
                         {"text": "hello p2"})

    def test_the_old_key_cannot_read_afterwards(self):
        self.new.rotate_key(OLD_KEY)
        with self.assertRaises(InvalidTag):
            self.old.get("p1", "note:1")

    def test_the_new_key_cannot_read_before_rotation(self):
        with self.assertRaises(InvalidTag):
            self.new.get("p1", "note:1")

    def test_stored_payloads_are_still_ciphertext(self):
        self.new.rotate_key(OLD_KEY)
        for blob in self.raw():
            self.assertTrue(is_encrypted(blob))
            self.assertNotIn("hello", blob)

    def test_a_dry_run_writes_nothing(self):
        result = self.new.rotate_key(OLD_KEY, dry_run=True)
        self.assertEqual(result["documents"], 2)
        self.assertFalse(result["rotated"])
        with self.assertRaises(InvalidTag):
            self.new.get("p1", "note:1")
        self.assertEqual(self.old.get("p1", "note:1")["payload"],
                         {"text": "hello p1"})

    def test_a_corrupted_row_aborts_the_whole_rotation(self):
        with sqlite3.connect(self.db) as db:
            db.execute("UPDATE sync_documents SET payload_json='enc1:AAAA'"
                       " WHERE project_id='p2'")
        with self.assertRaises(InvalidTag):
            self.new.rotate_key(OLD_KEY)
        self.assertEqual(self.old.get("p1", "note:1")["payload"],
                         {"text": "hello p1"})
        with self.assertRaises(InvalidTag):
            self.new.get("p1", "note:1")

    def test_rotation_needs_the_old_key(self):
        with self.assertRaises(ValueError):
            self.new.rotate_key(None)
        with self.assertRaises(ValueError):
            self.new.rotate_key("   ")

    def test_rotation_refuses_when_no_new_key_is_configured(self):
        plain = SyncStore(self.db)
        with self.assertRaises(ValueError):
            plain.rotate_key(OLD_KEY)

    def test_rotation_refuses_the_same_key_on_both_sides(self):
        with self.assertRaises(ValueError):
            self.new.rotate_key(NEW_KEY)

    def test_rotation_refuses_a_key_of_the_wrong_length(self):
        with self.assertRaises(ValueError):
            self.new.rotate_key(b"short")

    def test_rotating_twice_with_a_dead_key_fails_closed(self):
        self.new.rotate_key(OLD_KEY)
        with self.assertRaises(InvalidTag):
            self.new.rotate_key(OLD_KEY)
        self.assertEqual(self.new.get("p1", "note:1")["payload"],
                         {"text": "hello p1"})

    def test_plaintext_rows_are_counted_and_left_alone(self):
        plain_store = SyncStore(self.db)
        plain_store.register_device("laptop", "p3")
        plain_store.apply("p3", "note:3", "laptop", base_revision=0,
                          payload={"text": "cleartext"}, op_id="op-p3")
        result = self.new.rotate_key(OLD_KEY)
        self.assertGreaterEqual(result["plaintext_left"], 1)
        self.assertEqual(plain_store.get("p3", "note:3")["payload"],
                         {"text": "cleartext"})
        self.assertEqual(self.new.get("p1", "note:1")["payload"],
                         {"text": "hello p1"})

    def test_a_rotated_document_still_rejects_tampering(self):
        self.new.rotate_key(OLD_KEY)
        with sqlite3.connect(self.db) as db:
            blob = db.execute("SELECT payload_json FROM sync_documents"
                              " WHERE project_id='p1'").fetchone()[0]
            tampered = blob[:-8] + ("A" if blob[-8] != "A" else "B") + blob[-7:]
            db.execute("UPDATE sync_documents SET payload_json=? WHERE"
                       " project_id='p1'", (tampered,))
        with self.assertRaises(InvalidTag):
            self.new.get("p1", "note:1")


class BrainRotationTestCase(unittest.TestCase):
    """The Brain wrapper: the old secret comes from the environment."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {}, clear=False)
        self.env.start()
        os.environ.pop("OSIRIS_SYNC_KEY_OLD", None)

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def _brain(self, key):
        from implementations.brain.config import BrainConfig
        from implementations.brain.orchestrator import BrainCore
        config = BrainConfig(sqlite_path=pathlib.Path(self.temp.name) / "b.db",
                             offline=True, sync_key=key)
        return BrainCore(config)

    def _seed(self):
        brain = self._brain(OLD_KEY)
        brain.ensure_project("p1", "P1")
        brain.sync.register_device("phone", "p1")
        brain.sync.apply("p1", "note:1", "phone", base_revision=0,
                         payload={"text": "hello"}, op_id="op-1")
        return brain

    def test_the_old_secret_is_taken_from_the_environment(self):
        self._seed()
        rotated = self._brain(NEW_KEY)
        os.environ["OSIRIS_SYNC_KEY_OLD"] = "a" * 64
        result = rotated.sync_rotate_key()
        self.assertTrue(result["rotated"])
        self.assertEqual(rotated.sync.get("p1", "note:1")["payload"],
                         {"text": "hello"})

    def test_rotation_is_audited_without_key_material(self):
        self._seed()
        rotated = self._brain(NEW_KEY)
        rotated.sync_rotate_key(old_secret="a" * 64)
        events = [row for row in rotated.store.audit_events()
                  if row["event_type"] == "sync_key_rotated"]
        self.assertEqual(len(events), 1)
        self.assertIn('"documents":1', events[0]["payload_json"])
        self.assertNotIn("a" * 64, events[0]["payload_json"])

    def test_a_dry_run_is_not_audited(self):
        self._seed()
        rotated = self._brain(NEW_KEY)
        rotated.sync_rotate_key(old_secret="a" * 64, dry_run=True)
        kinds = [row["event_type"] for row in rotated.store.audit_events()]
        self.assertNotIn("sync_key_rotated", kinds)

    def test_a_missing_old_secret_is_refused_before_anything_happens(self):
        brain = self._brain(NEW_KEY)
        brain.ensure_project("p1", "P1")
        with self.assertRaises(ValueError):
            brain.sync_rotate_key()


if __name__ == "__main__":
    unittest.main()
