import os
import unittest
from unittest.mock import patch

from core.brain.client_sync import BrainBankClient, BrainClientConfig, detect_runtime_os
from core.brain.server_auth import AuthError, TokenAuthPolicy


class ServerAuthAndClientTests(unittest.TestCase):
    def test_bearer_auth_enforces_token(self):
        policy = TokenAuthPolicy(env_var="TEST_OSIRIS_TOKEN", allow_dev_loopback=False)
        with patch.dict(os.environ, {"TEST_OSIRIS_TOKEN": "secret-123"}):
            policy.require_bearer("Bearer secret-123")
            with self.assertRaises(AuthError):
                policy.require_bearer("Bearer wrong")
            with self.assertRaises(AuthError):
                policy.require_bearer(None)

    def test_detect_runtime_os_termux(self):
        with patch.dict(os.environ, {"TERMUX_VERSION": "0.118.0"}):
            self.assertEqual(detect_runtime_os(), "android-termux")

    def test_client_config_reads_env(self):
        with patch.dict(os.environ, {"OSIRIS_BRAIN_URL": "https://brain.example.org/", "OSIRIS_BRAIN_TOKEN": "tok"}):
            cfg = BrainClientConfig.from_env()
            self.assertEqual(cfg.base_url, "https://brain.example.org")
            self.assertEqual(cfg.token, "tok")
            client = BrainBankClient(cfg)
            self.assertEqual(client.config.base_url, "https://brain.example.org")


if __name__ == "__main__":
    unittest.main()
