"""The release bundle is a real, reproducible artifact that runs by itself."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from implementations.brain import release as release_mod  # noqa: E402


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_health(port: int, timeout: float = 30.0) -> int:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/health", timeout=2) as response:
                return int(response.status)
        except (urllib.error.URLError, ConnectionError, OSError):
            time.sleep(0.2)
    raise AssertionError(f"server on port {port} did not become healthy")


class ReleaseBuildTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.out = Path(self.temp.name) / "dist"

    def tearDown(self):
        self.temp.cleanup()

    def test_a_build_produces_a_bundle_and_a_manifest(self):
        manifest = release_mod.build_release(self.out, root=ROOT)
        bundle = self.out / manifest["artifacts"][0]["path"]
        self.assertTrue(bundle.is_file())
        self.assertGreater(bundle.stat().st_size, 10_000)
        self.assertEqual(manifest["version"], release_mod.VERSION)
        self.assertFalse(manifest["verified"])
        paths = {item["path"] for item in manifest["files"]}
        self.assertIn("implementations/brain/store.py", paths)
        self.assertIn("__main__.py", paths)
        self.assertFalse(any("tests" in path for path in paths))

    def test_the_same_sources_build_the_same_bytes(self):
        first = release_mod.build_release(self.out, root=ROOT)
        second = release_mod.build_release(Path(self.temp.name) / "again", root=ROOT)
        self.assertEqual(first["artifacts"][0]["sha256"],
                         second["artifacts"][0]["sha256"])

    def test_manifest_hashes_match_the_packaged_sources(self):
        manifest = release_mod.build_release(self.out, root=ROOT)
        recorded = {item["path"]: item["sha256"] for item in manifest["files"]}
        self.assertEqual(recorded["implementations/brain/release.py"],
                         release_mod._sha256(ROOT / "implementations/brain/release.py"))

    def test_a_tampered_bundle_is_rejected_without_running_it(self):
        release_mod.build_release(self.out, root=ROOT)
        bundle = next(self.out.glob("*.pyz"))
        bundle.write_bytes(bundle.read_bytes() + b"tampered")
        report = release_mod.verify_release(self.out)
        self.assertFalse(report["ok"])
        self.assertFalse(report["ran"])
        self.assertIn("hash mismatch", " ".join(report["problems"]))

    def test_a_missing_manifest_is_an_error(self):
        with self.assertRaises(release_mod.ReleaseError):
            release_mod.verify_release(self.out)

    def test_the_bundle_runs_its_own_checks(self):
        payload = release_mod.release(self.out, root=ROOT)
        report = payload["verification"]
        self.assertTrue(report["ok"], report)
        self.assertTrue(report["ran"])
        self.assertTrue(report["simulation"]["ok"])
        self.assertGreaterEqual(report["simulation"]["scenarios"], 30)
        self.assertEqual(report["simulation"]["checks_failed"], [])
        manifest = json.loads((self.out / "manifest.json").read_text())
        self.assertTrue(manifest["verified"])

    def test_the_bundle_serves_the_api_by_itself(self):
        release_mod.build_release(self.out, root=ROOT)
        bundle = next(self.out.glob("*.pyz"))
        port = _free_port()
        env = {"OSIRIS_BRAIN_TOKEN": "bundle-token", "PATH": "/usr/bin:/bin"}
        process = subprocess.Popen(
            [sys.executable, str(bundle), "--db",
             str(Path(self.temp.name) / "brain.db"), "server", "--port", str(port)],
            cwd=self.temp.name, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            self.assertEqual(_wait_for_health(port), 200)
            request = urllib.request.Request(
                f"http://127.0.0.1:{port}/projects/general/status",
                headers={"X-Osiris-Token": "bundle-token"})
            with urllib.request.urlopen(request, timeout=5) as response:
                payload = json.loads(response.read().decode())
            self.assertEqual(payload["project"]["project_id"], "general")
            with self.assertRaises(urllib.error.HTTPError) as caught:
                urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/projects/general/status", timeout=5)
            self.assertEqual(caught.exception.code, 401)
        finally:
            process.terminate()
            process.wait(timeout=20)


class PackagedDefaultsTestCase(unittest.TestCase):
    """A bundle must work without --db, and must not derive paths from itself."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.out = Path(self.temp.name) / "dist"
        release_mod.build_release(self.out, root=ROOT)

    def tearDown(self):
        self.temp.cleanup()

    def test_the_bundle_creates_its_database_next_to_the_working_directory(self):
        bundle = next(self.out.glob("*.pyz"))
        workdir = Path(self.temp.name) / "state"
        workdir.mkdir()
        result = subprocess.run(
            [sys.executable, str(bundle), "--offline", "init", "demo"],
            cwd=workdir, capture_output=True, text=True, timeout=120,
            env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((workdir / "data" / "osiris_brain.db").is_file())

    def test_osiris_home_overrides_the_data_root(self):
        from implementations.brain import config as config_mod

        previous = os.environ.get("OSIRIS_HOME")
        os.environ["OSIRIS_HOME"] = self.temp.name
        try:
            self.assertEqual(config_mod.default_root(), Path(self.temp.name))
            self.assertEqual(config_mod.BrainConfig().sqlite_path,
                             Path(self.temp.name) / "data" / "osiris_brain.db")
        finally:
            if previous is None:
                os.environ.pop("OSIRIS_HOME", None)
            else:
                os.environ["OSIRIS_HOME"] = previous

    def test_a_checkout_still_uses_the_repository_root(self):
        from implementations.brain import config as config_mod

        previous = os.environ.pop("OSIRIS_HOME", None)
        try:
            self.assertEqual(config_mod.default_root(), ROOT)
        finally:
            if previous is not None:
                os.environ["OSIRIS_HOME"] = previous


class ReleaseCliTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.out = Path(self.temp.name) / "dist"

    def tearDown(self):
        self.temp.cleanup()

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, "-m", "implementations.brain", "--offline", *args],
            cwd=ROOT, capture_output=True, text=True, timeout=300)

    def test_build_then_verify_release_from_another_directory(self):
        built = self._run("build", "--out", str(self.out), "--no-verify")
        self.assertEqual(built.returncode, 0, built.stderr)
        payload = json.loads(built.stdout)
        self.assertTrue(payload["manifest"]["artifacts"])
        verified = self._run("verify-release", "--dir", str(self.out))
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertTrue(json.loads(verified.stdout)["ran"])

    def test_verify_release_reports_a_broken_release_as_json(self):
        result = self._run("verify-release", "--dir", str(self.out))
        self.assertEqual(result.returncode, 1)
        payload = json.loads(result.stdout)
        self.assertFalse(payload["ok"])
        self.assertIn("manifest", payload["error"])


if __name__ == "__main__":
    unittest.main()
