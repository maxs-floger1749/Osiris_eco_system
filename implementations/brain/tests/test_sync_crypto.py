"""Authenticated encryption for sync payloads and its storage integration."""
from __future__ import annotations

import base64
import pathlib
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

import support  # noqa: E402
from implementations.brain.config import BrainConfig  # noqa: E402
from implementations.brain.sync import SyncConflict, SyncStore  # noqa: E402
from implementations.brain.sync_crypto import (  # noqa: E402
    PREFIX,
    InvalidTag,
    decrypt,
    document_aad,
    encrypt,
    is_encrypted,
    key_from_env,
    master_key_from_secret,
    project_key,
)

KEY = master_key_from_secret("a" * 64)
OTHER_KEY = master_key_from_secret("b" * 64)
MARKER = "SENTINEL-PLAINTEXT-MARKER"


class ContainerTestCase(unittest.TestCase):
    def test_round_trip(self):
        blob = encrypt(KEY, b"hello", aad=b"p1|doc")
        self.assertTrue(is_encrypted(blob))
        self.assertEqual(decrypt(KEY, blob, aad=b"p1|doc"), b"hello")

    def test_empty_plaintext_round_trips(self):
        blob = encrypt(KEY, b"")
        self.assertEqual(decrypt(KEY, blob), b"")

    def test_each_container_uses_a_fresh_nonce(self):
        first = encrypt(KEY, b"same")
        second = encrypt(KEY, b"same")
        self.assertNotEqual(first, second)

    def test_a_flipped_byte_breaks_authentication(self):
        blob = encrypt(KEY, b"hello", aad=b"aad")
        container = bytearray(base64.b64decode(blob[len(PREFIX):]))
        container[20] ^= 0x01
        tampered = PREFIX + base64.b64encode(bytes(container)).decode()
        with self.assertRaises(InvalidTag):
            decrypt(KEY, tampered, aad=b"aad")

    def test_truncation_and_garbage_are_refused(self):
        blob = encrypt(KEY, b"hello")
        container = base64.b64decode(blob[len(PREFIX):])
        with self.assertRaises(InvalidTag):
            decrypt(KEY, PREFIX + base64.b64encode(container[:10]).decode())
        with self.assertRaises(InvalidTag):
            decrypt(KEY, PREFIX + "not-base64!!")
        with self.assertRaises(InvalidTag):
            decrypt(KEY, "plain json")

    def test_another_key_does_not_decrypt(self):
        blob = encrypt(KEY, b"hello", aad=b"aad")
        with self.assertRaises(InvalidTag):
            decrypt(OTHER_KEY, blob, aad=b"aad")

    def test_associated_data_binds_the_container(self):
        blob = encrypt(KEY, b"hello", aad=document_aad("p1", "task:1"))
        with self.assertRaises(InvalidTag):
            decrypt(KEY, blob, aad=document_aad("p2", "task:1"))
        with self.assertRaises(InvalidTag):
            decrypt(KEY, blob, aad=document_aad("p1", "task:2"))

    def test_keys_are_derived_per_project(self):
        self.assertNotEqual(project_key(KEY, "p1"), project_key(KEY, "p2"))
        self.assertEqual(project_key(KEY, "p1"), project_key(KEY, "p1"))

    def test_secret_accepts_hex_base64_and_passphrases(self):
        self.assertEqual(len(master_key_from_secret("a" * 64)), 32)
        self.assertEqual(len(master_key_from_secret(
            base64.b64encode(b"k" * 32).decode())), 32)
        self.assertEqual(len(master_key_from_secret("correct horse battery staple")), 32)
        with self.assertRaises(ValueError):
            master_key_from_secret("")
        self.assertIsNone(key_from_env("OSIRIS_SYNC_KEY_UNSET_FOR_TEST"))


class EncryptedStoreTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "brain.db"

    def tearDown(self):
        self.temp.cleanup()

    def _raw(self, table="sync_documents", column="payload_json"):
        with sqlite3.connect(self.db) as db:
            rows = db.execute(f"SELECT {column} FROM {table}").fetchall()
        return [row[0] for row in rows]

    def test_documents_are_not_stored_in_cleartext(self):
        store = SyncStore(self.db, crypto_key=KEY)
        store.init()
        store.register_device("phone", "p1")
        store.apply("p1", "note:1", "phone", base_revision=0,
                    payload={"title": MARKER}, op_id="op-1")
        stored = self._raw()
        self.assertTrue(all(is_encrypted(value) for value in stored))
        self.assertFalse(any(MARKER in value for value in stored))
        self.assertFalse(any(MARKER in value for value in self._raw("sync_ops")))
        self.assertEqual(store.get("p1", "note:1")["payload"], {"title": MARKER})

    def test_plaintext_rows_stay_readable_and_can_be_migrated(self):
        plain = SyncStore(self.db)
        plain.init()
        plain.register_device("phone", "p1")
        plain.apply("p1", "note:1", "phone", base_revision=0,
                    payload={"title": MARKER}, op_id="op-1")
        self.assertTrue(any(MARKER in value for value in self._raw()))

        encrypted = SyncStore(self.db, crypto_key=KEY)
        encrypted.init()
        self.assertEqual(encrypted.get("p1", "note:1")["payload"], {"title": MARKER})
        result = encrypted.encrypt_at_rest()
        self.assertGreaterEqual(result["encrypted"], 1)
        self.assertFalse(any(MARKER in value for value in self._raw()))
        self.assertEqual(encrypted.get("p1", "note:1")["payload"], {"title": MARKER})
        self.assertEqual(encrypted.encrypt_at_rest()["encrypted"], 0)

    def test_a_key_is_required_to_read_encrypted_rows(self):
        store = SyncStore(self.db, crypto_key=KEY)
        store.init()
        store.register_device("phone", "p1")
        store.apply("p1", "note:1", "phone", base_revision=0,
                    payload={"title": MARKER}, op_id="op-1")
        blind = SyncStore(self.db)
        blind.init()
        with self.assertRaises(InvalidTag) as caught:
            blind.get("p1", "note:1")
        self.assertIn("OSIRIS_SYNC_KEY", str(caught.exception))

    def test_conflicts_and_resolution_survive_encryption(self):
        store = SyncStore(self.db, crypto_key=KEY)
        store.init()
        store.register_device("phone", "p1")
        store.apply("p1", "note:1", "phone", base_revision=0,
                    payload={"v": 1}, op_id="op-1")
        with self.assertRaises(SyncConflict) as caught:
            store.apply("p1", "note:1", "phone", base_revision=0,
                        payload={"v": 2}, op_id="op-2")
        self.assertEqual(caught.exception.server_payload, {"v": 1})
        resolved = store.resolve("p1", "note:1", "phone", op_id="op-2",
                                 resolution="client")
        self.assertEqual(resolved.status, "resolved_client")
        self.assertEqual(store.get("p1", "note:1")["payload"], {"v": 2})

    def test_encrypt_at_rest_needs_a_key(self):
        store = SyncStore(self.db)
        store.init()
        with self.assertRaises(ValueError):
            store.encrypt_at_rest()

    def test_the_brain_encrypts_when_the_config_carries_a_key(self):
        brain = support.make_brain(self.db)
        brain.config = BrainConfig(sqlite_path=self.db, sync_key=KEY,
                                   auth_token="test-token", require_auth=True)
        brain.sync = SyncStore(self.db, crypto_key=brain.config.sync_key)
        brain.sync.init()
        brain.entity_sync.sync = brain.sync
        brain.ensure_project("p1")
        brain.sync.register_device("phone", "p1")
        brain.store.add_task("p1", "t1", "status_report", MARKER)
        brain.sync_publish("p1", "phone")
        stored = self._raw()
        self.assertTrue(stored and all(is_encrypted(value) for value in stored))
        pulled = brain.sync_entities("p1")
        self.assertEqual(pulled["documents"][0]["payload"]["title"], MARKER)


if __name__ == "__main__":
    unittest.main()
