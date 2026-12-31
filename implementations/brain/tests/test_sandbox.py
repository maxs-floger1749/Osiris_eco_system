"""Sandbox contract: allowlist, isolation, timeouts, output caps, env scrubbing."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from implementations.brain.agents import AgentError, CommandAgent  # noqa: E402
from implementations.brain.sandbox import (  # noqa: E402
    CommandSandbox,
    SandboxError,
)


class SandboxTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.workspace = Path(self.tmp.name) / "workspace"
        self.sandbox = CommandSandbox(self.workspace, allowlist=("python", "python3"),
                                      timeout_sec=5.0, max_output_bytes=200)

    def tearDown(self):
        self.tmp.cleanup()

    def test_runs_allowlisted_command_in_a_fresh_run_directory(self):
        result = self.sandbox.run(["python", "-c", "print('hello sandbox')"])
        self.assertTrue(result.ok)
        self.assertEqual(result.exit_code, 0)
        self.assertEqual(result.stdout.strip(), "hello sandbox")
        self.assertTrue(Path(result.cwd).is_dir())
        self.assertEqual(Path(result.cwd).parent.resolve(), self.workspace.resolve())
        second = self.sandbox.run(["python", "-c", "print('again')"])
        self.assertNotEqual(result.cwd, second.cwd)

    def test_non_zero_exit_is_reported_not_raised(self):
        result = self.sandbox.run(
            ["python", "-c", "import sys; print('bad', file=sys.stderr); sys.exit(3)"])
        self.assertFalse(result.ok)
        self.assertEqual(result.exit_code, 3)
        self.assertIn("bad", result.stderr)

    def test_allowlist_blocks_other_executables_and_paths(self):
        for argv in (["sh", "-c", "echo hi"], ["/bin/sh", "-c", "echo hi"],
                     ["python3.13", "-c", "print(1)"]):
            with self.assertRaises(SandboxError):
                self.sandbox.run(argv)

    def test_invalid_argv_is_rejected(self):
        cases = [
            [], "python -c print(1)", ["python", None], ["python", "a\x00b"],
            ["python"] + ["x"] * 70, ["python", "y" * 5000],
        ]
        for argv in cases:
            with self.assertRaises(SandboxError):
                self.sandbox.validate(argv)

    def test_workspace_escape_is_rejected(self):
        with self.assertRaises(SandboxError):
            self.sandbox.run(["python", "-c", "print(1)"], cwd_subdir="../../etc")
        inside = self.sandbox.run(["python", "-c", "print(1)"], cwd_subdir="sub")
        self.assertTrue(Path(inside.cwd).is_relative_to(self.workspace))

    def test_timeout_kills_the_process(self):
        result = self.sandbox.run(
            ["python", "-c", "import time; time.sleep(30)"], timeout_sec=0.5)
        self.assertFalse(result.ok)
        self.assertTrue(result.timed_out)
        self.assertIsNone(result.exit_code)
        self.assertLess(result.duration_sec, 10)

    def test_output_is_truncated_at_the_limit(self):
        result = self.sandbox.run(["python", "-c", "print('x' * 1000)"])
        self.assertTrue(result.truncated)
        self.assertEqual(len(result.stdout), 200)

    def test_environment_is_scrubbed(self):
        with mock.patch.dict(os.environ, {"OSIRIS_TEST_SECRET": "super-secret-value"}):
            result = self.sandbox.run(["python", "-c", "import os; print(sorted(os.environ))"])
        self.assertNotIn("OSIRIS_TEST_SECRET", result.stdout)
        self.assertNotIn("super-secret-value", result.stdout)
        self.assertIn("PYTHONDONTWRITEBYTECODE", result.stdout)

    def test_constructor_rejects_unsafe_settings(self):
        with self.assertRaises(ValueError):
            CommandSandbox(self.workspace, allowlist=())
        with self.assertRaises(ValueError):
            CommandSandbox(self.workspace, allowlist=("../bin/sh",))
        with self.assertRaises(ValueError):
            CommandSandbox(self.workspace, timeout_sec=0)
        with self.assertRaises(ValueError):
            CommandSandbox(self.workspace, max_output_bytes=0)

    def test_command_agent_publishes_evidence(self):
        agent = CommandAgent(self.sandbox)
        result = agent.run({"payload": {"argv": ["python", "-c", "print('agent ran')"]}}, {})
        self.assertIn("agent ran", result["output"])
        evidence = result["evidence"][0]
        self.assertEqual(evidence["kind"], "sandbox_command")
        self.assertEqual(evidence["exit_code"], 0)

    def test_command_agent_requires_argv_and_fails_on_error(self):
        agent = CommandAgent(self.sandbox)
        with self.assertRaises(AgentError):
            agent.run({"payload": {}}, {})
        with self.assertRaises(AgentError):
            agent.run({"payload": {"argv": ["sh", "-c", "echo hi"]}}, {})
        with self.assertRaises(AgentError):
            agent.run({"payload": {"argv": ["python", "-c", "raise SystemExit(2)"]}}, {})

    def test_default_resource_limits_are_applied(self):
        result = self.sandbox.run(["python3", "-c", "print('ok')"])
        self.assertTrue(result.ok, result.to_dict())
        self.assertEqual(result.limits.get("cpu_seconds"), 60)
        self.assertEqual(result.limits.get("file_size_mb"), 64)
        self.assertEqual(result.to_dict()["limits"]["address_space_mb"], 2048)

    def test_file_size_limit_stops_a_runaway_write(self):
        sandbox = CommandSandbox(self.workspace, allowlist=("python3",),
                                 timeout_sec=20.0,
                                 limits={"file_size_mb": 1})
        result = sandbox.run(["python3", "-c",
                              "open('big.bin','wb').write(b'x' * (4 * 1024 * 1024))"])
        self.assertFalse(result.ok)
        self.assertIn("File too large", result.stderr)

    def test_cpu_limit_kills_a_busy_loop_before_the_timeout(self):
        sandbox = CommandSandbox(self.workspace, allowlist=("python3",),
                                 timeout_sec=30.0, limits={"cpu_seconds": 1})
        result = sandbox.run(["python3", "-c", "while True: pass"])
        self.assertFalse(result.ok)
        self.assertFalse(result.timed_out, "the CPU limit must fire first")
        self.assertLess(result.duration_sec, 10)

    def test_address_space_limit_stops_a_memory_hog(self):
        sandbox = CommandSandbox(self.workspace, allowlist=("python3",),
                                 timeout_sec=20.0,
                                 limits={"address_space_mb": 512})
        result = sandbox.run(["python3", "-c",
                              "bytearray(900 * 1024 * 1024)"])
        self.assertFalse(result.ok)
        self.assertIn("MemoryError", result.stderr)

    def test_open_file_limit_is_visible_to_the_child(self):
        sandbox = CommandSandbox(self.workspace, allowlist=("python3",),
                                 limits={"open_files": 16})
        result = sandbox.run(["python3", "-c",
                              "import resource; print(resource.getrlimit("
                              "resource.RLIMIT_NOFILE)[0])"])
        self.assertTrue(result.ok, result.to_dict())
        self.assertEqual(result.stdout.strip(), "16")

    def test_unknown_or_absurd_limits_are_rejected(self):
        with self.assertRaises(ValueError):
            CommandSandbox(self.workspace, allowlist=("python3",),
                           limits={"disk_iops": 5})
        with self.assertRaises(ValueError):
            CommandSandbox(self.workspace, allowlist=("python3",),
                           limits={"cpu_seconds": 0})
        with self.assertRaises(ValueError):
            CommandSandbox(self.workspace, allowlist=("python3",),
                           limits={"cpu_seconds": 100_000})


if __name__ == "__main__":
    unittest.main()
