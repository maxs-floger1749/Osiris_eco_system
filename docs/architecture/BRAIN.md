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
### Decision log

Decisions are append-only. `record_decision(..., supersedes=<id>)` writes the new
row and marks the old one `superseded` with a `superseded_by` pointer in a single
transaction, so a reversal can never leave a decision replaced by a row that was
never written. Superseding across projects, superseding an already-replaced
decision, and superseding an unknown id are all refused. Read it back with
`brain decisions <project> [--standing]` or `GET /projects/{id}/decisions`;
`--standing` / `standing_only=true` returns only the decisions still in force.


| `memory.BrainMemory` | Project-scoped notes, append-only decision log (rationale, rejected alternatives, supersession links), artifacts, typed living specification (requirements, constraints, rejected options), relevance recall, export, delete, credential redaction | Store credentials, cross project reads, edit a decision in place |
| `router.ModelRouter` | Provider-neutral adapters (Gemini, OpenAI-compatible/local), capability + cost routing, health cool-down, fallback, token/cost accounting | Accept caller-supplied URLs |
| `plan.Planner` | Goal → validated task plan (model JSON or deterministic fallback) | Queue unvalidated model output |
| `agents.AgentRegistry` | Task kind → agent selection; model agents and deterministic helpers | Write to the store |
| `verification.ResultVerifier` | Deterministic acceptance checks (structure, substance, stubs, policy, secrets, evidence) plus an optional semantic review by `judge.SemanticJudge` | Trust or execute agent output |
| `judge.SemanticJudge` | Asks a model to score an accepted answer against the task, strict JSON only, degrades to `unavailable` on any doubt, never approves what the deterministic checks refused | Replace the deterministic checks or pass an unparseable verdict |
| `ratelimit` | Per-key token bucket at the HTTP boundary: bounded key set, injectable clock, honest `Retry-After` | Decide authorisation or persistence; it only throttles |
| `monitoring` | Fleet health (`/healthz`, `metrics` with no project), threshold alerts (`/alerts`, `alerts`), and a Prometheus text exposition (`/metrics.prom`, `metrics --prom`) built from the existing per-project metrics, so there is no second source of truth | Replace the per-project metrics, scrape secrets, or alert on states the store cannot reach |
| `router.ModelRouter.probe` | Calls every configured provider once and reports ok, latency, error, tokens and cost; failures cool the provider down for real work | Be run in a loop: each probe spends tokens |
| `notify` | `sd_notify` readiness, per-cycle watchdog pings and shutdown for supervised runs; a no-op without `NOTIFY_SOCKET` | Claim liveness without loop progress: the beat comes from the loop |
| `embedding` | Deterministic local character/word feature hashing (blake2b, no model, no network) used to rank memory by hybrid lexical and character similarity | Claim semantic understanding: it matches inflection and typos, not synonyms |
| `dispatch.Dispatcher` | Parallel execution under leases, dependency order, retries with backoff, approval gating, lease heartbeat while an agent works, bounded self-repair of rejected results, `execute_claimed` for externally claimed tasks | Skip verification |
| `worker.WorkerPool` | Several concurrent workers drain one project queue (`run_until_idle`, `run_forever`, `stop`, `status`), recover leases of dead workers, retry contention, isolate per-worker errors | Bypass the dispatcher or verify results itself |
| `orchestrator.BrainCore` | Single entry point: projects, goals, runs, approvals, status, export/delete | Bypass the approval gate |
| `sandbox.CommandSandbox` | Bounded command execution: allowlist, no shell, fresh run directory, scrubbed environment, timeout with process-group kill, output cap, `resource.prlimit` limits (CPU seconds, address space, file size, open files, processes) applied from the parent | Guarantee OS-level isolation (no namespaces, no egress blocking) or run non-allowlisted binaries |
| `runtime.BrainRuntime` | Bounded cycles over several projects, pause handling, idle skip, failure isolation, cooperative stop; bounded by cycles and wall-clock seconds, stoppable through a stop file or SIGINT/SIGTERM, `status()` for operators, `runtime_started`/`runtime_cycle`/`runtime_stopped` audit events | Retry by itself or bypass the dispatcher |
| `server` (`fastapi`) | Token-authenticated REST boundary: `/think`, `/projects`, `/goals`, `/run`, `/tasks`, `/tasks/cancel`, `/progress`, `/memory`, `/approvals`, `/spec`, `/metrics`, `/export`, `/tools*`, `/resources`, `/capabilities*`, `/claims*`, `/research/*`, `/simulations*`, `/scenarios*`, `/proposals*`, `/sync*`, `/projects/{id}/audit`, plus a resumable SSE feed `GET /events` (cursor via `after`/`Last-Event-ID`); domain errors map to 401/403/404/409/422 | Serve without a configured token |
| `cli` (`python -m implementations.brain`) | Operator surface: init, goal, run, work, status, metrics, tasks, approvals, approve, spec, export, pause, simulate, benchmark, budget, overview, money, ontology, calculate, convert, claim, decisions, decision, scan-secrets, reconcile, catalog, sync, fitness, `--offline` | Talk to the network directly |
| `benchmark` | Fixed offline capability suite (planning, review, comparison, summary, claim verification) with deterministic quality checks and per-provider scoring | Claim model quality beyond the checks it runs |
| `economics` | Per-call cost estimation, project budgets, spend reconciliation and quota-stop modelling | Move money or contact a billing API |
| `science` | Dimensional `Unit`/`Quantity` arithmetic with affine temperature conversion, `evaluate()` for spaced-operator expressions with unit folding and no `eval`, and a typed claim ledger (fact, sourced, calculation, hypothesis, suggestion) | Present a hypothesis as a fact, execute an expression as code |
| `secrets` | Credential scanning with redacted findings, placeholder allow-markers, protected-directory skip | Print, store or transmit a secret value |
| `sync` | Per-project document revisions, idempotent operations, explicit conflict resolution, device registration and revocation | Merge conflicting edits silently |
| `ontology` | Palantir-style operational layer: typed objects with a declared property schema, typed links, actions as the only sanctioned mutation path (staged into the Approval Gate when they need a human, bound to the exact patch and single-use), deny-by-default markings per object and per property, and per-source lineage | Move data between systems, run dataset transforms, host functions or an OSDK |
| `monitoring` | One project view (`overview`) and one fleet view (`dashboard`) composed from the modules that own each number, plus alerts, Prometheus output, the metric snapshot and a verifiable hash-chained series of stored fleet snapshots (`capture`/`trend`); the views store nothing themselves, capturing is an explicit operation | A retention policy for the series beyond pruning, and repair rather than only reporting |
| `money` | Bookkeeping, not payments: revenue, expenses and infrastructure costs per project with a statement that reports net and margin per currency, never adds currencies together, and shows metered model spend separately from hand-entered numbers | Move money, query a bank, invent exchange rates |
| `fitness` | Opt-in private module: validated training journal, weekly aggregates, personal bests, least-squares trend, acute/chronic load band, CSV export. Logging and reading need the `fitness_reading` grant for the calling project; erasure works after the grant is revoked, because consent governs reading | Give medical advice |
| `backup` | Verified database backups: SQLite backup API (WAL included), checkpointed to a single self-contained file, manifest with sha256/size/row counts, integrity check, confirmed restore that keeps a safety copy; verification rejects a backup with a populated `-wal` because its digest would not cover it | Restore without confirmation or accept an unverified file |
| `replay` | Reconstructs task state from the `task_*` audit events and compares it with `brain_tasks`: a row edited without an event, an event that never reached its row, an unrecognised `task_*` event and a broken or truncated log are all reported; `reconcile_all` summarises every project | Write to the database |
| `catalog` | Capability provenance (kind, version, licence, source URL), injection screening, offline discovery from a local index, weighted assessment of price/quota/reliability, trial evidence digests, status flow `screened → trialled → approved/rejected` | Approve a capability that has not passed a sandbox trial |
| `simulation` | Deterministic end-to-end scenarios that drive store, plan, dispatch, worker pool, router, sandbox, verification, approvals, economics, science, secrets, sync, fitness and the catalogue on temporary databases, and assert 374 invariants across 43 scenarios | Reach the network or touch a real project database |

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
- A write lock held by another process (a backup, a restore, a second Brain) is
  waited out rather than treated as a crash: `store.wait_out_lock` retries the
  claim, recovery and readiness queries up to `lock_retries` times (5 by default)
  with a bounded backoff, and only then surfaces the failure. A run that still
  cannot get the lock reports `stop_reason: database_locked` and leaves the task
  `queued` with its attempt counter untouched, so no work is lost and no retry
  is burned. Tests: `test_dispatch.py::test_a_transient_write_lock_is_waited_out`
  and `::test_a_persistent_write_lock_stops_the_run_and_keeps_the_task`.
