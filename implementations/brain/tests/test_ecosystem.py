"""Ecosystem project domains: manifests, registry and task policy."""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))

import support  # noqa: E402
from implementations.brain.ecosystem import (  # noqa: E402
    CONTRACT_VERSION,
    DomainDenied,
    EcosystemRegistry,
    ManifestError,
    ProjectManifest,
    discover_manifests,
    load_manifest,
)
from implementations.brain.plan import Plan, PlannedTask  # noqa: E402

try:
    from fastapi.testclient import TestClient

    from implementations.brain import server
except ImportError:  # pragma: no cover - optional dependency
    TestClient = None
    server = None

PROJECTS = pathlib.Path(__file__).resolve().parents[3] / "projects"
TOKEN = "test-token"
HEADERS = {"X-Osiris-Token": TOKEN}


def manifest(**overrides):
    data = {
        "contract_version": CONTRACT_VERSION,
        "name": "Demo",
        "domain": "demo",
        "repository": "https://github.com/example/demo",
        "default_branch": "main",
        "owner": "example",
        "license": "",
        "integration": "adapter",
        "permission_profile": "branch_write",
    }
    data.update(overrides)
    return data


class ManifestTestCase(unittest.TestCase):
    def test_a_complete_manifest_loads(self):
        parsed = ProjectManifest.from_dict(manifest())
        self.assertEqual(parsed.domain, "demo")
        self.assertTrue(parsed.writable)
        self.assertEqual(parsed.policy.allowed_paths, ("**",))

    def test_required_fields_are_enforced(self):
        for field in ("name", "domain", "repository", "default_branch", "owner",
                      "integration", "permission_profile"):
            data = manifest()
            del data[field]
            with self.assertRaises(ManifestError, msg=field):
                ProjectManifest.from_dict(data)

    def test_the_domain_must_be_a_slug(self):
        for bad in ("Demo", "1demo", "demo space", "x", "d" * 40):
            with self.assertRaises(ManifestError, msg=bad):
                ProjectManifest.from_dict(manifest(domain=bad))

    def test_the_repository_must_be_https(self):
        for bad in ("git@github.com:example/demo.git", "http://example/demo", ""):
            with self.assertRaises(ManifestError, msg=bad):
                ProjectManifest.from_dict(manifest(repository=bad))

    def test_unknown_integration_and_profile_are_refused(self):
        with self.assertRaises(ManifestError):
            ProjectManifest.from_dict(manifest(integration="monorepo"))
        with self.assertRaises(ManifestError):
            ProjectManifest.from_dict(manifest(permission_profile="root"))

    def test_a_future_contract_version_is_refused(self):
        with self.assertRaises(ManifestError):
            ProjectManifest.from_dict(manifest(contract_version=CONTRACT_VERSION + 1))

    # -------------------------------------------------------- licence gate
    def test_vendoring_without_a_licence_is_refused(self):
        with self.assertRaises(ManifestError) as ctx:
            ProjectManifest.from_dict(manifest(integration="vendored"))
        self.assertIn("licence", str(ctx.exception))

    def test_vendoring_a_permissive_licence_is_allowed(self):
        parsed = ProjectManifest.from_dict(
            manifest(integration="vendored", license="MIT"))
        self.assertEqual(parsed.integration, "vendored")

    def test_vendoring_a_reciprocal_licence_needs_a_decision(self):
        with self.assertRaises(ManifestError) as ctx:
            ProjectManifest.from_dict(manifest(integration="vendored", license="GPL-3.0"))
        self.assertIn("reciprocal", str(ctx.exception))

    def test_a_dependency_needs_a_declared_licence(self):
        with self.assertRaises(ManifestError):
            ProjectManifest.from_dict(manifest(integration="dependency"))
        ProjectManifest.from_dict(manifest(integration="dependency", license="Apache-2.0"))

    def test_an_adapter_needs_no_licence(self):
        ProjectManifest.from_dict(manifest(integration="adapter", license=""))

    # ------------------------------------------------------ permission gate
    def test_the_full_profile_needs_the_owner(self):
        with self.assertRaises(ManifestError):
            ProjectManifest.from_dict(manifest(permission_profile="full"))
        parsed = ProjectManifest.from_dict(
            manifest(permission_profile="full", approved_by_owner=True))
        self.assertTrue(parsed.writable)

    def test_read_only_cannot_also_allow_list_kinds(self):
        with self.assertRaises(ManifestError):
            ProjectManifest.from_dict(manifest(
                permission_profile="read_only",
                policy={"allowed_kinds": ["analysis"]}))

    def test_allowed_paths_must_stay_inside_the_repository(self):
        for bad in ("/etc/passwd", "../outside/**"):
            with self.assertRaises(ManifestError, msg=bad):
                ProjectManifest.from_dict(manifest(allowed_paths=[bad]))

    def test_path_matching(self):
        parsed = ProjectManifest.from_dict(manifest(allowed_paths=["app/**", "README.md"]))
        self.assertTrue(parsed.path_allowed("app/main.js"))
        self.assertTrue(parsed.path_allowed("./app/main.js"))
        self.assertTrue(parsed.path_allowed("README.md"))
        self.assertFalse(parsed.path_allowed("server/secrets.js"))


class RegistryTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "brain.db"
        self.registry = EcosystemRegistry(self.db)
        self.registry.init()

    def tearDown(self):
        self.temp.cleanup()

    def _register(self, **overrides):
        return self.registry.register(ProjectManifest.from_dict(manifest(**overrides)))

    def test_register_get_and_list(self):
        result = self._register()
        self.assertFalse(result["replaced"])
        stored = self.registry.get("demo")
        self.assertEqual(stored.repository, "https://github.com/example/demo")
        self.assertEqual([row["domain"] for row in self.registry.list_domains()], ["demo"])

    def test_a_second_registration_needs_replace(self):
        self._register()
        with self.assertRaises(ManifestError):
            self._register()
        updated = self.registry.register(
            ProjectManifest.from_dict(manifest(permission_profile="read_only")),
            replace=True)
        self.assertTrue(updated["replaced"])
        self.assertEqual(updated["registered"], updated["updated"])
        self.assertEqual(self.registry.get("demo").permission_profile, "read_only")

    def test_replace_keeps_the_original_registration_stamp(self):
        first = self._register()
        updated = self.registry.register(
            ProjectManifest.from_dict(manifest(license="MIT", integration="dependency")),
            replace=True)
        self.assertTrue(updated["replaced"])
        self.assertEqual(updated["registered"], first["registered"])
        self.assertEqual(self.registry.get("demo").license, "MIT")

    def test_persistence_across_instances(self):
        self._register()
        again = EcosystemRegistry(self.db)
        self.assertEqual([row["domain"] for row in again.list_domains()], ["demo"])

    def test_remove(self):
        self._register()
        self.assertTrue(self.registry.remove("demo")["removed"])
        with self.assertRaises(KeyError):
            self.registry.get("demo")
        with self.assertRaises(KeyError):
            self.registry.remove("demo")

    def test_report_counts_integrations_and_licences(self):
        self._register()
        self.registry.register(ProjectManifest.from_dict(
            manifest(domain="dep", integration="dependency", license="MIT")),
            replace=True)
        report = self.registry.report()
        self.assertEqual(report["domains"], 2)
        self.assertEqual(report["by_integration"], {"adapter": 1, "dependency": 1})
        self.assertEqual(report["unlicensed"], ["demo"])

    def test_register_directory_skips_invalid_manifests(self):
        root = pathlib.Path(self.temp.name) / "projects"
        good = root / "demo"
        bad = root / "broken"
        good.mkdir(parents=True)
        bad.mkdir(parents=True)
        (good / "osiris.project.json").write_text(json.dumps(manifest()), encoding="utf-8")
        (bad / "osiris.project.json").write_text(
            json.dumps(manifest(domain="broken", integration="vendored")), encoding="utf-8")
        result = self.registry.register_directory(root)
        self.assertEqual(result["registered"], ["demo"])
        self.assertEqual(len(result["skipped"]), 1)
        self.assertIn("vendored", result["skipped"][0])

    def test_the_repository_manifests_are_valid(self):
        found = discover_manifests(PROJECTS)
        self.assertEqual([path.parent.name for path in found],
                         ["osiris", "rsln", "titan"])
        domains = {load_manifest(path).domain for path in found}
        self.assertEqual(domains, {"osiris", "rsln", "titan"})
        result = self.registry.register_directory(PROJECTS)
        self.assertEqual(result["registered"], ["osiris", "rsln", "titan"])
        self.assertEqual(result["skipped"], [])


class PolicyTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "brain.db"
        self.registry = EcosystemRegistry(self.db)
        self.registry.init()
        self.registry.register_directory(PROJECTS)

    def tearDown(self):
        self.temp.cleanup()

    def test_an_unknown_domain_is_denied(self):
        decision = self.registry.check_task("nope", "analysis", {})
        self.assertFalse(decision.allowed)
        self.assertIn("not registered", decision.reasons[0])

    def test_osint_work_needs_its_sources(self):
        denied = self.registry.check_task("titan", "research", {})
        self.assertFalse(denied.allowed)
        self.assertIn("sources", " ".join(denied.reasons))
        allowed = self.registry.check_task(
            "titan", "research", {"sources": ["https://example.org/report"]})
        self.assertTrue(allowed.allowed)

    def test_the_brain_never_receives_key_material(self):
        for field in ("master_key", "seed_phrase", "private_key", "key_material"):
            decision = self.registry.check_task("rsln", "analysis", {field: "x"})
            self.assertFalse(decision.allowed, field)
            self.assertIn("must not cross", " ".join(decision.reasons))

    def test_credentials_are_refused_for_titan(self):
        decision = self.registry.check_task("titan", "analysis", {"credentials": ["a"]})
        self.assertFalse(decision.allowed)

    def test_the_protected_branch_is_never_a_target(self):
        for domain in ("osiris", "titan", "rsln"):
            decision = self.registry.check_task(domain, "coding", {"branch": "main"})
            self.assertFalse(decision.allowed, domain)
            self.assertIn("protected default branch", " ".join(decision.reasons))
        feature = self.registry.check_task("titan", "coding",
                                           {"branch": "fix/queue-timeout"})
        self.assertTrue(feature.allowed)

    def test_writes_to_main_are_refused(self):
        decision = self.registry.check_task("osiris", "coding", {"writes_to_main": True})
        self.assertFalse(decision.allowed)

    def test_paths_outside_the_declared_scope_are_refused(self):
        decision = self.registry.check_task("titan", "coding", {},
                                            paths=["engine/collector.py"])
        self.assertFalse(decision.allowed)
        self.assertIn("outside the declared scope", " ".join(decision.reasons))
        inside = self.registry.check_task("titan", "coding", {},
                                          paths=["rsl-v6/js/app.js"])
        self.assertTrue(inside.allowed)

    def test_a_read_only_domain_refuses_mutating_kinds(self):
        self.registry.register(ProjectManifest.from_dict(
            manifest(domain="mirror", permission_profile="read_only")), replace=True)
        denied = self.registry.check_task("mirror", "command", {})
        self.assertFalse(denied.allowed)
        allowed = self.registry.check_task("mirror", "analysis", {})
        self.assertTrue(allowed.allowed)

    def test_denied_and_allow_listed_kinds(self):
        self.registry.register(ProjectManifest.from_dict(
            manifest(domain="strict", policy={"denied_kinds": ["command"]})),
            replace=True)
        self.assertFalse(self.registry.check_task("strict", "command", {}).allowed)
        self.registry.register(ProjectManifest.from_dict(
            manifest(domain="narrow", policy={"allowed_kinds": ["analysis"]})),
            replace=True)
        self.assertFalse(self.registry.check_task("narrow", "coding", {}).allowed)
        self.assertTrue(self.registry.check_task("narrow", "analysis", {}).allowed)

    def test_require_task_raises(self):
        with self.assertRaises(DomainDenied):
            self.registry.require_task("rsln", "analysis", {"master_key": "x"})
        decision = self.registry.require_task("rsln", "analysis", {})
        self.assertTrue(decision.allowed)


class BrainDomainTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.ensure_project("p1")

    def tearDown(self):
        self.temp.cleanup()

    def test_registering_the_repository_domains(self):
        result = self.brain.register_project_domains(PROJECTS)
        self.assertEqual(result["registered"], ["osiris", "rsln", "titan"])
        self.assertEqual(self.brain.domain("titan")["repository"],
                         "https://github.com/maxs-floger1749/TitanOS")
        self.assertEqual(self.brain.domain_report()["domains"], 3)

    def test_adding_a_single_manifest_and_removing_it(self):
        self.brain.register_domain(PROJECTS / "titan" / "osiris.project.json")
        self.assertEqual([row["domain"] for row in self.brain.domains()], ["titan"])
        self.assertTrue(self.brain.remove_domain("titan")["removed"])
        self.assertEqual(self.brain.domains(), [])

    def test_a_goal_carries_its_domain_into_every_task(self):
        self.brain.register_project_domains(PROJECTS)
        submission = self.brain.submit_goal("p1", "Review the queue status",
                                           domain="titan")
        self.assertTrue(submission["task_ids"])
        for task_id in submission["task_ids"]:
            self.assertEqual(
                self.brain.store.get_task("p1", task_id)["payload"]["domain"], "titan")

    def test_an_unknown_domain_cannot_receive_a_goal(self):
        with self.assertRaises(KeyError):
            self.brain.submit_goal("p1", "Review the queue status", domain="ghost")
        self.assertEqual(sum(self.brain.project_status("p1")["tasks"].values()), 0)

    def test_a_denied_plan_is_refused_before_anything_is_queued(self):
        self.brain.register_project_domains(PROJECTS)
        plan = Plan(goal="Read the doctoral thesis",
                    summary="one task",
                    tasks=(PlannedTask("t1", "research", "Read the thesis"),),
                    source="test")
        with self.assertRaises(DomainDenied) as ctx:
            self.brain.submit_goal("p1", "Read the doctoral thesis", plan=plan,
                                   domain="titan")
        self.assertIn("sources", str(ctx.exception))
        self.assertEqual(sum(self.brain.project_status("p1")["tasks"].values()), 0)

    def test_a_permitted_plan_is_queued(self):
        self.brain.register_project_domains(PROJECTS)
        plan = Plan(goal="Summarise one report",
                    summary="one task",
                    tasks=(PlannedTask("t1", "research", "Summarise one report",
                                       payload={"sources": ["https://example.org"]}),),
                    source="test")
        submission = self.brain.submit_goal("p1", "Summarise one report", plan=plan,
                                           domain="titan")
        self.assertEqual(submission["task_ids"], ["t1"])
        task = self.brain.store.get_task("p1", "t1")
        self.assertEqual(task["payload"]["sources"], ["https://example.org"])
        self.assertEqual(task["payload"]["domain"], "titan")

    def test_the_guard_stops_a_task_that_bypassed_the_api(self):
        self.brain.register_project_domains(PROJECTS)
        self.brain.store.add_task("p1", "sneaky", "status_report", "Leak the key",
                                  payload={"domain": "rsln", "master_key": "hunter2"})
        report = self.brain.run("p1")
        self.assertEqual(report["reports"][0]["status"], "blocked")
        self.assertIn("domain policy", report["reports"][0]["error"])
        self.assertIn("master_key", report["reports"][0]["error"])
        stored = self.brain.store.get_task("p1", "sneaky")
        self.assertEqual(stored["status"], "blocked")
        # a policy refusal is permanent: one attempt, no retry loop
        self.assertEqual(stored["attempts"], 1)

    def test_a_task_without_a_domain_is_untouched_by_the_guard(self):
        self.brain.store.add_task("p1", "plain", "status_report", "Count the queue")
        report = self.brain.run("p1")
        self.assertEqual(report["reports"][0]["status"], "completed")


@unittest.skipIf(TestClient is None, "fastapi is not installed")
class EcosystemHttpTestCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = pathlib.Path(self.temp.name) / "brain.db"
        self.brain = support.make_brain(self.db)
        self.brain.register_project_domains(PROJECTS)
        server.set_brain(self.brain)
        self.client = TestClient(server.app)

    def tearDown(self):
        self.temp.cleanup()

    def test_listing_domains(self):
        response = self.client.get("/ecosystem/domains", headers=HEADERS)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual([row["domain"] for row in body["domains"]],
                         ["osiris", "rsln", "titan"])
        self.assertEqual(body["report"]["domains"], 3)

    def test_reading_one_domain(self):
        response = self.client.get("/ecosystem/domains/rsln", headers=HEADERS)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["integration"], "adapter")

    def test_an_unknown_domain_is_404(self):
        response = self.client.get("/ecosystem/domains/ghost", headers=HEADERS)
        self.assertEqual(response.status_code, 404)

    def test_registering_over_http(self):
        payload = {"manifest": manifest(domain="newbie")}
        response = self.client.post("/ecosystem/domains", json=payload, headers=HEADERS)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["domain"], "newbie")

    def test_an_invalid_manifest_is_rejected_over_http(self):
        payload = {"manifest": manifest(domain="bad", integration="vendored")}
        response = self.client.post("/ecosystem/domains", json=payload, headers=HEADERS)
        self.assertEqual(response.status_code, 400)
        self.assertIn("licence", response.json()["detail"])

    def test_checking_a_task_over_http(self):
        body = {"domain": "titan", "kind": "research", "payload": {}}
        response = self.client.post("/ecosystem/check", json=body, headers=HEADERS)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["allowed"])
        allowed = self.client.post(
            "/ecosystem/check",
            json={"domain": "titan", "kind": "research",
                  "payload": {"sources": ["https://example.org"]}},
            headers=HEADERS)
        self.assertTrue(allowed.json()["allowed"])

    def test_domain_routes_need_a_token(self):
        self.assertEqual(self.client.get("/ecosystem/domains").status_code, 401)


if __name__ == "__main__":
    unittest.main()
