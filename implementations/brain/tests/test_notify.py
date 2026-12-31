"""A supervised run must announce readiness, progress and shutdown."""
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from implementations.brain.notify import Progress, notify  # noqa: E402


class NotifyUnitTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = str(Path(self.temp.name) / "notify.sock")
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.bind(self.path)
        self.sock.settimeout(5.0)

    def tearDown(self):
        try:
            self.sock.close()
        except OSError:
            pass
        self.temp.cleanup()

    def _receive(self) -> str:
        return self.sock.recv(4096).decode("utf-8")

    def test_without_a_supervisor_every_call_is_a_quiet_no_op(self):
        previous = os.environ.pop("NOTIFY_SOCKET", None)
        try:
            self.assertFalse(notify("READY=1"))
            progress = Progress()
            self.assertFalse(progress.enabled)
            self.assertFalse(progress.ready())
            self.assertFalse(progress.beat())
            self.assertFalse(progress.stop())
        finally:
            if previous is not None:
                os.environ["NOTIFY_SOCKET"] = previous

    def test_ready_and_stopping_carry_a_status_line(self):
        progress = Progress(self.path)
        self.assertTrue(progress.ready("work: demo"))
        self.assertEqual(self._receive(), "READY=1\nSTATUS=work: demo")
        self.assertTrue(progress.stop("max_cycles"))
        self.assertEqual(self._receive(), "STOPPING=1\nSTATUS=max_cycles")

    def test_a_beat_is_a_watchdog_ping_and_is_counted(self):
        progress = Progress(self.path)
        progress.beat()
        progress.beat()
        self.assertEqual(self._receive(), "WATCHDOG=1")
        self.assertEqual(self._receive(), "WATCHDOG=1")
        self.assertEqual(progress.beats, 2)

    def test_the_socket_path_comes_from_the_environment(self):
        os.environ["NOTIFY_SOCKET"] = self.path
        try:
            self.assertTrue(Progress().ready())
            self.assertEqual(self._receive(), "READY=1")
        finally:
            os.environ.pop("NOTIFY_SOCKET", None)

    def test_a_dead_supervisor_is_reported_not_raised(self):
        self.assertTrue(notify("READY=1", self.path))
        self._receive()
        self.sock.close()
        self.assertFalse(notify("READY=1", self.path))
        # Rebind so tearDown closes a live socket.
        Path(self.path).unlink(missing_ok=True)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.sock.bind(self.path)


class SupervisedWorkLoopTestCase(unittest.TestCase):
    """The real CLI loop notifies a real socket, in a real process."""

    def test_a_bounded_work_run_announces_readiness_progress_and_stop(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "notify.sock")
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            sock.bind(path)
            sock.settimeout(60.0)
            received: list[str] = []

            def drain() -> None:
                try:
                    while True:
                        received.append(sock.recv(4096).decode("utf-8"))
                except (socket.timeout, OSError):
                    return

            reader = threading.Thread(target=drain, daemon=True)
            reader.start()
            env = dict(os.environ)
            env["NOTIFY_SOCKET"] = path
            db = Path(tmp) / "brain.db"
            init = subprocess.run(
                [sys.executable, "-m", "implementations.brain", "--offline",
                 "--db", str(db), "init", "demo"],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(init.returncode, 0, init.stderr)
            goal = subprocess.run(
                [sys.executable, "-m", "implementations.brain", "--offline",
                 "--db", str(db), "goal", "demo", "Собрать отчёт"],
                cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(goal.returncode, 0, goal.stderr)
            work = subprocess.run(
                [sys.executable, "-m", "implementations.brain", "--offline",
                 "--db", str(db), "work", "demo", "--cycles", "2",
                 "--seconds", "30", "--allow-kind", "status_report"],
                cwd=ROOT, capture_output=True, text=True, timeout=180, env=env)
            self.assertEqual(work.returncode, 0, work.stderr)
            sock.close()
            reader.join(timeout=10)

        self.assertIn("READY=1\nSTATUS=work: demo", received)
        self.assertGreaterEqual(received.count("WATCHDOG=1"), 2)
        self.assertTrue(any(line.startswith("STOPPING=1") for line in received))


if __name__ == "__main__":
    unittest.main()