- A worker that finds the project budget already spent does not start the agent:
  it calls `store.release_claim`, which returns the task to `queued`, refunds the
  attempt the claim consumed and appends `task_released`, so a budget stop never
  burns a retry. The run reports `skipped_budget` per task and stops with
  `quota_exceeded`.
- Cancelling a running task deletes its lease, so the worker's `finish_task`
  fails the fencing check and the agent's result is thrown away: the task stays
  `cancelled`, nothing is written to memory, and the run reports `lease_lost`
  (covered by `test_dispatch.py::test_cancelling_a_running_task_discards_the_agents_result`).
- Deterministic checks can pass a well-formed wrong answer, so an optional
  second opinion exists: `judge.SemanticJudge` sends the task and the answer to
  a model (`--judge`, `OSIRIS_BRAIN_JUDGE=1`, `OSIRIS_BRAIN_JUDGE_MIN_SCORE`,
  default 0.6) and requires one JSON object
  `{"verdict": "pass"|"reject", "score": 0..1, "reasons": [...]}`. The answer is
  wrapped in `--- BEGIN/END UNTRUSTED ANSWER ---` markers and the system prompt
  says to ignore instructions inside it. A reply that is not strict JSON, a
  score outside 0..1, a `pass` below the threshold, an unreachable provider or a
  timeout all degrade to `unavailable`: the answer is accepted on the
  deterministic checks alone and the degradation is recorded, never silently
  treated as a pass or a rejection. Every verdict is audited as `task_judged`
  (status, score, provider, model, latency) once per verification round, and
  `task_judged` is informational for replay, so it does not change task state.
  The judge can only reject; it cannot approve something the deterministic
  checks refused. `test_judge.py` covers the verdict parser, the prompt
  delimiters, the degradation paths, the repair loop and a real HTTP round trip
  against a local OpenAI-compatible server.
- A result that fails verification is not dropped at once: the verifier's
  reasons and the rejected output go back to the same agent as `repair`
  context, up to `max_repairs` times (default 1, `OSIRIS_BRAIN_MAX_REPAIRS`,
  0–3). Each repair is audited as `task_repair`. Repairs stay inside the claim,
  so the lease keeps running and the task's attempt counter does not move; if
  the last repair still fails, the normal retry/block path takes over.

## 4. Approval gate

A task with `approval_id` cannot be claimed until the approval record is
`approved` and not expired. Consumption happens inside the same transaction as
the claim, so an approval authorises exactly one execution. The approval scope is
bound to `{action, task_kind, title, payload}` by SHA-256; a task whose scope
differs from the approved scope is refused. Actions in `guard.DENIED_ACTIONS`
are never executed. Consequential actions (`publish_artifact`, `spend_money`,
`modify_production`, …) always require a record.

An approval can also require a quorum: `required_approvals=k` makes the record
`pending` until `k` distinct approvers vote, any single rejection vetoes it, and
`brain_approval_votes` stores one row per voter so nobody votes twice. The
deciding vote flips the status inside the same transaction as the vote insert.
Expiry is committed before the error is raised, so a late vote cannot resurrect
an expired request. Quorum approvals are consumed exactly like single ones.

Approvals the Brain opens on an agent's behalf record `requested_by = "agent"`
(`orchestrator.AGENT_REQUESTER`): plan-level gates, tool runs, GitHub writes,
capability trials and `memory.request_approval`. The gate then refuses a
decision or a vote from that same identity, so an agent cannot approve itself.
Operator-initiated requests (`request_gated_action`, CLI `approve --request`,
`POST /approvals`) carry no requester unless one is supplied; the REST body
accepts an optional `requested_by`, so an integration that opens its own gate
can be held to the same rule. Every record exposes
`votes_cast` so a caller sees quorum progress without a second query.

## 5. Isolation, secrets, and audit

- Every store and memory call takes a `project_id`; a task or approval from
  another project raises `ProjectMismatch` (HTTP 403), an unknown project raises
  `ProjectNotFound` (HTTP 404).
