# OSIRIS Autonomous Developer — Detailed Handoff

**Repository:** https://github.com/maxs-floger1749/OSIRIS-AUTONOMOUS-DEVELOPER  
**Status:** pre-launch engineering foundation; not ready for unattended execution.

## Mission

Build a roadmap-driven engineering system that can safely help maintain OSIRIS. The intended full loop is:

1. Read the owner-controlled roadmap.
2. Select an eligible task.
3. Apply policy and scope checks.
4. Read only explicitly allowed source files.
5. Ask a model for a bounded plan and structured patch proposal.
6. Validate all paths and payloads.
7. Apply changes in a disposable isolated workspace.
8. Run only pre-reviewed test commands in a hardened sandbox.
9. Preserve logs, exit codes, provenance, and risk assessment.
10. Create a narrowly scoped branch and evidence-backed pull request.
11. Request human approval for material changes.
12. Persist task outcome and recover safely after restarts.

The repository does not yet implement this full loop.

## Current implementation

### Policy and paths
- `policy.py` contains ALLOW, APPROVAL_REQUIRED, and DENY decisions.
- Path normalization rejects traversal, absolute paths, empty/root/directory paths, NUL, and Windows drive-qualified paths.
- Protected-path checks include `.osiris_data` at any depth, `.git`, environment files, secrets, and credentials.
- Unknown actions fail closed.

### Persistent state and audit
- `store.py` uses SQLite with task state, runtime controls, approval ledger, and audit events.
- Audit events are linked with SHA-256 hashes and previous-hash references.
- Kill switch defaults off.
- Approval records support pending, approved, rejected, expired, and consumed states.
- Approved actions are one-use; approval details must exactly match the details being authorized.
- Task leases are owner-scoped, expire, recover, and track retries.
- Claims issue monotonically increasing fencing tokens.
- Claim, renewal, and completion enforce the kill switch and lease ownership/token checks.
- Fencing protects the state store. Any future external filesystem or API writer must enforce tokens atomically at the write boundary.

### Orchestration and CLI
- `orchestrator.py` checks the kill switch and exposes cycle-level readiness; it is not a complete task executor.
- `cli.py` provides init, status, cycle, add-task, kill-switch, approval, plan, lease, and doctor operations.
- Database location defaults under the user's home state directory and can be overridden with `OSIRIS_AD_HOME`.
- `doctor` reports open launch gates and returns non-zero while production controls are missing.

### GitHub scope
- `github_scope.py` reads exact individual files through GitHub Contents API.
- It requires an explicit positive allowlist, rejects protected paths before network access, and bounds response sizes.
- It does not perform repository-wide archive or tree reads.
- Production least-privilege credential provisioning and per-repository approved allowlists remain outstanding.

### AI and planning
- `ai_engine.py` provides a bounded Gemini text adapter.
- It reads `GEMINI_API_KEY` from the environment, uses an API-key header, bounds prompts/responses, and sanitizes provider errors.
- Current provider support is Gemini; do not describe the implementation as fully provider-neutral.
- Quota-aware retry/backoff remains incomplete.
- `planner.py` requires strict structured JSON and validates shape, lengths, file paths, and duplicate paths.
- Model output is treated as untrusted. It does not execute commands.

### Patch validation and staging
- `patch_validation.py` validates data-only mappings of repository-relative paths to UTF-8 text.
- It enforces explicit allowlists, protected-path denial, duplicate-path rejection, NUL/binary rejection, and file-count/byte limits.
- `sandbox.py` creates an ephemeral no-follow workspace and stages explicitly allowed text files.
- `worker.py` claims one task, checks its lease and fencing token, and stages validated updates in that temporary workspace.
- The workspace is not a hardened execution sandbox. Worker does not run code, write to the real checkout, call GitHub, create commits, or create PRs.

### Approval
- `approval_manager.py` applies policy and consumes one-use approvals.
- CLI-provided identity strings are not authentication.
- Production requires authenticated operator identity and a secure, revocable approval channel.

### Container and CI
- Dockerfile builds a Python 3.12-slim non-root operator image and runs unit tests during image build.
- Compose uses a persistent named state volume, read-only root filesystem, tmpfs, dropped capabilities, no-new-privileges, and resource limits.
- Compose is an operator CLI starter, not a cloud worker or background scheduler.
- CI is configured for unit tests, Compose validation, and image build.
- Recent GitHub Actions failures exposed no job steps/logs; the root cause is unknown. No green run should be claimed without evidence.

## Known test inventory

The repository includes tests for policy, storage, GitHub scope, configuration, AI adapter, planner, approval manager, doctor, lease/kill-switch guards, fencing tokens, patch validation, sandbox, and worker staging. The latest known CI situation is unresolved. A previous local run covered 32 tests before later lease changes; do not treat that as validation of current HEAD.

## Operational quickstart

```bash
python -m pip install .
python -m unittest discover -s tests -v
python -m osiris_autonomous_developer init
python -m osiris_autonomous_developer status
python -m osiris_autonomous_developer doctor
```

Docker:

```bash
docker compose build
docker compose run --rm osiris-operator init
docker compose run --rm osiris-operator status
docker compose run --rm osiris-operator doctor
```

A non-zero doctor exit is expected while launch gates are unresolved. Keep kill switch off.

## Main remaining launch blockers

- Verified successful test and image-build evidence for current HEAD.
- Security test review and missing concurrency/tamper/error-path coverage.
- Least-privilege GitHub App/token provisioning through secret manager.
- Explicit reviewed source-file allowlists for each target repository.
- Complete provider-neutral AI interface and quota/backoff.
- Planner-to-patch proposal integration.
- Hardened OS/container sandbox.
- Reviewed allowlisted test execution and evidence capture.
- Supervised background worker and scheduler.
- Lease renewal, crash recovery, idempotency, and external fencing.
- Branch/commit/PR publishing with provenance and duplicate detection.
- Authenticated approvals.
- Monitoring, alerts, backups, restore testing, cloud runbook, staged pilot.

## Roadmap authority

`roadmap/MASTER_ROADMAP.md` is owner-controlled. The agent may propose changes but must not silently edit the authoritative roadmap. Milestones are complete only when acceptance criteria, automated tests, security checks, and human review are satisfied.
