# Launch readiness gate

## Current decision: NOT READY FOR UNATTENDED EXECUTION

The repository is a development foundation, not yet a production autonomous
developer. The default kill switch must remain disabled.

## Implemented building blocks

- Deterministic deny/approval/allow policy core.
- Persistent SQLite task state and approval ledger.
- Atomic owner-scoped task leases with expiry recovery, persisted retry counts, and a blocked state after the retry budget is exhausted; claim, renewal, and completion enforce the kill switch, and completion rechecks the active lease inside a write transaction. Monotonically increasing fencing tokens are now issued per claim and required by renew, finish, and the worker guard. External filesystems and APIs must enforce tokens atomically at their own write boundary.
- Hash-linked audit events with integrity verification.
- Exact-file GitHub Contents reader with explicit positive allowlist, protected
  path denial, and response size bounds.
- Bounded Gemini text adapter with sanitized quota and authentication failures.
- Strict JSON task planner that rejects malformed output and protected paths.
- Data-only patch proposal validator with exact per-task path allowlists, protected-path denial, duplicate-path rejection, UTF-8/NUL checks, and file-count/byte limits; it does not write or execute code.
- Lease-bound worker staging that materializes allowlisted text files into an ephemeral workspace and checks the active lease/fencing token before each write; no repository writes or code execution.
- Operator CLI for state, approvals, kill switch, manual planning, and low-level task lease controls (not an autonomous executor).
- Non-root Docker operator image with persistent SQLite volume support, read-only container filesystem, dropped Linux capabilities, process/memory/CPU limits, and build-time unit tests. Docker Compose configuration is included.
- Mocked tests for policy, storage, GitHub read scope, AI adapter, planner, and config.

## Required before launch

- [ ] Obtain a successful test and container-build run for the current HEAD on a working CI runner or verified local host. The last observed GitHub Actions runner attempt remained queued and exposed no steps/logs; the runner failure is not diagnosed. The last user-confirmed local run covered 32 tests before the lease changes. Later CI runs failed without accessible job steps or downloadable logs; the cause remains undiagnosed. Recent commits have no associated push workflow run.
- [ ] Review all source and security tests; add tests for audit tampering,
      concurrent approvals, malformed GitHub responses, and provider error cases.
- [ ] Provision a least-privilege GitHub App installation token through a secret
      manager; never put tokens in repository files or CLI arguments.
- [ ] Approve a narrow source-file allowlist that excludes .osiris_data, .git,
      secrets, credentials, and all unrelated private data.
- [ ] Extend the current provider adapter into a fully provider-neutral interface and add quota-aware retry/backoff. A strict file-update validation boundary and ephemeral data-only workspace now exist, but model-to-patch generation is not wired to the worker.
- [ ] Harden the disposable workspace into an OS/container sandbox with enforced CPU,
      memory, process, time, filesystem, and network restrictions. The current
      workspace only isolates staged files from the checkout; it is not a security
      boundary for executing untrusted code.
- [x] Enforce the kill switch inside atomic SQLite task-claim and lease-finish transactions; add direct-call regression tests for disabled switch and expired lease.
- [ ] Add a supervised background worker, lease renewal during long operations,
      concurrency stress tests, idempotency keys, external-resource fencing
      enforcement, and end-to-end crash-recovery verification.
- [ ] Implement branch/commit/PR publishing with path and size checks, provenance,
      duplicate detection, and approval checks.
- [ ] Connect approval decisions to authenticated operator identity and a secure,
      revocable approval channel. CLI identity strings are not authentication.
- [ ] Add monitoring, alerts, backups, restore test, and a production cloud deployment runbook. The current Compose file is a restricted operator-mode starter, not a cloud worker deployment.
- [ ] Run a staged pilot on a disposable test repository before enabling OSIRIS.

## Launch preflight

The CLI exposes `python -m osiris_autonomous_developer doctor`. It verifies the local audit chain and conservative disabled defaults, then exits non-zero while the executor, sandbox, authenticated approval channel, and GitHub patch/PR pipeline are absent. This is a fail-closed diagnostic, not an unattended-launch approval.

## Configuration

Start from deploy/runtime.env.example. Store actual credentials only in the
cloud secret manager. Keep OSIRIS_ALLOWED_SOURCE_PATHS empty until the exact
reviewed file list has been approved. The template intentionally has no token
values and leaves autonomous operation disabled.

## Hard safety gates

- .osiris_data must never be read, enumerated, copied, staged, uploaded,
  modified, or deleted.
- AI output is untrusted. Never execute model-generated shell commands.
- No merge, production deployment, migration, secret change, or physical-device
  action without explicit authenticated human approval.
- Never turn on the kill switch to compensate for missing worker capabilities.
- A green CI run and a human-reviewed security checklist are launch prerequisites.
