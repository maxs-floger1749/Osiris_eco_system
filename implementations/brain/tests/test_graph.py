"""The cross-project task graph, its ordering guarantees and the shared context."""
import json
import tempfile
import unittest
from pathlib import Path

from implementations.brain.store import ProjectMismatch
from implementations.brain.tests import support


class EchoUpstream:
    """Deterministic agent: it reports which upstream results it received."""

    kinds = frozenset({"echo_upstream"})

    def run(self, task, context):
        upstream = context.get("upstream_results") or {}
        names = ",".join(sorted(upstream)) or "none"
        return {"output": f"the upstream results reached this agent: {names}",
                "upstream": sorted(upstream)}


class GraphTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.brain = support.make_brain(self.root / "brain.db")
        self.brain.ensure_project("alpha", "Alpha")
        self.brain.ensure_project("beta", "Beta")
        self.brain.registry.register(EchoUpstream())

    def tearDown(self):
        self._tmp.cleanup()

    def node(self, project, task_id, **overrides):
        spec = {"project": project, "task_id": task_id, "kind": "status_report",
                "title": f"{project} {task_id}"}
        spec.update(overrides)
        return spec

    def test_cross_project_dependency_waits_for_the_upstream_task(self):
        self.brain.submit_task_graph([
            self.node("beta", "b1"),
            self.node("alpha", "a1", kind="echo_upstream", depends_on=["beta:b1"]),
        ])
        self.assertEqual(self.brain.run("alpha")["completed"], 0)
        self.assertEqual(self.brain.store.get_task("alpha", "a1")["status"], "queued")

        self.assertEqual(self.brain.run("beta")["completed"], 1)
        self.assertEqual(self.brain.run("alpha")["completed"], 1)
        done = self.brain.store.get_task("alpha", "a1")
        self.assertEqual(done["status"], "completed")
        self.assertEqual(done["depends_on"], ["b1"])
        self.assertIn("b1", done["result"]["output"])
        self.assertEqual(done["result"]["upstream"], ["b1"])

    def test_a_graph_submit_is_all_or_nothing(self):
        with self.assertRaises(ValueError):
            self.brain.submit_task_graph([
                self.node("alpha", "ok1"),
                self.node("alpha", "broken", depends_on=["missing:task"]),
            ])
        self.assertEqual(self.brain.store.list_tasks("alpha"), [])
        self.assertEqual(self.brain.store.list_tasks("beta"), [])

    def test_a_cycle_across_projects_is_refused(self):
        with self.assertRaises(ValueError) as caught:
            self.brain.submit_task_graph([
                self.node("alpha", "a1", depends_on=["beta:b1"]),
                self.node("beta", "b1", depends_on=["alpha:a1"]),
            ])
        self.assertIn("cycle", str(caught.exception))
        self.assertEqual(self.brain.store.list_tasks("alpha"), [])

    def test_a_bare_dependency_on_another_project_is_refused(self):
        self.brain.submit_task_graph([self.node("beta", "b1")])
        with self.assertRaises(ProjectMismatch):
            self.brain.store.add_task("alpha", "a1", "status_report", "alpha work",
                                      depends_on=["b1"])
        task = self.brain.store.add_task("alpha", "a1", "status_report", "alpha work",
                                         depends_on=["beta:b1"])
        self.assertEqual(task["depends_on"], ["b1"])

    def test_run_graph_finishes_both_projects(self):
        self.brain.submit_task_graph([
            self.node("beta", "build"),
            self.node("alpha", "ship", depends_on=["beta:build"]),
            self.node("alpha", "report", depends_on=["ship"]),
        ])
        report = self.brain.run_graph(["alpha", "beta"])
        self.assertTrue(report["complete"], report)
        self.assertEqual(report["counts"].get("completed"), 3)
        self.assertGreaterEqual(report["rounds"], 2)
        for project, task_id in (("beta", "build"), ("alpha", "ship"),
                                 ("alpha", "report")):
            self.assertEqual(
                self.brain.store.get_task(project, task_id)["status"], "completed")
        self.assertEqual(report["graph"]["ready"], [])

    def test_the_graph_view_reports_ready_and_blocked_work(self):
        self.brain.submit_task_graph([
            self.node("beta", "b1"),
            self.node("alpha", "a1", depends_on=["beta:b1"]),
        ])
        snapshot = self.brain.task_graph(["alpha", "beta"])
        self.assertEqual(snapshot["ready"], ["beta:b1"])
        self.assertEqual(snapshot["blocked"], ["alpha:a1"])
        self.assertIn({"from": "alpha:a1", "to": "beta:b1"}, snapshot["edges"])
        self.assertEqual(snapshot["projects"], ["alpha", "beta"])

    def test_the_shared_decision_log_spans_projects(self):
        self.brain.record_decision("alpha", "alpha ships first", reason="order")
        self.brain.record_decision("beta", "beta ships the library", reason="order")
        shared = self.brain.shared_decisions(["alpha", "beta"])
        self.assertEqual(shared["count"], 2)
        self.assertEqual({row["project_id"] for row in shared["items"]},
                         {"alpha", "beta"})
        with self.assertRaises(Exception):
            self.brain.shared_decisions(["missing"])

    def test_project_context_is_durable_and_isolated(self):
        self.brain.set_context("alpha", "stack", "python 3.13")
        self.assertEqual(self.brain.get_context("alpha")["items"]["stack"]["value"],
                         "python 3.13")
        self.assertEqual(self.brain.get_context("beta")["items"], {})
        self.assertTrue(self.brain.delete_context("alpha", "stack")["deleted"])
        self.assertEqual(self.brain.get_context("alpha")["items"], {})
        with self.assertRaises(ValueError):
            self.brain.set_context("alpha", "huge", "x" * 20_000)

    def test_a_graph_node_needs_a_known_project(self):
        with self.assertRaises(ValueError):
            self.brain.submit_task_graph([self.node("gamma", "g1")])
        self.assertEqual(self.brain.store.list_tasks("alpha"), [])