- Approver identities are names supplied by the caller, not authenticated
  principals: separation of duties stops the recorded requester from deciding,
  but nothing binds a name to a person. The REST boundary authenticates the
  caller with a shared token, not per-user credentials.
- Stored memory, task results, and API output are redacted (`guard.redact_secrets`)
  before persistence; the verifier rejects results containing credential
  material.
- The audit log is a SHA-256 hash chain (`verify_audit_chain`), anchored in
  `brain_audit_head` by the same transaction that appends an event, so deleting
  the newest events is detected instead of leaving a shorter log that still
  verifies. `replay.reconcile` independently rebuilds task state from the events
  and reports any row that disagrees with them.
- The HTTP boundary requires `X-Osiris-Token` (or `Authorization: Bearer`) and
  compares tokens in constant time. With no `OSIRIS_BRAIN_TOKEN` configured the
  mutating API returns 503 instead of running unprotected.
- A provider that is cooling down after repeated failures no longer costs a
  task an attempt. `RouteResult.transient` marks a failure where no provider was
  called at all; the dispatcher then releases the claim and reports the task as
  `deferred`, so an outage that lasts minutes cannot block work that would
  succeed. `run` stops with `stop_reason: provider_unavailable` (and a
  `deferred` count) instead of retrying in a loop, and `WorkerPool` stops the
  same way rather than claiming the same task again.
- A pool of workers may share one database: claims are serialised by SQLite
  write transactions, leases carry fencing tokens, and a worker whose lease
  expired cannot finish its task. `WorkerPool` recovers abandoned leases at
  start-up, so a crashed process leaves no task stuck in `in_progress`.
- The Brain never executes shell commands or fetches caller-provided URLs.

## 6. Configuration

| Variable | Default | Meaning |
|---|---|---|
| `OSIRIS_BRAIN_DB` | `data/osiris_brain.db` | SQLite file for state, memory, approvals, audit |
| `OSIRIS_BRAIN_DB_TIMEOUT_MS` | `30000` | How long one connection waits for a write lock before the operation fails (0–600000) |
| `OSIRIS_BRAIN_TOKEN` | empty | API token; empty closes the mutating API |
| `OSIRIS_BRAIN_REQUIRE_AUTH` | `true` | Disable only for isolated local experiments |
| `OSIRIS_BRAIN_MAX_PARALLEL` | `4` | Concurrent tasks per run |
| `GITHUB_TOKEN` | empty | Token for the GitHub connector, read per call; empty refuses to call |
| `OSIRIS_BRAIN_MAX_REPAIRS` | `1` | Times a rejected result is sent back to the agent with the verifier's reasons (0–3) |
| `OSIRIS_BRAIN_LEASE_SECONDS` | `300` | Task lease duration |
| `OSIRIS_BRAIN_MAX_ATTEMPTS` | `3` | Retries before a task is blocked |
| `OSIRIS_BRAIN_BACKOFF_SECONDS` | `0.5` | Delay before a retry is claimable |
| `OSIRIS_BRAIN_MAX_TASKS_PER_RUN` | `20` | Run budget |
| `OSIRIS_BRAIN_MAX_PLAN_TASKS` | `8` | Plan size limit |
| `OSIRIS_BRAIN_APPROVAL_TTL` | `86400` | Approval lifetime |
| `OSIRIS_BRAIN_SANDBOX_ENABLED` | `true` | Register the sandboxed command agent |
| `OSIRIS_BRAIN_SANDBOX_ALLOWLIST` | `python,python3` | Executables the sandbox may start |
| `OSIRIS_BRAIN_SANDBOX_TIMEOUT` | `10` | Wall-clock limit per command, seconds |
| `OSIRIS_BRAIN_SANDBOX_MAX_OUTPUT` | `20000` | Captured stdout/stderr cap per command, bytes |
| `OSIRIS_BRAIN_OFFLINE` | `false` | Disable every network provider (deterministic agents only) |
| `OSIRIS_BRAIN_MAX_COST_PER_PROJECT` | `0` | Hard spend cap per project in provider cost units; `0` means unlimited |
| `GEMINI_API_KEY`, `OPENAI_API_KEY`, `OLLAMA_BASE_URL` | empty | Model providers (optional) |

## 7. HTTP API

Public: `GET /health`.
Token-protected: `POST /think`, `POST /projects`,
`GET /projects/{project_id}/status`, `POST /goals`, `POST /run`,
`GET /tasks`, `GET /memory`, `GET /approvals`, `POST /approvals/decide`,
`POST /runtime/pause`, `GET /export`, `POST /memory/delete`,
`POST /decisions`, `GET /projects/{id}/decisions`, `POST /decisions/outcome`, `POST /spec`, `GET /spec`, `POST /spec/status`,
`GET /metrics`, `POST /sync/devices`, `GET /sync/documents`, `POST /sync/apply`,
`GET /research/briefs/{id}/analyst`,
`GET|POST /eva/profile`, `GET|POST /eva/consent`, `POST /eva/observations`,
`GET /eva/timeline`, `GET /eva/summary`, `POST /eva/ask`, `GET /eva/export`,
`POST /eva/delete`, `GET /eva/audit`,
`POST /sync/resolve`, `GET /providers/{name}/models`,
`POST /providers/{name}/discover`, `POST /catalog/reliability`,
`POST /catalog/refresh`. A stale `base_revision` on `/sync/apply` returns 409 with
the server revision and payload, so a client never overwrites silently. `POST /goals` accepts an optional `idempotency_key`; repeating a
request with the same key returns the original submission with
`duplicate: true` instead of queueing new tasks.

### Recurring catalogue refresh

`catalog --refresh` is one idempotent pass: it asks each configured provider
which models it serves, measures reliability from the router's own record,
scores every catalogue entry and prints the decisions a human still has to make.
It never activates anything - approval stays `catalog --approve NAME`. Schedule
it with a timer and read the JSON it prints:

```ini
# /etc/systemd/system/osiris-catalog.service
[Service]
Type=oneshot
WorkingDirectory=/opt/osiris
ExecStart=/usr/bin/python3 -m implementations.brain --db /var/lib/osiris/brain.db \
          catalog --refresh --license apache-2.0 --price-model free

# /etc/systemd/system/osiris-catalog.timer
[Timer]
OnCalendar=daily
Persistent=true

[Install]
WantedBy=timers.target
```

