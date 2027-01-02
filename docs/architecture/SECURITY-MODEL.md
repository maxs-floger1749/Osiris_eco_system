# OSIRIS Security Model (Brain slice)

**Status:** working threat model for the implemented Brain slice
**Last updated:** 2026-12-31
**Scope:** `implementations/brain/` — the unified orchestration core. Robotics,
economy, and voice workstreams are out of scope because they are not implemented.

This document records what the code actually enforces. Each control names the
module and the test that proves it. Anything not listed as a control is a
residual risk, not an assumption.

## 1. Assets

| Asset | Where it lives | Why it matters |
|---|---|---|
| Project data (spec, memory, tasks, evidence) | SQLite brain database | Losing or leaking it breaks user trust and project isolation |
| Approvals and audit chain | `brain_approvals`, `brain_audit` | Consequential actions must be attributable and replay-proof |
| Credentials used by providers | process environment only | Leaking them gives access to paid or private services |
| Operator authority | approval decisions | An agent must never grant itself permission |
| Host filesystem and network | outside the sandbox run directory | Untrusted code must not reach it |

## 2. Trust boundaries

1. **Operator → Brain API/CLI.** Trusted, but authenticated: the HTTP boundary
   requires a bearer token and compares it in constant time
   (`server.py`, `config.require_auth`).
2. **Brain → model providers.** Untrusted responses. Model output is validated
   by `plan.Planner` (schema, bounds) and by `verification.ResultVerifier`
   (substance, stubs, policy, secrets) before it can reach memory.
3. **Brain → external tools/capabilities.** Untrusted. Registration requires
   provenance, text screening and an approval-gated sandbox trial
   (`catalog.py`, `orchestrator.run_capability_trial`).
4. **Brain → host OS.** Only through `sandbox.CommandSandbox`, only for an
   allow-listed executable, only with an approved `run_command` or
   `capability_trial` action.
5. **Device → device.** Untrusted peers. Writes carry the revision they were
   based on; stale writes become recorded conflicts (`sync.py`).

## 3. Threats and controls

| # | Threat | Control | Evidence |
|---|---|---|---|
| T1 | Prompt injection inside a capability description or downloaded text changes policy | `catalog.screen_text` blocks high-severity markers at registration; untrusted content is never concatenated into the system prompt | `tests/test_catalog.py::ScreeningTestCase`, `CapabilityValidationTestCase::test_high_severity_description_is_rejected`, scenario `capability_trial` |
| T2 | Malicious tool runs arbitrary commands | Entrypoints require approval; the sandbox allow-lists `python`/`python3`, forbids shell interpretation, uses a fresh run directory and a scrubbed environment | `tests/test_sandbox.py`, scenario `approval_gate`, `capability_trial` |
| T3 | Approval replay or scope widening | Approvals are single-use, scope-hashed over the exact action and payload, project-scoped, and expire; consumption is transactional | `tests/test_approvals.py`, `test_store.py`, scenario `capability_trial` (replay blocked) |
| T4 | Cross-project data access | Every store call asserts project ownership; foreign approvals raise `ProjectMismatch`; devices are bound to one project | `tests/test_store.py`, `test_orchestrator.py::CapabilityTrialTestCase::test_approval_is_project_scoped`, scenario `multi_project` |
| T5 | Secret leakage through logs, memory or findings | `guard.redact_mapping` redacts before storage; `secrets.scan_paths` reports only kind, path, line and length marker; verifier rejects answers containing credential patterns | `tests/test_secrets.py`, `tests/test_guard.py`, scenario `secret_scan` |
| T6 | Silent data loss during concurrent edits | Revision preconditions plus recorded conflicts; the server state is never overwritten by a stale write | `tests/test_sync.py`, scenario `device_sync` |
| T7 | Queue corruption from concurrent workers | Claims are one `BEGIN IMMEDIATE` transaction with monotonic fencing tokens; expired leases are requeued | `tests/test_store.py`, scenario `crash_recovery` |
| T8 | Tampering with history | Hash-linked audit chain with `verify_audit_chain` | `tests/test_store.py`, scenario `capability_trial` |
| T9 | Runaway spend or infinite retry | Per-project spend quota with explicit `quota_exceeded` stop; bounded attempts then `blocked` | `tests/test_economics.py`, scenarios `quota`, `economics` |
| T10 | Prompt-driven destructive action | `guard.requires_approval` classifies destructive/external actions; the planner cannot drop the gate | `tests/test_guard.py`, `tests/test_plan.py` |
| T11 | Unattended operation acting without a human | No daemon, supervisor unit or auto-start ships; `runtime.BrainRuntime` is a library loop started by an operator | `docs/architecture/BRAIN.md` §9 |
| T12 | Memory poisoning by a weak model answer | Deterministic verifier rejects stubs, empty and policy-violating output before storage | `tests/test_verification.py`, scenario `verification_rejects` |
| T13 | Anyone who learns a device id writes to its project | A device may hold a session token; only its SHA-256 digest is stored, every write must present it, and revocation blocks writes immediately | `tests/test_sync_tokens.py` |
| T14 | Sync documents read from a database copy, backup or stolen phone | With `OSIRIS_SYNC_KEY` set, documents and operation records are stored as an authenticated container; a ciphertext moved to another project or document fails to authenticate | `tests/test_sync_crypto.py` |