class GraphApiTestCase(unittest.TestCase):
    """The same graph over HTTP: submit, run, inspect and read context."""

    HEADERS = {"Authorization": "Bearer test-token"}

    def setUp(self):
        try:
            from fastapi.testclient import TestClient
        except ImportError:  # pragma: no cover - stdlib-only hosts
            self.skipTest("fastapi is not installed")
        from implementations.brain import server

        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.brain = support.make_brain(self.root / "brain.db")
        self.brain.ensure_project("alpha", "Alpha")
        self.brain.ensure_project("beta", "Beta")
        self.brain.registry.register(EchoUpstream())
        server.set_brain(self.brain)
        self.client = TestClient(server.app)

    def tearDown(self):
        self._tmp.cleanup()

    def nodes(self):
        return [
            {"project": "beta", "task_id": "b1", "kind": "status_report",
             "title": "beta report"},
            {"project": "alpha", "task_id": "a1", "kind": "echo_upstream",
             "title": "alpha report", "depends_on": ["beta:b1"]},
        ]

    def test_a_graph_is_submitted_and_run_over_http(self):
        submitted = self.client.post("/graph", headers=self.HEADERS,
                                     json={"nodes": self.nodes(), "run": True})
        self.assertEqual(submitted.status_code, 200, submitted.text)
        body = submitted.json()
        self.assertEqual(body["nodes"], 2)
        self.assertTrue(body["run"]["complete"], body["run"])
        view = self.client.get("/graph?projects=alpha,beta", headers=self.HEADERS)
        self.assertEqual(view.status_code, 200, view.text)
        self.assertEqual(view.json()["counts"].get("completed"), 2)

    def test_a_cyclic_graph_is_a_422(self):
        nodes = [
            {"project": "alpha", "task_id": "a1", "kind": "status_report",
             "title": "alpha", "depends_on": ["beta:b1"]},
            {"project": "beta", "task_id": "b1", "kind": "status_report",
             "title": "beta", "depends_on": ["alpha:a1"]},
        ]
        response = self.client.post("/graph", headers=self.HEADERS, json={"nodes": nodes})
        self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.brain.store.list_tasks("alpha"), [])

    def test_project_context_round_trip_over_http(self):
        written = self.client.post("/context", headers=self.HEADERS,
                                   json={"project_id": "alpha", "key": "stack",
                                         "value": "python 3.13"})
        self.assertEqual(written.status_code, 200, written.text)
        shown = self.client.get("/context/alpha", headers=self.HEADERS)
        self.assertEqual(shown.json()["items"]["stack"]["value"], "python 3.13")
        removed = self.client.delete("/context/alpha/stack", headers=self.HEADERS)
        self.assertTrue(removed.json()["deleted"])


class GraphCliTestCase(unittest.TestCase):
    """The operator can build a graph from a file and run it in two commands."""

    def setUp(self):
        import contextlib
        import io

        self._io = io
        self._ctx = contextlib
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.db = str(self.root / "brain.db")
        self.brain = support.make_brain(Path(self.db))
        self.brain.ensure_project("alpha", "Alpha")
        self.brain.ensure_project("beta", "Beta")
        self.brain.registry.register(EchoUpstream())

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, *args):
        from implementations.brain.cli import main

        out, err = self._io.StringIO(), self._io.StringIO()
        with self._ctx.redirect_stdout(out), self._ctx.redirect_stderr(err):
            code = main(["--db", self.db, "--offline", *args])
        text = out.getvalue().strip()
        return code, (json.loads(text) if text else None), err.getvalue().strip()

    def test_a_graph_file_is_submitted_then_run(self):
        nodes = self.root / "nodes.json"
        nodes.write_text(json.dumps([
            {"project": "beta", "task_id": "b1", "kind": "status_report",
             "title": "beta report"},
            {"project": "alpha", "task_id": "a1", "kind": "status_report",
             "title": "alpha report", "depends_on": ["beta:b1"]},
        ]), encoding="utf-8")
        code, submitted, err = self.run_cli("graph", "--file", str(nodes))
        self.assertEqual(code, 0, err)
        self.assertEqual(submitted["nodes"], 2)

        code, run, err = self.run_cli("graph", "--projects", "alpha,beta", "--run")
        self.assertEqual(code, 0, err)
        self.assertTrue(run["complete"], run)
        self.assertEqual(run["counts"].get("completed"), 2)

    def test_context_is_written_and_read_from_the_cli(self):
        code, _, err = self.run_cli("context", "--project", "alpha",
                                    "--set", "stack=python 3.13")
        self.assertEqual(code, 0, err)
        code, shown, err = self.run_cli("context", "--project", "alpha")
        self.assertEqual(code, 0, err)
        self.assertEqual(shown["items"]["stack"]["value"], "python 3.13")


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
