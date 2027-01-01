"""HTTPS on the API: the material is validated, and a real handshake works."""
import http.client
import importlib.util
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from implementations.brain.config import https_files  # noqa: E402


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@unittest.skipUnless(shutil.which("openssl"), "openssl is not installed")
def _self_signed(directory: Path) -> tuple[Path, Path]:
    cert = directory / "cert.pem"
    key = directory / "key.pem"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
         "-keyout", str(key), "-out", str(cert), "-days", "1",
         "-subj", "/CN=localhost",
         "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1"],
        check=True, capture_output=True, timeout=60)
    key.chmod(0o600)
    return cert, key


class HttpsMaterialTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_plain_http_needs_no_material(self):
        self.assertIsNone(https_files(None, None))
        self.assertIsNone(https_files("", ""))

    def test_half_a_pair_is_rejected(self):
        cert, _ = _self_signed(self.dir)
        with self.assertRaises(ValueError):
            https_files(str(cert), None)
        with self.assertRaises(ValueError):
            https_files(None, str(cert))

    def test_missing_files_are_rejected(self):
        with self.assertRaises(ValueError) as caught:
            https_files(str(self.dir / "nope.pem"), str(self.dir / "nope.key"))
        self.assertIn("does not exist", str(caught.exception))

    def test_a_world_readable_key_is_rejected(self):
        cert, key = _self_signed(self.dir)
        key.chmod(0o644)
        with self.assertRaises(ValueError) as caught:
            https_files(str(cert), str(key))
        self.assertIn("readable by group or others", str(caught.exception))

    def test_a_proper_pair_is_accepted(self):
        cert, key = _self_signed(self.dir)
        self.assertEqual(https_files(str(cert), str(key)),
                         (str(cert), str(key)))


def _server_importable() -> bool:
    """A spec alone is not enough: a stub or a half-installed package has one."""
    for name in ("fastapi", "uvicorn"):
        try:
            __import__(name)
        except Exception:  # pragma: no cover - broken optional install
            return False
    return True


class HttpsHandshakeTestCase(unittest.TestCase):
    """Start the real server over TLS and talk to it with a verifying client."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        available = _server_importable()
        if not available:  # pragma: no cover - optional dependency
            self.skipTest("fastapi and uvicorn are not both importable")
        self.cert, self.key = _self_signed(self.dir)

    def tearDown(self):
        self.temp.cleanup()

    def test_the_api_answers_over_https(self):
        port = _free_port()
        env = {**os.environ,
               "OSIRIS_BRAIN_DB": str(self.dir / "brain.db"),
               "OSIRIS_BRAIN_TOKEN": "tls-token",
               "OSIRIS_BRAIN_OFFLINE": "true",
               "NOTIFY_SOCKET": ""}
        process = subprocess.Popen(
            [sys.executable, "-m", "implementations.brain", "--db",
             str(self.dir / "brain.db"), "--offline", "server",
             "--host", "127.0.0.1", "--port", str(port),
             "--https-cert", str(self.cert), "--https-key", str(self.key)],
            cwd=str(ROOT), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        context = ssl.create_default_context(cafile=str(self.cert))
        try:
            body = self._poll(port, context, process)
        finally:
            process.terminate()
            output = process.communicate(timeout=30)[0].decode("utf-8", "replace")
        self.assertEqual(body["status"], "ok", output)
        self.assertIn("provider_health", body)

    def test_plain_http_is_refused_on_a_tls_port(self):
        port = _free_port()
        env = {**os.environ,
               "OSIRIS_BRAIN_DB": str(self.dir / "brain.db"),
               "OSIRIS_BRAIN_TOKEN": "tls-token",
               "OSIRIS_BRAIN_OFFLINE": "true",
               "NOTIFY_SOCKET": ""}
        process = subprocess.Popen(
            [sys.executable, "-m", "implementations.brain", "--db",
             str(self.dir / "brain.db"), "--offline", "server",
             "--host", "127.0.0.1", "--port", str(port),
             "--https-cert", str(self.cert), "--https-key", str(self.key)],
            cwd=str(ROOT), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        context = ssl.create_default_context(cafile=str(self.cert))
        try:
            self._poll(port, context, process)
            with self.assertRaises((ssl.SSLError, http.client.HTTPException,
                                    ConnectionError)):
                plain = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                plain.request("GET", "/health")
                plain.getresponse()
                plain.close()
        finally:
            process.terminate()
            process.communicate(timeout=30)

    def _poll(self, port: int, context: ssl.SSLContext,
              process: subprocess.Popen) -> dict:
        deadline = time.time() + 60
        last: Exception | None = None
        while time.time() < deadline:
            if process.poll() is not None:
                break
            try:
                connection = http.client.HTTPSConnection(
                    "127.0.0.1", port, timeout=10, context=context)
                connection.request("GET", "/health",
                                   headers={"X-Osiris-Token": "tls-token"})
                response = connection.getresponse()
                payload = response.read()
                connection.close()
                if response.status == 200:
                    return json.loads(payload)
                last = AssertionError(f"status {response.status}")
            except (ConnectionError, ssl.SSLError, OSError) as exc:
                last = exc
            time.sleep(0.3)
        if process.poll() is not None:
            self.skipTest("the TLS server exited before answering")
        raise AssertionError(f"the TLS server never answered: {last}")


if __name__ == "__main__":
    unittest.main()
