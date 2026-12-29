import os
import tempfile
import unittest
from pathlib import Path

from osiris_autonomous_developer.sandbox import EphemeralWorkspace


class EphemeralWorkspaceTests(unittest.TestCase):
    def test_materializes_only_allowlisted_source_and_applies_text_update(self):
        with EphemeralWorkspace({"src/app.py", "tests/test_app.py"}) as workspace:
            self.assertEqual(workspace.materialize({"src/app.py": "VALUE = 1\n"}),
                             ("src/app.py",))
            calls = []
            changed = workspace.apply_updates(
                {"src/app.py": "VALUE = 2\n"},
                lease_guard=lambda: calls.append("checked"),
            )
            self.assertEqual(changed, ("src/app.py",))
            self.assertEqual(calls, ["checked"])
            self.assertEqual(workspace.read_text("src/app.py"), "VALUE = 2\n")

    def test_guard_runs_before_each_file_and_can_abort_later_writes(self):
        with EphemeralWorkspace({"a.py", "b.py"}) as workspace:
            workspace.materialize({"a.py": "A = 1", "b.py": "B = 1"})
            count = {"value": 0}
            def guard():
                count["value"] += 1
                if count["value"] == 2:
                    raise PermissionError("lease expired")
            with self.assertRaises(PermissionError):
                workspace.apply_updates({"a.py": "A = 2", "b.py": "B = 2"},
                                         lease_guard=guard)
            self.assertEqual(workspace.read_text("a.py"), "A = 2")
            self.assertEqual(workspace.read_text("b.py"), "B = 1")

    def test_rejects_protected_or_unlisted_paths(self):
        with EphemeralWorkspace({"src/app.py"}) as workspace:
            with self.assertRaises(PermissionError):
                workspace.materialize({".osiris_data/private.txt": "no"})
            with self.assertRaises(PermissionError):
                workspace.materialize({"src/other.py": "no"})

    def test_refuses_symlink_file_target(self):
        with tempfile.TemporaryDirectory() as outside_dir:
            outside = Path(outside_dir) / "important.txt"
            outside.write_text("unchanged", encoding="utf-8")
            with EphemeralWorkspace({"target.txt"}) as workspace:
                os.symlink(outside, workspace.root / "target.txt")
                with self.assertRaises(OSError):
                    workspace.apply_updates({"target.txt": "overwrite"},
                                             lease_guard=lambda: None)
            self.assertEqual(outside.read_text(encoding="utf-8"), "unchanged")

    def test_refuses_symlink_parent_directory(self):
        with tempfile.TemporaryDirectory() as outside_dir:
            outside = Path(outside_dir)
            with EphemeralWorkspace({"nested/file.txt"}) as workspace:
                os.symlink(outside, workspace.root / "nested")
                with self.assertRaises(OSError):
                    workspace.materialize({"nested/file.txt": "blocked"})

    def test_closed_workspace_rejects_operations(self):
        workspace = EphemeralWorkspace({"a.py"})
        workspace.close()
        with self.assertRaises(RuntimeError):
            workspace.materialize({"a.py": "x"})


if __name__ == "__main__":
    unittest.main()
