import sys
import tempfile
import time
import json
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import support  # noqa: E402

from implementations.brain.agents import ModelAgent  # noqa: E402
from implementations.brain.router import ModelRouter, RouterError  # noqa: E402
from implementations.brain.worker import WorkerPool  # noqa: E402

ANSWER = "Подробный ответ модели с шагами, рисками и проверяемыми данными."


def cooling_router(replies):
    transport = support.ScriptedTransport(replies)
    router = ModelRouter(
        (support.ProviderSpec(name="cold", kind="openai_compatible", model="m",
                              base_url="http://cold.local/v1",
                              capabilities=support.ALL_CAPABILITIES),),
        transport=transport, failure_threshold=1, cool_down_sec=600)
    return router, transport


class ProviderOutageTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "brain.db"

    def tearDown(self):
        self.temp.cleanup()

    def _brain(self, router):
        registry = support.registry_with(
            ModelAgent(router, frozenset({"analysis"}), "reasoning", "system"))
        brain = support.make_brain(self.db, router=router, registry=registry,
                                   max_attempts=2)
        brain.ensure_project("alpha", "Alpha")
        return brain

    def test_no_provider_call_marks_the_route_transient(self):
        router, transport = cooling_router([RouterError("down")] * 8)
        router.complete("s", "p")
        self.assertFalse(router.health_snapshot()["cold"]["available"])
        calls_before = len(transport.calls)
        result = router.complete("s", "p")
        self.assertFalse(result.ok)
        self.assertTrue(result.transient)
        self.assertEqual(len(transport.calls), calls_before)
        self.assertTrue(result.to_dict()["transient"])

    def test_a_real_call_failure_is_not_transient(self):
        router, _ = cooling_router([RouterError("down")] * 8)
        result = router.complete("s", "p")
        self.assertFalse(result.ok)
        self.assertFalse(result.transient)

    def test_a_cooling_provider_defers_the_task_instead_of_burning_it(self):
        router, _ = cooling_router([RouterError("down")] * 8)
        brain = self._brain(router)
        router.complete("s", "p")
        brain.store.add_task("alpha", "t1", "analysis", "Анализ", {"goal": "g"})
        report = brain.dispatcher.run("alpha")
        self.assertEqual(report.stop_reason, "provider_unavailable")
        self.assertEqual([item.status for item in report.reports], ["deferred"])
        self.assertEqual(report.to_dict()["deferred"], 1)
        task = brain.store.get_task("alpha", "t1")
        self.assertEqual(task["status"], "queued")
        self.assertEqual(task["attempts"], 0)
        self.assertTrue(brain.store.verify_audit_chain())

    def test_a_deferred_task_runs_once_the_provider_recovers(self):
        router, transport = cooling_router([RouterError("down")] * 2 + [ANSWER] * 4)
        brain = self._brain(router)
        router.complete("s", "p")
        brain.store.add_task("alpha", "t1", "analysis", "Анализ", {"goal": "g"})
        deferred = brain.dispatcher.run("alpha").to_dict()
        self.assertEqual(deferred["stop_reason"], "provider_unavailable")
        self.assertEqual(deferred["completed"], 0)
        self.assertIn("cooling down", deferred["reports"][0]["error"])
        self.assertEqual(brain.store.get_task("alpha", "t1")["attempts"], 0)
        router.reset_health()
        report = brain.dispatcher.run("alpha").to_dict()
        self.assertEqual(report["completed"], 1, report)
        task = brain.store.get_task("alpha", "t1")
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["attempts"], 1)
        self.assertTrue(transport.calls)

    def test_the_worker_pool_stops_instead_of_spinning_on_a_cooling_provider(self):
        router, _ = cooling_router([RouterError("down")] * 8)
        brain = self._brain(router)
        router.complete("s", "p")
        brain.store.add_task("alpha", "t1", "analysis", "Анализ", {"goal": "g"})
        started = time.monotonic()
        report = WorkerPool(brain.dispatcher, "alpha", workers=2,
                            idle_sleep=0.0, poll_interval=0.1).run_until_idle()
        self.assertLess(time.monotonic() - started, 5.0)
        self.assertEqual(report.stop_reason, "provider_unavailable")
        self.assertEqual(brain.store.get_task("alpha", "t1")["attempts"], 0)


if __name__ == "__main__":
    unittest.main()

class ProviderProbeTestCase(unittest.TestCase):
    """A probe must report what really happened, over a real socket."""

    def setUp(self):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Handler(BaseHTTPRequestHandler):
            status = 200

            def do_POST(self):  # noqa: N802 - http.server API
                length = int(self.headers.get("Content-Length", "0"))
                self.rfile.read(length)
                body = json.dumps({"choices": [{"message": {"content": "ready"}}]})
                payload = body.encode()
                self.send_response(Handler.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.handler = Handler
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def _router(self, port=None):
        from implementations.brain.config import ProviderSpec
        from implementations.brain.router import ModelRouter

        return ModelRouter([ProviderSpec(
            name="local", kind="openai_compatible", model="probe-model",
            base_url=f"http://127.0.0.1:{port or self.port}/v1",
            capabilities=("reasoning",))])

    def test_a_healthy_provider_is_reported_with_its_latency(self):
        report = self._router().probe()
        self.assertTrue(report["ok"])
        item = report["items"][0]
        self.assertEqual(item["provider"], "local")
        self.assertTrue(item["ok"])
        self.assertGreaterEqual(item["latency_ms"], 0.0)
        self.assertEqual(item["reply"], "ready")

    def test_a_failing_provider_is_reported_and_cooled_down(self):
        router = self._router(port=9)
        report = router.probe()
        self.assertFalse(report["ok"])
        self.assertFalse(report["items"][0]["ok"])
        self.assertIn("error", report["items"][0])
        health = router.health_snapshot()["local"]
        self.assertEqual(health["failures"], 1)
        self.assertIn("RouterError", health["last_error"])

    def test_an_unconfigured_router_says_so_instead_of_claiming_success(self):
        from implementations.brain.router import ModelRouter

        report = ModelRouter([]).probe()
        self.assertFalse(report["ok"])
        self.assertEqual(report["providers"], 0)
        self.assertIn("no provider", report["note"])


if __name__ == "__main__":
    unittest.main()