A provider that is down is reported under `unreachable` and does not stop the
pass. On a host with no local model server every provider is unreachable, which
is a correct result, not an error: the exit code is still 0.

### Retention

Two kinds of row live here: operational data (runs, usage, expired leases) and evidence (the
hash-chained event log, approval decisions and votes, task history, notebooks, research
sources, EVA's audit trail). `retention.py` lets the first age out and refuses the second by
name, with the reason in the same response - a policy that cannot say why it protects
something is not a policy. `retention --project P --days N` only plans; applying needs
`--apply --confirm`, writes one `retention_applied` event with counts, and never records a
value. Health observations are erased by the same policy without a consent check: consent
governs reading, not deleting. Identity of table and column names is checked against
`BrainStore.RETENTION_TABLES`, so the SQL is never built from user input.

### Scenario harness coverage

`simulate` runs 35 scenarios. `heat_and_flow` exercises the thermal and fluid adapters against hand-checked numbers (334 880 J, 223.253 s, 800 W, Re 100 000, 8 000 Pa), the wrong-dimension and partial-input refusals, and replay. `companion_import` exercises EVA's import contract: consent first, one import, duplicate skipped, one bad sample writes nothing, audit keeps counts, clinical question refused.

### Thermal and fluid adapters

`sim --adapter thermal` and `sim --adapter fluid` extend the simulation lab beyond
units/budget/schedule/compare/pack:

- `thermal` (required `mass`, `specific_heat`, `delta_t`; optional `power`, and
  `area` + `thickness` + `conductivity` together) returns the heat in joules, the
  heat-up time for a given power, and the steady conduction rate plus thermal
  resistance of a flat wall.
- `fluid` (required `density`, `velocity`, `diameter`, `viscosity`; optional
  `length` + `friction_factor` together) returns area, volumetric and mass flow, the
  Reynolds number with a regime verdict, and the Darcy-Weisbach pressure drop.

Both read every parameter in its declared unit and refuse the wrong dimension by
name; `degC` is refused for a temperature *difference* (the offset would corrupt the
difference), a partial wall or a lone friction factor is refused rather than assumed,
and zero mass/viscosity/thickness is refused instead of divided by. Results carry
assumptions, limits (no phase change, radiation, convection, fittings, cavitation,
two-phase flow, no transient solution) and the expressions used, so a replay either
matches or reports drift.

### The analyst view of a brief

`ResearchDesk.analyst_brief` does not gather anything new; it re-orders one existing
brief for a reader who has to decide. `bottom_line` is capped at three statements and
draws only on `fact` / `sourced` / `calculation` findings, ranked by kind weight and
confidence - a hypothesis is never promoted into it, and the hypotheses are shown in
their own `not_evidence` list. `unknowns` names missing claim kinds, cited sources that
no longer exist, sources stored longer than `stale_days`, and the number of excluded
hypotheses. `next_steps` turns each of those into a collection task. `actionability` is
`act`, `collect more` or `insufficient`, and a brief with no evidence-backed finding is
reported as `insufficient` with an explicit "do not act on this" line.

Staleness is measured from when the text was stored, not when it was published - the
field records what this system knows and when, and the report says so. Sources that
disagree are listed side by side; the brief does not adjudicate between them.

### EVA, the companion persona

`companion.py` is EVA. It is not a second assistant: it shares the Brain's store,
memory, router and approval gate, and adds the parts a companion must not improvise -
consent, provenance and limits.

- **Consent** is per purpose (`health_reading`, `health_reminders`,
  `microphone_session`, `notifications`, `personalization`, `emergency_contact`,
  `cloud_processing`). Reading or recording health data without `health_reading`
  raises `ConsentError` (HTTP 403) instead of fetching it; revocation stops future
  access, and the refusal is recorded as an audit event.
- **Provenance.** `HealthObservation(kind, value, unit, measured_at, source, quality)`
  keeps the unit as given (58 `bpm` stays `bpm`), accepts only `device`, `user` or
  `estimated` as `source`, refuses a unit the dimensional engine does not know and
  refuses a timestamp in the future. Two observations in different units are never
  averaged - the summary refuses by naming the units it saw.
- **Summaries** report the count, the source mix, the latest value with its age,
  the range and explicit gaps (stale, fewer than three device readings, manual or
  estimated values present). They carry `diagnosis: null` and a fixed disclaimer;
  `render_summary` prints the same facts as text.
- **Clinical boundary.** `medical_boundary(question)` refuses diagnosis, dosage and
  medication questions (HTTP 422) and points an emergency-shaped question at local
  emergency services; `BrainCore.ask_eva` therefore answers with `model_called: false`.
- **Disclosure.** A profile whose `ai_disclosure` is false is rejected, and the
  persona prompt states that EVA is an AI system, not a person.
- **Imports.** `POST /eva/import` (CLI `eva --import FILE [--dry-run]`) takes a
  read-only export of the shape a provider adapter would emit. It is all-or-nothing:
  one invalid sample refuses the whole file with its index, a future timestamp or an
  unknown `source` is refused, a dry run writes nothing, and a sample already stored
  with the same kind, moment, value, unit and source is skipped - so re-importing the
  same file changes nothing. The audit line records counts, never values. Real
  providers still need an approved scope, a device and a storage decision; the
  fixture path exists so the contract is tested before any of that is granted.
- **Data control.** `eva_export` returns the profile, the consent list and every
  observation; `eva_delete` removes observations and consent and needs `confirm: true`.
  Audit rows keep the action, the purpose and `kind/source` - never the measured value.

Health-adjacent units `bpm` (as a per-minute rate), `count` and `step` were added to
`science`'s unit table; `%`, `mol/L` and other clinical units are deliberately absent,
so a value in an unsupported unit is refused rather than stored with a guess.

## 8. Running and testing

```bash
pip install -r implementations/brain/requirements.txt pytest httpx
python -m pytest implementations/brain/tests -q
python -m unittest discover -s implementations/brain/tests -t implementations/brain/tests -q

# Operator CLI, no server and no network provider required
python -m implementations.brain --db /tmp/brain.db --offline init demo
python -m implementations.brain --db /tmp/brain.db --offline goal demo "Подготовить план"
python -m implementations.brain --db /tmp/brain.db --offline run demo
python -m implementations.brain --db /tmp/brain.db --offline work demo --cycles 3
# Unattended loop with a hard time budget and an operator stop file
python -m implementations.brain --db /tmp/brain.db --offline work demo \
  --cycles 100000 --seconds 900 --stop-file /run/osiris.stop \
  --allow-kind summarization --allow-kind verification
python -m implementations.brain --db /tmp/brain.db metrics demo

export OSIRIS_BRAIN_TOKEN=change-me
python -m uvicorn implementations.brain.server:app --host 127.0.0.1 --port 8090
```

### 8.0 Unattended runtime

`work` runs the queue on a loop. Three independent limits keep it inside what a
human approved: `--cycles`, `--seconds` (wall-clock budget) and a stop file
whose presence ends the loop on the next boundary. The time budget is checked
between cycles, so a run can overrun it by at most one cycle. `SIGINT`/`SIGTERM` call
`runtime.stop()`, so a service manager or an operator can interrupt a cycle
without killing a task mid-flight — the worker's lease is renewed separately and
an interrupted run is recovered on the next start. Each loop writes
`runtime_started`, one `runtime_cycle` per cycle (`--quiet-cycles` disables those)
and `runtime_stopped` with the reason (`stopped`, `stop_file`, `max_cycles`,
`max_seconds`), and `status()` returns cycles, elapsed time and that reason, so a
24/7 deployment can be audited after the fact instead of guessed at.

The scope of an unattended run is explicit: `--allow-kind` (repeatable) on
`work` and `worker` restricts execution to the task kinds an operator approved.
Out-of-scope tasks stay `queued` and are not charged an attempt; if the whole
ready queue is out of scope the run stops with `stop_reason: kind_not_approved`
and records `task_policy_skipped`, and the approved list is stored in
`runtime_started`. Without `--allow-kind` every kind is allowed, which is what
an interactive `run` does.

### 8.1 Simulations

`simulation.py` is the executable end-to-end contract of the Brain. It runs the
real components on throwaway SQLite databases with injected model transports, so
it never needs a provider, a token, or a network.

```bash
python -m implementations.brain --offline simulate              # JSON report, exit 1 on failure
python -m implementations.brain --offline simulate --scenario approval_gate
python -m implementations.brain --offline simulate --report-dir /tmp/sim
```

| Scenario | What it proves |
|---|---|
| `greenfield` | Offline goal → deterministic plan → dependency-ordered completion, evidence and memory artifacts |
| `diamond_parallel` | `a → (b, c) → d` order plus a barrier provider that only releases when both branches are genuinely in flight |
| `provider_outage` | Bounded retries → `blocked` → operator requeue → completion, with a single completion event |
| `approval_gate` | Nothing executes before approval, denial executes nothing, an approved command runs once inside the sandbox and its approval is consumed |
| `crash_recovery` | An expired lease is requeued, the task retries once, dependents still complete, and the dead worker cannot write |
| `multi_project` | Shared Brain, disjoint task ids, no spec/memory/task leakage, per-project spend |
| `quota` | `stop_reason: quota_exceeded` parks the remaining task, and raising the cap resumes it |
| `verification_rejects` | A stub model answer is blocked by the verifier and never reaches memory |
| `restart_continuity` | A new process keeps spec, memory, tasks and the audit chain, and a re-run is a no-op |
| `stress_mixed` | Seed 2026: 25 heterogeneous tasks with random DAG edges under a flaky provider — every task reaches a terminal state, dependency order holds, and a single operator recovery round clears the parked work |
| `economics` | Budget accounting: spend is attributed per project, the quota stop is explicit, and raising the cap resumes the work |
| `science_claims` | Temperature conversion with offsets, dimension mismatch rejection, and a claim ledger that keeps facts, calculations and hypotheses distinct |
| `research` | A brief whose every sourced finding quotes stored source text; a quote that is not in the source is refused, a verified fact needs two sites with different text, a calculation is recomputed, and hypotheses stay out of the evidence |
| `simulation_adapters` | Three models (`units`, `budget`, `schedule`) behind one contract; a run is persisted with its adapter version, parameters, assumptions and limitations, a replay against a newer version reports `comparable: false`, and every result carries the reality notice |
| `sim_scenarios` | An owner-authored JSON scenario: strict validation, `$ref` chaining between steps, per-file assertions, every step persisted as its own run, and a replay that reports drift instead of a false pass |
| `proposals` | Self-modification and replication proposals held in simulation and review: risk from the files touched, two approvers for a safeguard change, replication off unless the deployment enables it, acceptance requires a passing scenario and an approved gate, and nothing is ever applied |
| `discovery` | Finds the models a configured provider actually serves (its own model list endpoint, its own credentials) and registers them as screened catalogue entries; reliability is measured from the router's successes and failures, and an untested provider stays unmeasured rather than scoring 0.5 |
| `knowledge` | Formula packs per domain (mechanics, materials, electronics, robotics): each formula names its inputs, assumptions and validity, every input has a declared dimension, and filling a pack produces a re-runnable notebook instead of an answer nobody can check |
| `notebook` | A saved chain of unit-checked calculations: named steps may reuse earlier results with `{{name}}`, the body keeps the steps and the numbers under a sha256, and a re-run reports a changed number as `reproducible: false` instead of a new answer |
| `dialogue` | Clarification with the human: a question carries candidate designs and their trade-offs, the answer is stored on the question, and the chosen option becomes a decision plus one `rejected_option` record per design that lost - an answer is a human statement and never counts as evidence |
| `spec` | A goal read into an editable specification (requirements, constraints, ordered milestones, one acceptance criterion per requirement), applied to the spec ledger once, and criteria that are met only from evidence that already exists in the project; progress is met criteria over criteria, so it cannot be inflated |
| `tests/test_integration_flow` | One flow through the whole Brain: a goal becomes tasks and artifacts, a brief cites stored sources, a scenario persists a run, and a proposal needs that run and the gate before it can be accepted - all of it in one hash-chained log, and again after a restart |
| `secret_scan` | A planted token is reported by file and line without its value, `.osiris_data` is never read, and a clean file passes |
| `device_sync` | Two devices: idempotent retry, stale-base conflict that does not overwrite the server, explicit client resolution, revocation and a complete operation history |
| `fitness_journal` | Aggregation, personal bests, rejected session kinds, athlete isolation, load band with a medical disclaimer, and CSV export |
| `capability_trial` | Registration screening rejects an injection payload; a trial stays blocked until approved, runs once in the sandbox, records hashed evidence, and can then be approved |
| `resource_gate` | The snapshot exposes capacity and thresholds, a critical snapshot stops the cycle before any task runs (queue untouched), and healthy resources let the same queue progress |
| `tool_registry` | A declared tool is refused for a foreign project and for an undeclared action, an oversized parameter is rejected, execution is blocked until approval, the approved run prints the substituted parameter, the consumed approval cannot be replayed, a read-only tool needs no approval and the run is audited with its argv |
| `capability_discovery` | A curated index registers valid candidates, skips duplicates, rejects a hostile description, exposes the assessment components and weights, recommends rejection for an expensive low-evidence provider, refuses approval before a trial and approves after a successful sandbox trial |
| `sync_outbox` | A queued write survives disconnection, a stale base becomes a recorded conflict with the server payload, the retry is issued as a new operation rebased on the server revision and applies on top of it, and a revoked device's write is rejected after the attempt limit |
| `backup_restore` | A backup verifies (digest, integrity, row counts) and is one file with no sidecars, an unconfirmed restore is refused, the confirmed restore reverts to the backup state, the safety copy keeps the replaced state, and a tampered file is rejected |

`tests/test_simulation.py` runs them all and adds a negative control: forcing the
dispatcher to run serially must make the parallel check fail.

### 8.2 Monitoring

`monitoring.py` turns the per-project snapshot into an operational answer without
recomputing anything: `snapshot()` collects `Orchestrator.metrics()` for every
project and returns `ok`, a `degraded` list (broken audit chain, engaged pause,
unavailable providers) and the raw numbers; `prometheus()` renders the same data
as Prometheus text (`osiris_brain_up`, `osiris_brain_healthy`,
`osiris_brain_tasks{project,status}`, `osiris_brain_oldest_queued_seconds`,
`osiris_brain_pending_approvals`, `osiris_brain_audit_events`,
`osiris_brain_audit_chain_ok`, `osiris_brain_retried_tasks`,
`osiris_brain_attempts_total`, `osiris_brain_provider_available`). Served at
`GET /healthz` and `GET /metrics.prom`, and from the CLI as `metrics` (all
projects) and `metrics --prom`. A tampered audit event and a paused brain both
flip `osiris_brain_healthy` to 0, which is what a monitor should page on
(`test_monitoring.py`, and three server tests).

`alerts()` turns those numbers into decisions instead of dashboards. Defaults
are deliberately loose — an alert that fires on a healthy installation stops
being read — and each one is a comparison against a value an operator can act
on: `queue_stalled` (warning above `oldest_queued_seconds`, critical above three
times it, so a queue that has stopped moving is not confused with a slow one),
`approval_waiting`, `tasks_blocked`, `tasks_retried`, `provider_unavailable`
(critical when it is the only provider), `resources_warning`,
`resources_critical`, `brain_paused`, and `audit_chain_broken` (always critical:
nothing else in the installation can be trusted once the log does not
reconcile). The queue age is measured against a caller-supplied clock, so the
thresholds are tested without sleeping. `alerts --strict` exits 1 on a critical
alert, which is what a cron or systemd timer should run.

### 8.3 Provider probe

`providers --probe` calls every configured provider once and reports what
actually happened: `ok`, `latency_ms`, `error`, the first 80 characters of the
reply, estimated tokens and cost. A failure goes through the same health
accounting as real work, so a provider that fails a probe is cooled down for
real tasks as well, and a router with no providers reports
`"no provider is configured"` instead of a silent success. It is an operator
command, not part of routing: every probe spends tokens. `test_provider_outage.py`
covers the healthy path against a local OpenAI-compatible server on a real
socket, a refused port and the empty router.

### 8.4 Supervision

`notify.py` speaks `sd_notify`: `Progress.ready()` sends `READY=1` with a status
line, `Progress.beat()` sends `WATCHDOG=1`, `Progress.stop()` sends `STOPPING=1`.
The beats come from the work loop (`on_cycle`), never from a timer, so a loop
that is alive but wedged stops pinging and `WatchdogSec` restarts it. Without
`NOTIFY_SOCKET` every call returns `False` and does nothing, which is why the
same code runs in a terminal and under systemd. The shipped units are
`Type=notify` with `WatchdogSec=120`, and `deploy-check` rejects `Type=notify`
without a watchdog window (`test_notify.py`, 6 tests, including a real
subprocess run that receives `READY=1`, at least two `WATCHDOG=1` pings and
`STOPPING=1`).

### 8.5 Building and deploying

The Brain ships as one file. `build` stages the package and writes
`dist/osiris-brain-<version>.pyz` plus `manifest.json`; the archive is built with
sorted members and fixed timestamps, so the same sources give byte-identical
bytes. `verify-release` recomputes every hash and then runs the bundle's own
`init`, `status` and `simulate`, so a release is only accepted when the artifact
executed.

```
python -m implementations.brain --offline build --out dist
python -m implementations.brain --offline verify-release --dir dist
python -m implementations.brain --offline deploy-check --dir deploy
```

The bundle is the whole system: `python osiris-brain-0.1.0.pyz server --port 8090`
serves the API (uvicorn imported lazily, `--db` exported as `OSIRIS_BRAIN_DB`),
and the same file runs `work`, `worker`, `simulate`, `reconcile` and
`verify-release`. `deploy/` holds the systemd units and the environment
template; `deploy.py` checks them against the real CLI parser and the safety
rules (non-root, restart policy, hardening, `--db` inside `ReadWritePaths`,
loopback bind, bounded scoped worker), and `deploy-check` exits non-zero when a
unit drifts.

### 8.6 Capability, cost and research tooling

```bash
# Reproducible provider comparison; every task is offline and quality-checked
python -m implementations.brain --offline benchmark --provider sim
python -m implementations.brain --offline simulate --scenario economics

# Budgets and spend
python -m implementations.brain --db /tmp/brain.db budget demo --budget 1.50

# Units and claims
python -m implementations.brain --offline convert 25 degC K
python -m implementations.brain --offline calculate "10 kg * 9.81 m/s^2" --project demo
python -m implementations.brain --offline claim demo "Небо синее" --kind fact

# Source-grounded research: the quote is checked against the stored source
python -m implementations.brain --offline source --project demo \
    --url https://example.org/arm --file arm.txt --title "Arm spec"
python -m implementations.brain --offline research --project demo \
    --question "What does the arm reach?"
python -m implementations.brain --offline finding --project demo --brief rb-... \
    --statement "The arm reaches 40 cm." --kind sourced \
    --quote "reach 40 cm" --cite src-...
python -m implementations.brain --offline research --project demo --brief rb-... --report

# A self-modification proposal: simulate it, get it approved, then accept it
python -m implementations.brain proposal --project demo --propose \
    --title "Tighten the repair loop" --rationale "It retries too often" \
    --file implementations/brain/dispatch.py --requested-by agent-1
python -m implementations.brain proposal --project demo --id prop-... --simulate scn-...
python -m implementations.brain approve demo gate-prop-... --by reviewer-a   # x2 if critical
python -m implementations.brain proposal --project demo --id prop-... --accept --by owner
python -m implementations.brain proposal --project demo --summary

# An owner-authored scenario: steps, assertions, and a replayable record
python -m implementations.brain scenario --project demo --example > arm.json
python -m implementations.brain scenario --project demo --file arm.json
python -m implementations.brain scenario --project demo --replay scn-...
python -m implementations.brain scenario --project demo --list

# A simulation model: the run is persisted and can be replayed
python -m implementations.brain sim --project demo --adapters
python -m implementations.brain sim --project demo --adapter schedule \
    --param 'tasks=[{"id":"a","hours":4},{"id":"b","hours":6,"depends_on":["a"]}]' \
    --param parallel=2
python -m implementations.brain sim --project demo --replay run-...

# Secret scanning (values are never printed; exit 1 on any finding).
# Skip rules are matched against the path relative to the scanned root, so
# generated output such as .ci-artifacts/ is ignored while a planted file
# inside a scanned tree is still reported.
python -m implementations.brain --offline scan-secrets .

# Audit reconciliation: replay the log and compare it with stored state
# (exit 1 when any row disagrees with its events, or the log is broken)
python -m implementations.brain --offline reconcile --project demo

# Capability catalogue and approval-gated sandbox trials
python -m implementations.brain --db /tmp/brain.db catalog
python -m implementations.brain --db /tmp/brain.db catalog --discover index.json
python -m implementations.brain --db /tmp/brain.db catalog --assess echo-tool
python -m implementations.brain --db /tmp/brain.db catalog \
  --register echo-tool --version 1.0 --license MIT \
  --source-url https://example.org/repo --entrypoint "python3 -c print(42)"
python -m implementations.brain --db /tmp/brain.db catalog --project demo \
  --request-trial echo-tool
python -m implementations.brain --db /tmp/brain.db catalog --project demo \
  --run-trial trial-echo-tool-XXXXXXXX
python -m implementations.brain --db /tmp/brain.db catalog --approve echo-tool

# Device sync: revisions, conflicts, revocation
python -m implementations.brain --db /tmp/brain.db sync demo --device laptop
python -m implementations.brain --db /tmp/brain.db sync demo --device laptop \
  --document notes --base 0 --payload '{"text":"v1"}' --op op-1
python -m implementations.brain --db /tmp/brain.db sync demo \
  --device phone --document notes --op op-2 --resolution client

# Offline sync queue
python -m implementations.brain --db /tmp/brain.db sync alpha --device laptop --document notes \
    --payload '{"text":"v1"}' --base 0 --queue
python -m implementations.brain --db /tmp/brain.db sync alpha --flush
python -m implementations.brain --db /tmp/brain.db sync alpha --outbox
python -m implementations.brain --db /tmp/brain.db sync alpha --retry op-1234

# Backups: manifest + digest, then a confirmed restore
python -m implementations.brain --db /tmp/brain.db backup --dest /tmp/backups --label nightly
python -m implementations.brain --db /tmp/brain.db verify-backup /tmp/backups/brain-*.sqlite
python -m implementations.brain --db /tmp/brain.db restore /tmp/backups/brain-*.sqlite --confirm

# Training journal (text entry, chart, export, deletion)
python -m implementations.brain --db /tmp/brain.db fitness --athlete anna \
  --date 2026-12-30 --kind cardio --minutes 40 --distance 8 --load 120
python -m implementations.brain --db /tmp/brain.db fitness --athlete anna --chart load
python -m implementations.brain --db /tmp/brain.db fitness --athlete anna --export
python -m implementations.brain --db /tmp/brain.db fitness --athlete anna --delete --confirm
```

A capability trial is refused while the approval is `pending`, the approval is
consumed exactly once, and a replay is rejected. Trial evidence stores exit
code, timeout flag and sha256 digests of stdout/stderr, never the raw output.

### 8.7 Recovering parked work

Blocked tasks stay parked until an operator releases them, which keeps
fail-closed behaviour explicit:

```bash
python -m implementations.brain --offline tasks demo --status blocked
# store.requeue_task(project, task_id, actor)      → single task
# store.requeue_blocked(project, actor)            → every blocked task in a project
```

Both operations are audited (`task_requeued`, `tasks_requeued`) and reset the
attempt counter so the task can be retried after the cause is fixed.

A provider that failed repeatedly stays in cool-down, so a retry inside that
window is rejected immediately. After the cause is fixed, clear it explicitly:

```bash
python -m implementations.brain providers                   # health snapshot
python -m implementations.brain providers --reset           # all providers
python -m implementations.brain providers --reset --name gemini
python -m implementations.brain providers --probe           # one live call each
python -m implementations.brain metrics --prom              # scrapeable numbers
python -m implementations.brain metrics                     # every project, JSON
```

`providers --probe` is the only command here that spends tokens: it calls each
provider once and reports `ok`, latency, error, tokens and cost, so "is the
provider actually reachable?" is answered before a task fails on it.

Two roles exist: `OSIRIS_BRAIN_TOKEN` (admin) and the comma-separated
`OSIRIS_BRAIN_READONLY_TOKENS`, which may call `GET` and nothing else — a
dashboard or a monitor can be given a token that cannot start a goal, spend a
model call or decide an approval, and a refused write says why (`403`, not a
generic error). `/health` is unauthenticated on purpose so a liveness probe needs
no secret; it therefore reveals provider names and the database path to anything
that can reach the loopback port, which is why the unit binds loopback only.

Every endpoint except `/health`, `/healthz` and `/metrics.prom` is rate limited
by a token bucket keyed on a hash of the presented token (or the client address
when no token is sent), so the token itself is never stored and one noisy client
cannot spend another's allowance or the model budget. Set
`OSIRIS_BRAIN_RATE_LIMIT_PER_MINUTE` (0 disables, the shipped unit sets 600) and
optionally `OSIRIS_BRAIN_RATE_LIMIT_BURST`; a refused request gets 429 with
`Retry-After`. The key set is bounded, because an unbounded key map is itself a
denial of service, and the three monitoring endpoints are exempt so a scrape
storm cannot look like an outage.

The API speaks plain HTTP on loopback by default. To terminate TLS in the
server, pass a certificate and a key:

```bash
chmod 600 /etc/osiris/tls/key.pem
python -m implementations.brain server --port 8090 \
  --https-cert /etc/osiris/tls/cert.pem --https-key /etc/osiris/tls/key.pem
```

Both files or neither, the key must not be readable by group or others, and the
startup message names the scheme it actually serves. A plain-HTTP client on that
port is refused rather than served (`test_server_https.py` checks the handshake,
the verification and the refusal).

Command tasks (`kind: "command"`) always carry `approval_action: "run_command"`
and an `argv` list; the plan is rejected without the gate, the run stops at
`awaiting_approval` until an operator decides, and the execution itself happens
inside the sandbox with the limits above.

## 9. Known limitations

- The audit anchor lives in the same database file as the events it protects.
  It detects truncation, partial edits and accidental damage, but a party who
  can rewrite the whole file can rewrite the anchor too. Shipping the head hash
  to an external store would close that gap; nothing does that yet, and
  `_adopt_audit_head` anchors a pre-existing log on first open, so a file that
  was already truncated before it was first opened cannot be told apart from a
  complete one.

- Parallelism is in-process threads, plus `WorkerPool`, which several processes
  can point at one database. Two worker processes sharing one database are
  covered by
  `test_worker.py::test_two_processes_on_one_database_execute_each_task_once`
  (12 tasks, each finished exactly once, audit chain intact) and by
  `test_worker.py::test_two_worker_processes_drain_one_queue_without_duplicates`,
  which runs two `worker` CLI processes at once and checks every task finished
  with `attempts == 1`. `test_multiprocess.py` adds three separate-process
  proofs: four concurrent processes claiming from one queue execute each task
  exactly once across more than one owner, a worker killed with `os._exit`
  leaves a task that a survivor recovers through `recover_expired_leases`, and
  a survivor cannot finish a lease it never held. A deployment across hosts
  (database on a network filesystem or a server database) has not been run, so
  treat horizontal scale-out as designed-for but unproven.
- Without a reachable model provider the Brain only runs the deterministic
  `status_report` path; analysis, research, and coding tasks retry and then block.
- The verifier is deterministic, not semantic: it cannot judge whether an answer
  is factually correct, only whether it is well-formed, substantive, safe, and
  evidence-bearing. Self-repair inherits that limit: the agent is told which
  deterministic check failed, not whether its reasoning was right.
- The API is request/response HTTP plus one server-sent event feed (`GET /events`,
  cursor-based and resumable via `Last-Event-ID`). There is no WebSocket channel and
  no bidirectional streaming of model tokens; voice is not part of this slice.
- Memory retrieval is hybrid lexical/character, not semantic: `embedding.py`
  hashes word and 3–5 character n-grams with `blake2b` into a 4096-dimension
  vector and blends cosine similarity with exact word overlap
  (`recall_relevant(min_score=...)`). That catches inflection (`проверки` finds
  `проверка`) and typos, but two synonyms with different letters stay far apart,
  and there is no trained model, no cross-lingual matching and no reranking by a
  model.
- The release path is tested, the hosting is not: the bundle, its manifest and
  the systemd units are covered by `test_release.py` and `test_deploy.py`, but no
  container image is shipped and nothing has been installed on a real host from
  this repository, so first-install friction is untested. TLS can be terminated
  by the server itself (`server --https-cert --https-key`, key mode 600 or it
  refuses to start, verified by a real handshake in `test_server_https.py`), but
  no reverse proxy, no client certificates and no HSTS are included. Rate
  limiting is in-process and per server, so it does not coordinate across hosts
  and does not stop a distributed flood.
- The sandbox bounds *how* a command runs, not *what* it can reach: child
  processes still see the real filesystem outside the run directory and can open
  network sockets. CPU, address-space, file-size, descriptor and process limits
  are enforced with `resource.prlimit`, but there are no cgroups, no namespace
  isolation and no egress filter, and the limits are applied just after spawn
  rather than before `exec`. Treat command tasks as trusted-operator actions, not
  as protection against hostile code.
- `BrainRuntime` is a library loop, not a service: no supervisor unit, restart
  policy, or metrics exporter ships with it.
- Cross-device sync has revisions, idempotency, conflict records, device revocation,
  a durable offline outbox with retry/rebase and a token-authenticated REST contract
  (`/sync/devices`, `/sync/documents`, `/sync/apply`, `/sync/resolve`,
  `/sync/outbox*`). Missing: encryption of synced payloads, a scheduled flush, and
  any real mobile or desktop client — tasks and memory are still not exposed as
  sync documents.
- The training journal records and aggregates what the operator logs. It has no
  voice entry, no wearable integration and no coaching engine; the load band is a
  descriptive heuristic and every summary carries a non-medical disclaimer.
- The benchmark is a small deterministic suite that detects stubbed or empty
  answers. It is not a model-quality benchmark and its scores must not be read as
  accuracy figures.
- The catalogue screens text and runs a sandboxed trial, but it cannot verify that
  a third-party tool is honest, and the sandbox provides no OS isolation (see
  above), so an approved trial is not a safety proof.
- Spend is estimated from character counts (`len/4` tokens), recorded per model
  call, and enforced per project (`OSIRIS_BRAIN_MAX_COST_PER_PROJECT`) by stopping
  the run with `stop_reason: quota_exceeded`. The cap is checked between batches
  and again before each claimed task runs, so at most one batch can overshoot; there is no token-count quota and no
  provider-reported billing reconciliation.
- The offline outbox shares the server SQLite file: a real device would keep its
  own database, and nothing schedules flushes or backs off exponentially.
- Backups are operator-invoked: there is no scheduler, no off-site copy, no
  encryption of the backup file, and no automatic retention policy. A restore
  takes the database offline for the duration of the copy.
- Charts are generated as SVG strings with no axes scaling library; they show
  weekly totals only and have no interaction.
- Milestones and acceptance criteria are not first-class entities; acceptance
  criteria are stored as requirement records.