| T15 | An agent writes to a protected `main`, reaches outside its project's declared paths, or carries credentials into an external domain | The project manifest declares branch, path and payload limits; `EcosystemRegistry.check_task` refuses a default-branch target, a path outside `allowed_paths`, a forbidden payload field and a source-bound task without its sources; the goal is refused before queueing and the dispatcher blocks a task that bypassed the API | `tests/test_ecosystem.py` |
| T16 | A compromised Brain decrypts an RSLN vault | The Brain holds no key material: the contract has no key field, the client refuses an envelope without a key id and a contract version it does not know, sealing and opening require a single-use Approval Gate bound to one purpose, and the `rsln` domain refuses `master_key`, `seed_phrase`, `private_key` and `key_material` in task payloads | `tests/test_vault.py`, `tests/test_ecosystem.py` |
## 4. Least privilege

- The Brain never reads provider credentials from disk; they arrive through the
  process environment (`config.BrainConfig.from_env`).
- `CommandSandbox` passes only `PATH`, `LANG`, `LC_ALL`, `TZ`, `TMPDIR` and
  `PYTHON*` encoding variables to children; no provider keys are inherited.
- Protected runtime paths (`.osiris_data/`, `.git/`, `.hg/`, `.svn/`,
  `node_modules/`, `__pycache__/`) are never read by the secret scanner
  (`secrets.SKIP_DIRECTORIES`). The sandbox refuses a `cwd` that escapes its
  workspace and requires a bare allow-listed executable name, but it does not
  restrict what a child process may open afterwards (see §5.1).
- Capability entries carry `requires_approval = true` whenever an entrypoint
  exists; the catalogue refuses to store an entrypoint that opts out.

## 5. Residual risks (accepted, documented, not fixed)

1. **No OS-level isolation.** Child processes still see the host filesystem and
   can open sockets. There are no cgroups, rlimits, namespaces or egress filters.
   Command execution is a trusted-operator feature, not a defence against hostile
   code.
2. **Deterministic screening only.** `screen_text` matches a marker list; novel
   phrasing bypasses it. It reduces, but does not remove, injection risk.
3. **Encryption is opt-in and partial.** Sync documents and operation records are
   encrypted at rest only when `OSIRIS_SYNC_KEY` is set, and the container is a
   documented stdlib construction (SHAKE-256 keystream + HMAC-SHA256), not a
   reviewed AES-GCM implementation. `brain_memory`, `brain_decisions`, the audit
   chain and the outbox are still plaintext in the same file. The sync key can
   be rotated (`sync --rotate-key`, old secret from `OSIRIS_SYNC_KEY_OLD`, one
   transaction, all-or-nothing), but nothing forces a rotation on a schedule and
   the audit chain itself is not re-encrypted. Transport is plain HTTP behind the
   operator's network — TLS termination stays the deployer's responsibility.
4. **In-process parallelism.** A single host compromise reaches all projects.
5. **Estimated cost.** Spend is estimated from character counts, so a quota can
   be exceeded by a provider that reports different token counts.
6. **No external audit of third-party tools.** A capability that passes a trial
   is proven runnable, not proven honest.

## 6. Reporting a security issue

Record the affected control number (T1–T12), the reproduction command, and
whether the issue is exploitable without an approved action. Do not open a
public issue for anything that exposes a credential; rotate the credential first.
