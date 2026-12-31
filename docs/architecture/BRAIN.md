# OSIRIS Brain — canonical orchestration contracts

**Status:** implemented and tested vertical slice (2026-12-31)
**Module:** `implementations/brain/`
**Charter alignment:** [OSIRIS Charter](OSIRIS-CHARTER.md) §4.1 (Brain, planning, memory), §6 (modularity), §7 (security and approvals)

## 1. What the Brain is

`implementations/brain` is the single coordinator of the ecosystem. It owns one durable
store, one memory, one model router, one planner, one agent registry, one
verifier, and one dispatcher. `apps/osiris/src/assistant/` and
`implementations/autonomous_developer/` remain separate capabilities; neither defines a
competing Brain, queue, or memory store. The autonomous developer keeps its own
task-state service for repository work and is treated as a replaceable execution
capability of the platform.

```
goal ──► Planner ──► BrainStore (tasks + dependencies + approvals)
                          │
                          ▼
                   Dispatcher (parallel, leased)
                          │
                 AgentRegistry ──► specialised agents ──► model router
                          │
                          ▼
                   ResultVerifier ──► accepted artifact ──► BrainMemory
```

## 2. Module contracts

| Module | Responsibility | Never does |
|---|---|---|
| `store.BrainStore` | Projects, tasks, dependency graph, leases with fencing tokens, retries, recovery, approvals, hash-linked audit log | Execute work, call models |
| `memory.BrainMemory` | Project-scoped notes, decisions, artifacts, relevance recall, export, delete, credential redaction | Store credentials, cross project reads |
| `router.ModelRouter` | Provider-neutral adapters (Gemini, OpenAI-compatible/local), capability routing, health cool-down, fallback | Accept caller-supplied URLs |
| `plan.Planner` | Goal → validated task plan (model JSON or deterministic fallback) | Queue unvalidated model output |
| `agents.AgentRegistry` | Task kind → agent selection; model agents and deterministic helpers | Write to the store |
| `verification.ResultVerifier` | Deterministic acceptance checks (structure, substance, stubs, policy, secrets, evidence) | Trust or execute agent output |
| `dispatch.Dispatcher` | Parallel execution under leases, dependency order, retries with backoff, approval gating | Skip verification |
| `orchestrator.BrainCore` | Single entry point: projects, goals, runs, approvals, status, export/delete | Bypass the approval gate |
| `server` (FastAPI) | Token-authenticated HTTP boundary with project scoping | Serve without a configured token |

## 3. Task lifecycle

`queued → in_progress → completed | failed → queued (retry) → blocked`

- A task becomes claimable only when every dependency is `completed` and its
  backoff has elapsed.
- A claim is one `BEGIN IMMEDIATE` transaction: dependency check, optional
  approval consumption, attempt increment, lease insert with a monotonic
  fencing token.
- `failed` requeues with backoff while `attempts < max_attempts`; after that the
  task and every dependent task are `blocked`, so the queue cannot spin.
- `recover_expired_leases` requeues work abandoned by a crashed worker, which is
  what makes restarts safe.

## 4. Approval gate

A task with `approval_id` cannot be claimed until the approval record is
`approved` and not expired. Consumption happens inside the same transaction as
the claim, so an approval authorises exactly one execution. The approval scope is
bound to `{action, task_kind, title, payload}` by SHA-256; a task whose scope
differs from the approved scope is refused. Actions in `guard.DENIED_ACTIONS`
are never executed. Consequential actions (`publish_artifact`, `spend_money`,
`modify_production`, …) always require a record.

## 5. Isolation, secrets, and audit

- Every store and memory call takes a `project_id`; a task or approval from
  another project raises `ProjectMismatch` (HTTP 403), an unknown project raises
  `ProjectNotFound` (HTTP 404).
- Stored memory, task results, and API output are redacted (`guard.redact_secrets`)
  before persistence; the verifier rejects results containing credential
  material.
- The audit log is a SHA-256 hash chain (`verify_audit_chain`).
- The HTTP boundary requires `X-Osiris-Token` (or `Authorization: Bearer`) and
  compares tokens in constant time. With no `OSIRIS_BRAIN_TOKEN` configured the
  mutating API returns 503 instead of running unprotected.
- The Brain never executes shell commands or fetches caller-provided URLs.

## 6. Configuration

| Variable | Default | Meaning |
|---|---|---|
| `OSIRIS_BRAIN_DB` | `data/osiris_brain.db` | SQLite file for state, memory, approvals, audit |
| `OSIRIS_BRAIN_TOKEN` | empty | API token; empty closes the mutating API |
| `OSIRIS_BRAIN_REQUIRE_AUTH` | `true` | Disable only for isolated local experiments |
| `OSIRIS_BRAIN_MAX_PARALLEL` | `4` | Concurrent tasks per run |
| `OSIRIS_BRAIN_LEASE_SECONDS` | `300` | Task lease duration |
| `OSIRIS_BRAIN_MAX_ATTEMPTS` | `3` | Retries before a task is blocked |
| `OSIRIS_BRAIN_BACKOFF_SECONDS` | `0.5` | Delay before a retry is claimable |
| `OSIRIS_BRAIN_MAX_TASKS_PER_RUN` | `20` | Run budget |
| `OSIRIS_BRAIN_MAX_PLAN_TASKS` | `8` | Plan size limit |
| `OSIRIS_BRAIN_APPROVAL_TTL` | `86400` | Approval lifetime |
| `GEMINI_API_KEY`, `OPENAI_API_KEY`, `OLLAMA_BASE_URL` | empty | Model providers (optional) |

## 7. HTTP API

Public: `GET /health`.
Token-protected: `POST /think`, `POST /projects`,
`GET /projects/{project_id}/status`, `POST /goals`, `POST /run`,
`GET /tasks`, `GET /memory`, `GET /approvals`, `POST /approvals/decide`,
`POST /runtime/pause`, `GET /export`, `POST /memory/delete`,
`POST /decisions/outcome`.

## 8. Running and testing

```bash
pip install -r implementations/brain/requirements.txt pytest httpx
python -m pytest implementations/brain/tests -q
python -m unittest discover -s implementations/brain/tests -t implementations/brain/tests -q

export OSIRIS_BRAIN_TOKEN=change-me
python -m uvicorn implementations.brain.server:app --host 127.0.0.1 --port 8090
```

## 9. Known limitations

- Parallelism is in-process threads. A multi-host deployment needs a shared
  database and a worker pool; the lease/fencing primitives already support it but
  no worker pool ships yet.
- Without a reachable model provider the Brain only runs the deterministic
  `status_report` path; analysis, research, and coding tasks retry and then block.
- The verifier is deterministic, not semantic: it cannot judge whether an answer
  is factually correct, only whether it is well-formed, substantive, safe, and
  evidence-bearing.
- The API is synchronous HTTP without streaming or WebSocket updates; cross-device
  sync and voice are not part of this slice.
- Memory retrieval is lexical, not embedding-based.
