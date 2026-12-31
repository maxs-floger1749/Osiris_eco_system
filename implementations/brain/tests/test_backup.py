import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import support  # noqa: E402

from implementations.brain import backup  # noqa: E402
from implementations.brain.cli import main  # noqa: E402


class BackupTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = self.root / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("demo", "Demo")
        self.dest = self.root / "backups"

    def tearDown(self):
        self.temp.cleanup()

    def test_create_and_verify(self):
        info = backup.create_backup(self.db, self.dest, label="nightly")
        self.assertEqual(info["row_counts"]["brain_projects"], 1)
        self.assertTrue(Path(info["backup"]).exists())
        manifest = json.loads((self.dest / backup.MANIFEST_NAME).read_text())
        self.assertEqual(manifest["sha256"], info["sha256"])
        verified = backup.verify_backup(info["backup"])
        self.assertTrue(verified["ok"])
        self.assertEqual(verified["integrity"], "ok")

    def test_verify_detects_tampering(self):
        info = backup.create_backup(self.db, self.dest)
        path = Path(info["backup"])
        path.write_bytes(path.read_bytes() + b"corruption")
        with self.assertRaises(backup.BackupError):
            backup.verify_backup(path)

    def test_verify_rejects_manifest_for_another_file(self):
        info = backup.create_backup(self.db, self.dest)
        other = self.dest / "other.sqlite"
        other.write_bytes(Path(info["backup"]).read_bytes())
        with self.assertRaises(backup.BackupError):
            backup.verify_backup(other)

    def test_verify_requires_manifest(self):
        info = backup.create_backup(self.db, self.dest)
        (self.dest / backup.MANIFEST_NAME).unlink()
        with self.assertRaises(backup.BackupError):
            backup.verify_backup(info["backup"])

    def test_backup_of_missing_database_is_refused(self):
        with self.assertRaises(backup.BackupError):
            backup.create_backup(self.root / "absent.db", self.dest)

    def test_restore_requires_confirmation(self):
        info = backup.create_backup(self.db, self.dest)
        with self.assertRaises(backup.BackupError):
            backup.restore_backup(info["backup"], self.db)

    def test_restore_reverts_state_and_keeps_safety_copy(self):
        info = backup.create_backup(self.db, self.dest)
        self.brain.store.add_task("demo", "t1", kind="status_report", title="later")
        self.assertEqual(backup._table_counts(self.db)["brain_tasks"], 1)
        result = backup.restore_backup(info["backup"], self.db, confirm=True)
        self.assertEqual(backup._table_counts(self.db)["brain_tasks"], 0)
        self.assertIsNotNone(result["safety_copy"])
        self.assertTrue(Path(result["safety_copy"]).exists())
        self.assertEqual(backup._table_counts(Path(result["safety_copy"]))["brain_tasks"], 1)
        leftovers = [p.name for p in self.root.iterdir() if p.name.endswith(".restore-tmp")]
        self.assertEqual(leftovers, [])

    def test_restore_refuses_a_tampered_backup(self):
        info = backup.create_backup(self.db, self.dest)
        path = Path(info["backup"])
        path.write_bytes(path.read_bytes() + b"corruption")
        with self.assertRaises(backup.BackupError):
            backup.restore_backup(path, self.db, confirm=True)

    def test_cli_backup_verify_and_restore(self):
        code = main(["--db", str(self.db), "--offline", "backup",
                     "--dest", str(self.dest), "--label", "cli"])
        self.assertEqual(code, 0)
        files = [p for p in self.dest.iterdir() if p.suffix == ".sqlite"]
        self.assertEqual(len(files), 1)
        self.assertEqual(main(["--db", str(self.db), "--offline", "verify-backup",
                               str(files[0])]), 0)
        self.assertEqual(main(["--db", str(self.db), "--offline", "restore",
                               str(files[0])]), 2)
        self.brain.store.add_task("demo", "t2", kind="status_report", title="later")
        self.assertEqual(main(["--db", str(self.db), "--offline", "restore",
                               str(files[0]), "--confirm"]), 0)
        self.assertEqual(backup._table_counts(self.db)["brain_tasks"], 0)

    def test_backup_is_one_self_contained_file(self):
        info = backup.create_backup(self.db, self.dest)
        path = Path(info["backup"])
        for suffix in ("-wal", "-shm"):
            sidecar = path.with_name(path.name + suffix)
            self.assertFalse(sidecar.exists(), sidecar)
        connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone()[0],
                             "delete")
        finally:
            connection.close()
        self.assertTrue(backup.verify_backup(path)["ok"])

    def test_verify_refuses_a_backup_with_a_populated_wal(self):
        info = backup.create_backup(self.db, self.dest)
        path = Path(info["backup"])
        path.with_name(path.name + "-wal").write_bytes(b"x" * 64)
        with self.assertRaises(backup.BackupError):
            backup.verify_backup(path)


if __name__ == "__main__":
    unittest.main()
