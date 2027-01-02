import base64
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from osiris_autonomous_developer.github_scope import (
    GitHubContentsReader, GitHubReadConfig, ScopeError,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def read(self, size=-1):
        raw = json.dumps(self.payload).encode()
        return raw if size < 0 else raw[:size]


class GitHubScopeTests(unittest.TestCase):
    def setUp(self):
        self.config = GitHubReadConfig(
            repository="example/osiris", ref="main",
            allowed_paths=frozenset({"README.md", "src/safe.py"}),
        )
        self.requests = []
        def opener(request, timeout):
            self.requests.append((request, timeout))
            encoded = base64.b64encode(b"safe source").decode()
            return FakeResponse({
                "type": "file", "encoding": "base64",
                "content": encoded[:4] + "\n" + encoded[4:],
            })
        self.reader = GitHubContentsReader(self.config, "test-token", opener=opener)

    def test_reads_only_exact_allowlisted_file(self):
        self.assertEqual(self.reader.read_text("README.md"), "safe source")
        self.assertEqual(len(self.requests), 1)
        self.assertIn("/contents/README.md?ref=main", self.requests[0][0].full_url)
        self.assertEqual(self.requests[0][0].get_header("Authorization"), "Bearer test-token")

    def test_unlisted_path_is_rejected_before_network(self):
        with self.assertRaises(ScopeError):
            self.reader.read_text("src/other.py")
        self.assertEqual(self.requests, [])

    def test_protected_path_is_rejected_even_if_allowlisted(self):
        unsafe = GitHubReadConfig(
            repository="example/osiris", ref="main",
            allowed_paths=frozenset({"README.md", ".osiris_data/secret"}),
        )
        reader = GitHubContentsReader(unsafe, "token", opener=lambda *a, **k: self.fail("network called"))
        with self.assertRaises(ScopeError):
            reader.read_text(".osiris_data/secret")

    def test_traversal_is_rejected_before_network(self):
        with self.assertRaises(ValueError):
            self.reader.read_text("src/../README.md")
        self.assertEqual(self.requests, [])


if __name__ == "__main__":
    unittest.main()
