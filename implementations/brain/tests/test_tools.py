"""Tool registry: permission scopes, argv construction and approval gating."""
from __future__ import annotations

import json
import pathlib
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

import support  # noqa: E402
from implementations.brain.store import ApprovalRequired  # noqa: E402
from implementations.brain.tools import (  # noqa: E402
    ToolDenied,
    ToolError,
    ToolRegistry,
    ToolSpec,
    specs_from,
    verify_argv,
)

PY = ("python3", "-c", "print(1)")


def _tool(**overrides) -> ToolSpec:
    values = {"name": "echo-tool", "description": "prints a constant", "argv": PY}
    values.update(overrides)
    return ToolSpec(**values)


class ToolSpecTestCase(unittest.TestCase):
    def test_valid_spec_has_no_problems(self):
        self.assertEqual(_tool().problems(), [])
        self.assertEqual(_tool().placeholders(), ())

    def test_spec_rejects_invalid_definitions(self):
        cases = {
            "name": _tool(name="Bad Name"),
            "description": _tool(description=" "),
            "argv": _tool(argv=()),
            "path": _tool(argv=("/usr/bin/env", "true")),
            "actions": _tool(actions=()),
            "action syntax": _tool(actions=("Run It",)),
            "projects": _tool(projects=()),
            "timeout": _tool(timeout_seconds=0),
            "undeclared placeholder": _tool(argv=("python3", "{target}")),
            "unused parameter": _tool(parameters=("target",)),
            "control characters": _tool(argv=("python3", "a\nb")),
        }
        for label, spec in cases.items():
            with self.subTest(label):
                self.assertNotEqual(spec.problems(), [], label)

    def test_project_scope_matching(self):
        self.assertTrue(_tool().allows_project("anything"))
        scoped = _tool(projects=("alpha",))
        self.assertTrue(scoped.allows_project("alpha"))
        self.assertFalse(scoped.allows_project("beta"))


class ToolRegistryTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.tmp.name) / "brain.db"
        self.registry = ToolRegistry(self.db)
        self.registry.init()

    def tearDown(self):
        self.tmp.cleanup()

    def test_registration_is_validated_persistent_and_unique(self):
        record = self.registry.register(_tool(parameters=(), actions=("run", "check")))
        self.assertEqual(record["name"], "echo-tool")
        self.assertEqual(record["actions"], ("run", "check"))
        self.assertTrue(record["requires_approval"])
        self.assertEqual([item["name"] for item in self.registry.list()], ["echo-tool"])
        with self.assertRaises(ToolError):
            self.registry.register(_tool())
        with self.assertRaises(ToolError):
            self.registry.register(_tool(name="bad name"))

    def test_authorize_enforces_project_and_action_scopes(self):
        self.registry.register(_tool(projects=("alpha",), actions=("run", "check")))
        self.assertEqual(self.registry.authorize("echo-tool", "alpha").name, "echo-tool")
        with self.assertRaises(ToolDenied):
            self.registry.authorize("echo-tool", "beta")
        with self.assertRaises(ToolDenied):
            self.registry.authorize("echo-tool", "alpha", "deploy")
        with self.assertRaises(KeyError):
            self.registry.authorize("ghost", "alpha")

    def test_build_argv_substitutes_only_declared_parameters(self):
        tool = _tool(argv=("python3", "{action}", "{target}"),
                     actions=("run", "check"), parameters=("target",))
        self.assertEqual(
            self.registry.build_argv(tool, "check", {"target": "src"}),
            ["python3", "check", "src"])
        with self.assertRaises(ToolError):
            self.registry.build_argv(tool, "run", {})
        with self.assertRaises(ToolError):
            self.registry.build_argv(tool, "run", {"target": "a", "extra": "b"})
        with self.assertRaises(ToolError):
            self.registry.build_argv(tool, "run", {"target": ""})
        with self.assertRaises(ToolError):
            self.registry.build_argv(tool, "run", {"target": "x" * 513})

    def test_verify_argv_rejects_swapped_arguments(self):
        tool = _tool()
        verify_argv(tool, list(PY))
        with self.assertRaises(ToolError):
            verify_argv(tool, ["python3", "-c"])
        with self.assertRaises(ToolError):
            verify_argv(tool, ["python3", "-c", "print(2)"])
        with self.assertRaises(ToolError):
            verify_argv(tool, ["sh", "-c", "print(1)"])

    def test_delete_removes_the_tool(self):
        self.registry.register(_tool())
        self.registry.delete("echo-tool")
        self.assertEqual(self.registry.list(), [])
        with self.assertRaises(KeyError):
            self.registry.delete("echo-tool")

    def test_specs_from_mappings(self):
        specs = specs_from([{"name": "t1", "description": "d", "argv": ["python3", "-V"]}])
        self.assertEqual(specs[0].name, "t1")
        self.assertEqual(specs[0].argv, ("python3", "-V"))
        self.assertEqual(specs[0].actions, ("run",))
        self.assertTrue(specs[0].requires_approval)


class BrainToolIntegrationTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.brain = support.make_brain(pathlib.Path(self.tmp.name) / "brain.db")
        self.brain.ensure_project("alpha")
        self.brain.ensure_project("beta")
        self.brain.register_tool(_tool())

    def tearDown(self):
        self.tmp.cleanup()

    def test_tool_call_needs_approval_and_executes_once(self):
        request = self.brain.request_tool_run("alpha", "echo-tool")
        self.assertEqual(request["status"], "pending")
        approval_id = request["approval_id"]
        with self.assertRaises(ApprovalRequired):
            self.brain.run_tool("alpha", approval_id)

        self.brain.store.decide_approval("alpha", approval_id, True,
                                        decided_by="operator", note="ok")
        result = self.brain.run_tool("alpha", approval_id)
        self.assertTrue(result["sandbox"]["ok"])
        self.assertEqual(result["sandbox"]["stdout"].strip(), "1")
        with self.assertRaises(ApprovalRequired):
            self.brain.run_tool("alpha", approval_id)

        events = [event["event_type"] for event in self.brain.store.audit_events("alpha")]
        self.assertIn("tool_run", events)
        self.assertTrue(self.brain.store.verify_audit_chain())

    def test_denied_tool_never_creates_an_approval(self):
        self.brain.register_tool(_tool(name="alpha-only", projects=("alpha",)))
        with self.assertRaises(ToolDenied):
            self.brain.request_tool_run("beta", "alpha-only")
        self.assertEqual(self.brain.store.list_approvals("beta"), [])

    def test_approval_is_bound_to_the_exact_argv(self):
        self.brain.register_tool(_tool(name="param-tool",
                                      argv=("python3", "-c", "{script}"),
                                      parameters=("script",)))
        request = self.brain.request_tool_run("alpha", "param-tool",
                                             values={"script": "print(2)"})
        approval_id = request["approval_id"]
        self.assertEqual(request["details"]["payload"]["argv"],
                         ["python3", "-c", "print(2)"])
        self.brain.store.decide_approval("alpha", approval_id, True,
                                        decided_by="operator", note="ok")

        with sqlite3.connect(self.brain.store.db_path) as db:
            row = db.execute("SELECT details_json FROM brain_approvals"
                             " WHERE approval_id=?", (approval_id,)).fetchone()
            scope = json.loads(row[0])
            scope["payload"]["argv"] = ["python3", "-c", "print(999)"]
            db.execute("UPDATE brain_approvals SET details_json=? WHERE approval_id=?",
                       (json.dumps(scope), approval_id))

        with self.assertRaises(ApprovalRequired):
            self.brain.run_tool("alpha", approval_id)

    def test_unknown_tool_is_a_lookup_error(self):
        with self.assertRaises(KeyError):
            self.brain.request_tool_run("alpha", "ghost")
        self.brain.delete_tool("echo-tool")
        with self.assertRaises(KeyError):
            self.brain.request_tool_run("alpha", "echo-tool")

    def test_tool_without_approval_requirement_reports_no_approval(self):
        self.brain.register_tool(_tool(name="free-tool", requires_approval=False))
        request = self.brain.request_tool_run("alpha", "free-tool")
        self.assertEqual(request["status"], "not_required")
        self.assertEqual(request["approval_id"], "")
        self.assertEqual(request["argv"], list(PY))

    def test_the_agent_cannot_approve_the_tool_it_requested(self):
        request = self.brain.request_tool_run("alpha", "echo-tool")
        approval_id = request["approval_id"]
        record = self.brain.store.get_approval("alpha", approval_id)
        self.assertEqual(record["requested_by"], "agent")
        with self.assertRaises(ValueError) as caught:
            self.brain.store.decide_approval("alpha", approval_id, True,
                                             decided_by="agent")
        self.assertIn("separation of duties", str(caught.exception))
        self.assertEqual(
            self.brain.store.get_approval("alpha", approval_id)["status"], "pending")
        self.brain.store.decide_approval("alpha", approval_id, True,
                                         decided_by="operator")
        self.assertTrue(self.brain.run_tool("alpha", approval_id)["sandbox"]["ok"])


if __name__ == "__main__":
    unittest.main()
