"""RSLN vault contract: the client is exercised against a real HTTP server.

The server below implements the documented contract with stdlib primitives so
the client talks over real sockets. It is test scaffolding for the RSLN side,
not a replacement for RSLN: production sealing and key custody stay in the RSLN
process, and the Brain only ever sees the envelope.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import unittest.mock as mock
import json
import os
import unittest.mock as mock
import hmac
import json
import os
import pathlib
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

import support  # noqa: E402
from implementations.brain.store import ApprovalRequired  # noqa: E402
from implementations.brain.vault import (  # noqa: E402
    CONTRACT_VERSION,
    OPEN_ACTION,
    SEAL_ACTION,
    VaultClient,
    VaultDenied,
    VaultError,
    VaultUnavailable,
    plan_from_env,
)

try:
    from fastapi.testclient import TestClient

    from implementations.brain import server
except ImportError:  # pragma: no cover - optional dependency
    TestClient = None
    server = None

from implementations.brain.cli import main as cli_main  # noqa: E402

TOKEN = "vault-test-token"
API_TOKEN = "test-token"  # support.make_brain default
HEADERS = {"X-Osiris-Token": API_TOKEN}


class FakeVault:
    """A contract-shaped vault: XOR-free keystream seal, HMAC tag, key ids."""

    def __init__(self, *, version: int = CONTRACT_VERSION, status: int = 200,
                 iterations: int = 600_000, omit_key_id: bool = False,
                 garbage_b64: bool = False) -> None:
        self.version = version
        self.status = status
        self.iterations = iterations
        self.omit_key_id = omit_key_id
        self.garbage_b64 = garbage_b64
        self.key_id = "k-2027-01"
        self.calls: list[str] = []
        self._key = hashlib.sha256(b"test master key").digest()

    # ------------------------------------------------------------- crypto
    def _stream(self, nonce: bytes, length: int) -> bytes:
        out = b""
        counter = 0
        while len(out) < length:
            out += hashlib.sha256(self._key + nonce + counter.to_bytes(4, "big")).digest()
            counter += 1
        return out[:length]

    # ------------------------------------------------------------ handlers
    def handle(self, path: str, body: dict) -> tuple[int, dict]:
        self.calls.append(path)
        if self.status != 200 and path != "/v1/health":
            return self.status, {"error": "boom"}
        if path == "/v1/health":
            return 200, {"service": "rsln", "contract_version": self.version,
                         "capabilities": ["seal", "open", "hash", "verify"]}
        if path == "/v1/seal":
            plaintext = base64.b64decode(body["plaintext_b64"])
            nonce = os.urandom(16)
            cipher = bytes(a ^ b for a, b in zip(
                plaintext, self._stream(nonce, len(plaintext))))
            tag = hmac.new(self._key, nonce + cipher, hashlib.sha256).digest()
            payload = nonce + cipher + tag
            answer = {
                "ciphertext_b64": ("!!not-base64!!" if self.garbage_b64
                                   else base64.b64encode(payload).decode()),
                "algorithm": "AES-256-GCM",
                "version": self.version,
            }
            if not self.omit_key_id:
                answer["key_id"] = self.key_id
            return 200, answer
        if path == "/v1/open":
            payload = base64.b64decode(body["ciphertext_b64"])
            nonce, cipher, tag = payload[:16], payload[16:-32], payload[-32:]
            expected = hmac.new(self._key, nonce + cipher, hashlib.sha256).digest()
            if not hmac.compare_digest(tag, expected):
                return 422, {"error": "bad tag"}
            if body.get("key_id") != self.key_id:
                return 422, {"error": "unknown key"}
            plaintext = bytes(a ^ b for a, b in zip(
                cipher, self._stream(nonce, len(cipher))))
            return 200, {"plaintext_b64": base64.b64encode(plaintext).decode()}
        if path == "/v1/hash":
            salt = os.urandom(16)
            digest = hashlib.pbkdf2_hmac("sha256", body["password"].encode(), salt,
                                         self.iterations)
            return 200, {"algorithm": "pbkdf2_sha256",
                         "iterations": self.iterations,
                         "salt_b64": base64.b64encode(salt).decode(),
                         "hash_b64": base64.b64encode(digest).decode()}
        if path == "/v1/verify":
            record = body["record"]
            salt = base64.b64decode(record["salt_b64"])
            digest = hashlib.pbkdf2_hmac("sha256", body["password"].encode(), salt,
                                         int(record["iterations"]))
            return 200, {"matches": hmac.compare_digest(
                base64.b64encode(digest).decode(), record["hash_b64"])}
        return 404, {"error": "no route"}


class VaultServer:
    def __init__(self, vault: FakeVault) -> None:
        self.vault = vault
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):  # keep test output clean
                pass

            def _respond(self, method: str) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                if self.headers.get("Authorization") != f"Bearer {TOKEN}":
                    status, body = 401, {"error": "unauthorized"}
                else:
                    try:
                        payload = json.loads(raw.decode() or "{}")
                    except json.JSONDecodeError:
                        status, body = 400, {"error": "invalid json"}
                    else:
                        status, body = outer.vault.handle(self.path, payload)
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                self._respond("GET")

            def do_POST(self) -> None:
                self._respond("POST")

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def __enter__(self) -> "VaultServer":
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


class VaultClientTestCase(unittest.TestCase):
    def setUp(self):
        self.vault = FakeVault()
        self.server = VaultServer(self.vault)
        self.server.__enter__()
        self.addCleanup(self.server.__exit__)
        self.client = VaultClient(self.server.url, TOKEN, timeout_sec=5)

    def test_health_reports_the_contract(self):
        health = self.client.health()
        self.assertEqual(health["service"], "rsln")
        self.assertEqual(health["contract_version"], CONTRACT_VERSION)
        self.assertIn("seal", health["capabilities"])

    def test_a_contract_version_mismatch_is_refused(self):
        self.vault.version = CONTRACT_VERSION + 1
        with self.assertRaises(VaultError) as ctx:
            self.client.health()
        self.assertIn("contract version", str(ctx.exception))

    def test_seal_then_open_round_trips(self):
        envelope = self.client.seal("backup", b"private note",
                                    aad={"project": "p1"})
        self.assertEqual(envelope["key_id"], "k-2027-01")
        self.assertEqual(envelope["algorithm"], "AES-256-GCM")
        self.assertNotIn("private note", envelope["ciphertext_b64"])
        self.assertEqual(self.client.open("backup", envelope), b"private note")

    def test_an_envelope_without_a_key_id_is_rejected(self):
        self.vault.omit_key_id = True
        with self.assertRaises(VaultError) as ctx:
            self.client.seal("backup", b"x")
        self.assertIn("key id", str(ctx.exception))

    def test_invalid_base64_is_rejected(self):
        self.vault.garbage_b64 = True
        with self.assertRaises(VaultError) as ctx:
            self.client.seal("backup", b"x")
        self.assertIn("base64", str(ctx.exception))

    def test_a_wrong_key_is_an_error_not_plaintext(self):
        envelope = self.client.seal("backup", b"secret")
        envelope["key_id"] = "k-other"
        with self.assertRaises(VaultError):
            self.client.open("backup", envelope)

    def test_a_bad_token_is_a_permission_error(self):
        client = VaultClient(self.server.url, "wrong-token", timeout_sec=5)
        with self.assertRaises(VaultDenied):
            client.health()

    def test_server_errors_are_unavailable(self):
        self.vault.status = 503
        with self.assertRaises(VaultUnavailable):
            self.client.seal("backup", b"x")

    def test_an_unreachable_vault_is_unavailable(self):
        client = VaultClient("http://127.0.0.1:9", TOKEN, timeout_sec=1)
        with self.assertRaises(VaultUnavailable):
            client.health()

    def test_password_records_and_verification(self):
        record = self.client.hash_password("correct horse battery staple")
        self.assertEqual(record["algorithm"], "pbkdf2_sha256")
        self.assertGreaterEqual(record["iterations"], 100_000)
        self.assertNotIn("correct horse", json.dumps(record))
        self.assertTrue(self.client.verify_password(
            "correct horse battery staple", record))
        self.assertFalse(self.client.verify_password("wrong", record))

    def test_a_weak_password_record_is_refused(self):
        self.vault.iterations = 1000
        with self.assertRaises(VaultError) as ctx:
            self.client.hash_password("weak")
        self.assertIn("below the", str(ctx.exception))

    def test_client_side_validation(self):
        with self.assertRaises(VaultError):
            VaultClient("", TOKEN)
        with self.assertRaises(VaultError):
            VaultClient("ftp://example.org", TOKEN)
        with self.assertRaises(VaultError):
            self.client.seal("  ", b"x")
        with self.assertRaises(VaultError):
            self.client.seal("backup", "not bytes")
        with self.assertRaises(VaultError):
            self.client.open("backup", {"ciphertext_b64": "x"})
        with self.assertRaises(VaultError):
            self.client.seal("x" * 65, b"x")

    def test_env_settings_are_read_not_invented(self):
        self.assertEqual(plan_from_env({"OSIRIS_VAULT_URL": "https://vault.local"}),
                         {"endpoint": "https://vault.local", "token": ""})
        with self.assertRaises(VaultError):
            plan_from_env({})


class BrainVaultTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("p1")
        self.vault = FakeVault()
        self.server = VaultServer(self.vault)
        self.server.__enter__()
        self.addCleanup(self.server.__exit__)
        self.brain.config = type(self.brain.config)(
            **{**self.brain.config.__dict__,
               "vault_url": self.server.url, "vault_token": TOKEN})

    def tearDown(self):
        self.temp.cleanup()

    def _approve(self, action, purpose):
        request = self.brain.request_vault_action("p1", action, purpose)
        self.brain.approve("p1", request["approval_id"], True, "owner")
        return request["approval_id"]

    def test_seal_and_open_through_the_brain_with_approval(self):
        seal_id = self._approve(SEAL_ACTION, "backup")
        sealed = self.brain.vault_seal("p1", seal_id, "backup", b"quarterly report")
        envelope = sealed["envelope"]

        open_id = self._approve(OPEN_ACTION, "backup")
        opened = self.brain.vault_open("p1", open_id, "backup", envelope)
        self.assertEqual(opened["plaintext"], b"quarterly report")

    def test_an_unapproved_seal_is_refused(self):
        request = self.brain.request_vault_action("p1", SEAL_ACTION, "backup")
        with self.assertRaises(ApprovalRequired):
            self.brain.vault_seal("p1", request["approval_id"], "backup", b"x")
        self.assertNotIn("/v1/seal", self.vault.calls)

    def test_a_rejected_approval_is_refused(self):
        request = self.brain.request_vault_action("p1", SEAL_ACTION, "backup")
        self.brain.approve("p1", request["approval_id"], False, "owner")
        with self.assertRaises(ApprovalRequired):
            self.brain.vault_seal("p1", request["approval_id"], "backup", b"x")

    def test_the_approval_is_bound_to_one_purpose(self):
        seal_id = self._approve(SEAL_ACTION, "backup")
        with self.assertRaises(ApprovalRequired):
            self.brain.vault_seal("p1", seal_id, "identity", b"x")

    def test_an_approval_is_single_use(self):
        seal_id = self._approve(SEAL_ACTION, "backup")
        self.brain.vault_seal("p1", seal_id, "backup", b"one")
        with self.assertRaises(ApprovalRequired):
            self.brain.vault_seal("p1", seal_id, "backup", b"two")

    def test_an_unknown_action_is_rejected(self):
        with self.assertRaises(ValueError):
            self.brain.request_vault_action("p1", "vault.rotate", "backup")

    def test_an_unconfigured_vault_says_so(self):
        self.brain.config = type(self.brain.config)(
            **{**self.brain.config.__dict__, "vault_url": ""})
        seal_id = self._approve(SEAL_ACTION, "backup")
        with self.assertRaises(VaultError) as ctx:
            self.brain.vault_seal("p1", seal_id, "backup", b"x")
        self.assertIn("OSIRIS_VAULT_URL", str(ctx.exception))

    def test_sealing_is_recorded_in_the_decision_log(self):
        seal_id = self._approve(SEAL_ACTION, "backup")
        self.brain.vault_seal("p1", seal_id, "backup", b"report")
        decisions = [row["decision"] for row in
                     self.brain.memory.list_decisions("p1")]
        self.assertTrue(any("vault seal: backup" in text for text in decisions))


@unittest.skipIf(TestClient is None, "fastapi is not installed")
class VaultHttpTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("p1")
        self.vault = FakeVault()
        self.server = VaultServer(self.vault)
        self.server.__enter__()
        self.addCleanup(self.server.__exit__)
        self.brain.config = type(self.brain.config)(
            **{**self.brain.config.__dict__,
               "vault_url": self.server.url, "vault_token": TOKEN})
        server.set_brain(self.brain)
        self.client = TestClient(server.app)

    def tearDown(self):
        self.temp.cleanup()

    def _approved(self, action, purpose):
        request = self.client.post("/vault/approvals", headers=HEADERS,
                                   json={"project_id": "p1", "action": action,
                                         "purpose": purpose})
        self.assertEqual(request.status_code, 200, request.text)
        approval_id = request.json()["approval_id"]
        decided = self.client.post("/approvals/decide", headers=HEADERS,
                                   json={"project_id": "p1", "approval_id": approval_id,
                                         "approved": True, "decided_by": "owner"})
        self.assertEqual(decided.status_code, 200, decided.text)
        return approval_id

    def test_seal_and_open_over_http(self):
        seal_id = self._approved(SEAL_ACTION, "backup")
        sealed = self.client.post("/vault/seal", headers=HEADERS, json={
            "project_id": "p1", "approval_id": seal_id, "purpose": "backup",
            "plaintext_b64": base64.b64encode(b"private note").decode()})
        self.assertEqual(sealed.status_code, 200, sealed.text)
        envelope = sealed.json()["envelope"]
        self.assertEqual(envelope["key_id"], "k-2027-01")

        open_id = self._approved(OPEN_ACTION, "backup")
        opened = self.client.post("/vault/open", headers=HEADERS, json={
            "project_id": "p1", "approval_id": open_id, "purpose": "backup",
            "envelope": envelope})
        self.assertEqual(opened.status_code, 200, opened.text)
        self.assertEqual(base64.b64decode(opened.json()["plaintext_b64"]),
                         b"private note")

    def test_sealing_without_an_approval_is_403(self):
        response = self.client.post("/vault/seal", headers=HEADERS, json={
            "project_id": "p1", "approval_id": "missing", "purpose": "backup",
            "plaintext_b64": base64.b64encode(b"x").decode()})
        self.assertIn(response.status_code, (403, 404))

    def test_an_invalid_base64_body_is_400(self):
        seal_id = self._approved(SEAL_ACTION, "backup")
        response = self.client.post("/vault/seal", headers=HEADERS, json={
            "project_id": "p1", "approval_id": seal_id, "purpose": "backup",
            "plaintext_b64": "not base64!!"})
        self.assertEqual(response.status_code, 400, response.text)

    def test_an_unconfigured_vault_is_502(self):
        self.brain.config = type(self.brain.config)(
            **{**self.brain.config.__dict__, "vault_url": ""})
        seal_id = self._approved(SEAL_ACTION, "backup")
        response = self.client.post("/vault/seal", headers=HEADERS, json={
            "project_id": "p1", "approval_id": seal_id, "purpose": "backup",
            "plaintext_b64": base64.b64encode(b"x").decode()})
        self.assertEqual(response.status_code, 502, response.text)
        self.assertIn("OSIRIS_VAULT_URL", response.json()["detail"])

    def test_the_routes_need_a_token(self):
        self.assertEqual(self.client.post("/vault/approvals", json={
            "project_id": "p1", "action": SEAL_ACTION, "purpose": "backup"
        }).status_code, 401)


class VaultCliTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self.temp.name)
        self.db = str(self.dir / "brain.db")
        self.vault = FakeVault()
        self.server = VaultServer(self.vault)
        self.server.__enter__()
        self.addCleanup(self.server.__exit__)
        self.env = {
            "OSIRIS_VAULT_URL": self.server.url,
            "OSIRIS_VAULT_TOKEN": TOKEN,
        }

    def tearDown(self):
        self.temp.cleanup()

    def _cli(self, *args: str) -> tuple[int, dict]:
        buffer = io.StringIO()
        with mock.patch.dict(os.environ, self.env):
            with contextlib.redirect_stdout(buffer), \
                    contextlib.redirect_stderr(io.StringIO()):
                code = cli_main(["--db", self.db, "--offline", *args])
        text = buffer.getvalue().strip()
        return code, (json.loads(text) if text else {})

    def test_status_request_seal_open(self):
        self.assertEqual(self._cli("init", "p1")[0], 0)
        code, health = self._cli("vault", "--status")
        self.assertEqual(code, 0)
        self.assertEqual(health["service"], "rsln")

        code, request = self._cli("vault", "--request", SEAL_ACTION,
                                  "--project", "p1", "--purpose", "backup")
        self.assertEqual(code, 0)
        approval_id = request["approval_id"]
        code, _ = self._cli("approve", "p1", approval_id, "--by", "owner")
        self.assertEqual(code, 0)

        secret = self.dir / "secret.txt"
        secret.write_bytes(b"quarterly report")
        envelope_file = self.dir / "envelope.json"
        code, written = self._cli("vault", "--project", "p1", "--purpose", "backup",
                                  "--approval", approval_id, "--in", str(secret),
                                  "--out", str(envelope_file))
        self.assertEqual(code, 0, written)
        self.assertTrue(envelope_file.exists())

        code, request = self._cli("vault", "--request", OPEN_ACTION,
                                  "--project", "p1", "--purpose", "backup")
        open_id = request["approval_id"]
        self._cli("approve", "p1", open_id, "--by", "owner")
        code, opened = self._cli("vault", "--project", "p1", "--purpose", "backup",
                                 "--approval", open_id,
                                 "--envelope", str(envelope_file))
        self.assertEqual(code, 0, opened)
        self.assertEqual(base64.b64decode(opened["plaintext_b64"]),
                         b"quarterly report")


if __name__ == "__main__":
    unittest.main()
