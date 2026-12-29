# OSIRIS Autonomous Developer — Master Roadmap

This roadmap is controlled by the repository owner. The agent may propose changes in a PR but must not edit the authoritative roadmap autonomously.

## M0 — Safe foundation
- [x] Establish architecture and security boundaries.
- [x] Add an executable approval-policy core and unit tests.
- [x] Add persistent task state and append-only audit events.
- [x] Add configuration validation and a kill switch.
- [x] Add audit-chain integrity verification.

## M1 — Read-only GitHub integration
- [ ] Add least-privilege GitHub App/token configuration.
- [x] Implement exact-file GitHub Contents reader (no tree/archive listing).
- [x] Enforce explicit positive allowlist and protected-path filtering before reads.
- [x] Add mocked tests proving forbidden paths are rejected before network access.
- [ ] Add production credential provisioning and a reviewed source-file allowlist.

## M2 — AI planning and patch proposals
- [ ] Define provider-neutral AI interface.
- [x] Add bounded Gemini text adapter with sanitized quota errors (backoff still pending).
- [x] Require strict structured task plans; reject malformed output and protected paths.
- [ ] Add patch proposal schema and validate patch size/scope before application.
- [ ] Integrate planner with an approved source-context workflow.

## M3 — Isolated verification
- [ ] Build disposable test worker.
- [ ] Register reviewed test commands per repository.
- [ ] Capture logs, exit codes, resource limits, and provenance.
- [x] Add durable owner-scoped task leases, expiry recovery, persisted retry counts, and blocked-task handling in the state store.
- [ ] Add concurrency stress tests, idempotency keys, lease fencing tokens, and worker-integrated recovery.

## M4 — Pull request automation
- [ ] Create task branches with narrowly scoped permissions.
- [ ] Publish evidence-backed PRs with test status and risk summary.
- [ ] Add duplicate-work detection and idempotency.
- [ ] Require approval for material changes; never auto-merge.

## M5 — Continuous autonomous operation
- [ ] Add durable scheduler and integrate the implemented restart-safe lease primitives into a worker.
- [ ] Add notifications, dashboard/status reports, and operator controls.
- [ ] Add cloud deployment manifests and operational runbooks.
- [ ] Run a staged pilot on a low-risk, explicitly scoped task set.

## Completion definition

A milestone is complete only when its acceptance criteria are met, automated tests pass, security checks are recorded, and a human reviews the evidence. Roadmap completion is not inferred from code generation alone.
