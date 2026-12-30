# OpenJarvis Deep Audit — OSIRIS Reuse Assessment

**Audit date:** 2026-12-30  
**Source:** https://github.com/open-jarvis/OpenJarvis  
**Inspected revision:** `5eff3c405c7af9a9b392d08d0a05794fad409357` (tree for `main`)  
**Target:** `maxs-floger1749/Osiris_eco_system`  
**Working branch:** `osiris/research-integration-phase-1`

## Executive decision

**Decision: ADAPT SELECTED PATTERNS; DO NOT VENDOR THE WHOLE PROJECT.**

OpenJarvis is a broad local-first personal-AI framework. Its source tree contains distinct agent, memory, sandbox, skills, tools, channels, CLI, analytics, evaluation and engine areas. This is relevant to OSIRIS, but wholesale import would introduce a second application/runtime and substantial dependency and policy surface beside the existing OSIRIS code.

The upstream project declares Apache-2.0 in both its README and `pyproject.toml`; the repository's `LICENSE` file contains Apache License 2.0. Before copying any individual file, also inspect its file-level notices and any applicable `NOTICE`/third-party attribution files and dependencies. Apache-2.0 redistribution conditions include retaining applicable notices, supplying the license, and marking modified files.

## Evidence inspected

- Repository recursive Git tree at the revision above (not a binary/archive download).
- `LICENSE`: Apache License 2.0 text.
- `pyproject.toml`: package metadata, Python constraint `>=3.11,<3.14`, declared dependencies, optional feature groups, and CLI entry points.
- `README.md`: product scope and advertised commands/agents. README statements are treated as project claims, not independent proof of runtime behavior.
- Relevant source tree areas:
  - `src/openjarvis/agents/`
  - `src/openjarvis/memory/`
  - `src/openjarvis/sandbox/`
  - `src/openjarvis/skills/`
  - `src/openjarvis/tools/`
  - `tests/agents/` and other test areas.
- Existing OSIRIS implementation inspected for comparison:
  - `core/brain/orchestrator.py`
  - `core/brain/router.py`
  - `core/brain/memory.py`

## Upstream structure and relevance

| Area | Observed upstream files | OSIRIS relevance | Current assessment |
|---|---|---|---|
| Agents and orchestration | `agents/orchestrator.py`, `executor.py`, `manager.py`, `scheduler.py`, `operative.py`, `deep_research.py`, hybrid orchestration | Task lifecycle, agent execution, scheduling, research | High; inspect contracts and security boundaries before adaptation |
| Memory | `memory/service.py`, `store.py`, `extractor.py` | Persistent memory, extraction and retrieval | High; compare with existing SQLite BrainMemory before choosing canonical storage |
| Sandboxing | `sandbox/runner.py`, `wasm_runner.py`, `mount_security.py` | Safe tool/code execution | Critical; no autonomous execution until independently validated |
| Skills | `skills/loader.py`, `manager.py`, `parser.py`, `security.py`, `importer.py`, `tool_adapter.py` | Extensible capability registry and skill execution | High; skill content must be treated as untrusted input |
| Tools | `tools/approval_store.py`, `apply_patch.py`, `shell_exec.py`, `file_read.py`, `file_write.py`, `mcp_adapter.py`, `browser.py` | Tool contracts and approval gates | High risk; review each tool separately, do not enable by importing |
| Local/cloud engines | engine areas and engine configuration in the upstream tree | Provider abstraction and local-first routing | High; compare against current ModelRouter and define one canonical provider interface |
| Channels | `channels/` | Messaging/voice integrations | Later phase; no device or account integrations enabled by this audit |
| Analytics and evaluation | `analytics/`, `bench/`, `evals/` | Observability, benchmarks, regression checks | Medium/high; useful after core contracts stabilize |
| CLI and desktop UI | `cli/`, frontend/desktop areas | Operator interface | Reference only until OSIRIS UI and control-plane boundaries are settled |

## Comparison with current OSIRIS Brain

The existing `core/brain` is a small prototype foundation:
- `BrainCore.think()` assembles prompt/context, recalls recent SQLite memory, records a decision, requests approval based on a keyword guard, calls the model router, and emits a heuristic fallback.
- `ModelRouter.complete()` tries configured providers sequentially, retries each twice, and supports Gemini plus an OpenAI-compatible endpoint.
- `BrainMemory` stores memories, decisions and pending approvals in SQLite.

Important gaps visible in the inspected code:
- Approval is requested but the inspected `BrainCore.think()` path does not itself enforce approval before any downstream tool execution; it is not an execution authorization system.
- Keyword-based approval detection is not a robust policy engine.
- Provider retries are sequential and use a fixed delay; no capability-aware routing, health model, budget policy, circuit breaker or structured provider telemetry is visible in the inspected router.
- The fallback is a deterministic summary, not an equivalent local reasoning model.
- Memory is a basic append/retrieve SQLite store, not yet a unified, versioned memory service with lifecycle, retention, access control and retrieval policy.

These are source-level observations, not runtime test results.

## Reuse strategy

1. **Study first:** inspect implementation and tests for upstream memory, agent lifecycle, provider/engine abstractions, tool registry, approval store and sandbox.
2. **Specify OSIRIS contracts:** define canonical provider, task/session, memory, tool, approval and audit-event interfaces before porting code.
3. **Prefer adapters:** keep upstream-derived components behind OSIRIS interfaces; avoid making OpenJarvis the OSIRIS platform or replacing the existing repository wholesale.
4. **Copy only justified units:** only after file-level license/notice review, dependency review, security review and compatibility tests. Preserve upstream copyright and license notices and mark modified files.
5. **No automatic activation:** imported tool or agent code remains disabled until its permissions, filesystem scope, network access, subprocess behavior and approval requirements are tested.
6. **Evidence-driven status:** code presence is not completion. Record tests actually run and their exact results.

## Required next inspections

- Read the actual implementations and tests for upstream `memory/store.py`, `memory/service.py`, `agents/executor.py`, `agents/manager.py`, `agents/orchestrator.py`, `tools/approval_store.py`, `sandbox/runner.py`, `sandbox/mount_security.py`, and the engine/provider interfaces.
- Inspect upstream `NOTICE`, file headers, lockfiles, dependency licenses and relevant security advisories.
- Inspect the corresponding OSIRIS modules and test coverage before deciding what to replace, wrap or leave alone.
- Build a file-level provenance register for any source code actually reused.

## Limits of this audit

This is a focused first-pass structural and source comparison, not a complete line-by-line audit of every OpenJarvis file. No upstream code has been copied into OSIRIS by this document. No code was executed, no tests or builds were run, and no deployment or production action was performed.


## Deeper source inspection — implementation and security notes

Additional upstream files inspected at the current `main` ref:

- `memory/store.py` (blob `1dcf5056f364d0d157e0a264774a18648ac800a3`): persistent fact abstraction, provenance tiers (`auto`, `trusted`, `untrusted`), recallability checks, and cross-process locking. This is a useful design reference for separating stored facts from facts safe to inject into model context.
- `memory/service.py` (blob `69b99cb6bc502fd9f145eb2fde9b4d8724edf259`): asynchronous extraction worker, bounded queue, lifecycle start/stop, and optional event-bus integration. Its documented best-effort queue behavior can drop exchanges when full; OSIRIS would need explicit durability/observability semantics before adopting this pattern.
- `agents/executor.py` (blob `3468c223e2ab33d90fbc8dfe83395fd04cec9b51`): managed-agent tick execution, tool resolution, model discovery, retries and event reporting. It is tightly coupled to upstream system primitives, so it is not a drop-in module.
- `agents/manager.py` (blob `e247bdaf91b4217428ba1b54714416bcc6235690`): SQLite-backed managed-agent lifecycle and state. Inspect full schema/migrations and concurrency tests before reuse.
- `tools/approval_store.py` (blob `edf7f21f96f69974e8761e1ae0d5390eb910e9af`): pending actions, remembered permission patterns and tier vocabulary. This is a useful policy data-model reference, but persistent "always approve" rules must not override OSIRIS's non-delegable confirmation requirements for consequential actions.
- `sandbox/runner.py` (blob `e7a990ea76ec726776f138861dafb50e9eaf2b53`): Docker/Podman process invocation, JSON stdin/stdout protocol, timeout and mount validation. It invokes a container runtime through subprocess; importing this code would not by itself prove isolation or safe runtime configuration.
- `sandbox/mount_security.py` (blob `a5b703bac7096dde4b6c9444959a62fb37f575e2`): path allowlist and blocked-pattern checks. Notable behavior: an empty configured roots list means all non-blocked paths are considered under an allowed root. OSIRIS should use explicit roots and fail closed. The separate `AllowedRoot.read_only` field is present, while the inspected runner mounts validated paths read-only; exact policy semantics need end-to-end tests.

### Security disposition

Do **not** copy or activate the upstream sandbox or approval implementation as-is. Reuse is conditional on:
- explicit non-empty filesystem roots and hard exclusion of `.osiris_data/` and all descendants;
- symlink, traversal, mount-source and mount-destination tests;
- no secrets in environment or tool payloads unless explicitly scoped and protected;
- network disabled by default and separately approved egress;
- independent process/container limits, resource limits, image pinning and runtime hardening;
- policy enforcement at the execution boundary, not only at prompt or UI level;
- tests proving that approvals cannot be replayed, widened or applied to a different action payload.

These findings are static source observations. No Docker/Podman container was started and no sandbox tests were executed.


## OSIRIS implementation follow-up — 2026-12-30

A focused provenance-aware memory slice was implemented in the OSIRIS Brain, using the upstream design principle that stored facts carry provenance and untrusted facts must not enter model-facing context. This is an OSIRIS-native implementation; no OpenJarvis source file was copied.

- Target implementation: `core/brain/memory.py`.
- Brain call-site update: `core/brain/orchestrator.py` marks model-generated thoughts and local fallback summaries as `untrusted` audit entries.
- Trust tiers: `auto`, `trusted`, and `untrusted`; unknown tiers are rejected.
- Recall policy: only `auto` and `trusted` entries are returned by default. Existing rows from pre-provenance databases are migrated as `legacy` and excluded until explicitly reviewed.
- Review: promotion requires both the exact memory ID and exact stored text, preventing stale or mismatched promotion.
- Tests: five pytest cases added for normal writes, quarantine, exact-match promotion, invalid tiers, and legacy schema migration.
- CI: Brain test job added for changes under `core/brain/**`.

**Current status:** implementation and tests are committed to the working branch; tests have not yet been executed. This is partial progress, not a production-ready memory security system. The implementation does not yet provide a complete authenticated review API, scanner-backed automatic trust assignment, cross-process concurrency guarantees, retention/deletion controls, or recovery tests. Model/tool-derived facts must remain untrusted until a validated ingestion path is implemented.


## OSIRIS Brain approval follow-up — 2026-12-30

Further review of the existing Brain found that `requires_approval()` is keyword-based and `BrainCore.think()` only writes an approval request; it does not gate a tool executor. The FastAPI service exposes read endpoints for memory and pending approvals but has no authenticated approval decision endpoint. Therefore the current system must not claim consequential-action enforcement.

Changes made in the working branch:

- New memory writes now default to `untrusted`, requiring explicit trust classification for default recall.
- Approval records now include `action_scope`, `requester`, `expires_at`, `decided_by`, `decided_at`, and `decision_reason`.
- Existing SQLite approval tables are migrated in place while preserving existing pending records.
- Added a one-time pending-to-approved/rejected decision method. Expired requests are marked expired and cannot be approved.
- Added tests for trust-by-default, decision single-use, expiry, invalid actor/decision, and legacy approval migration.

**Not implemented:** authenticated identity and authorization; API endpoint for approval decisions; execution-time scope revalidation; binding approval to immutable action payload/hash; actual action executor enforcement; retention/recovery and concurrency integration tests.

**Verification:** tests are committed but have not been run. GitHub returned no workflow run for the latest branch commit. Treat this work as unverified until CI or an equivalent controlled test run reports results.


## OSIRIS TypeScript assistant runtime audit — 2026-12-30

A source-level pass over `apps/osiris/src/assistant/` and `src/lib/assistant-runtime.ts` found a separate TypeScript task orchestrator alongside the Python `core/brain`. The TypeScript runtime already has task planning, a tool registry, durable Postgres task/approval stores, sync events, memory interfaces, and risk-based approval pauses. It is not yet reconciled with the Python Brain, so there are still two orchestration/memory paths.

### Implemented in this pass

- Added the missing `apps/osiris/src/assistant/tools/tool-contract.ts` imported by the tool registry and bootstrap. It defines shared tool context, result, and contract types.
- Fixed `ToolRegistry.executeWithTimeout()`: previously the timer only aborted a signal and still awaited tools that ignored cancellation, so a tool could hang indefinitely. Execution now races the tool against hard timeout and parent cancellation; timeout configuration is validated at registration.
- Added tests for hard timeout of a non-cooperative tool, parent cancellation, required-scope enforcement, and invalid timeout configuration.

### Findings still open

- Python `core/brain` and TypeScript `apps/osiris/src/assistant` remain competing Brain/orchestration paths; no canonical selection has been made.
- `apps/osiris/src/lib/assistant-runtime.ts` falls back to in-memory task, approval, memory, and sync stores when `DATABASE_URL` is absent. Those stores are process-local and not durable across restart.
- The TypeScript `PostgresTaskStore.save()` performs multiple statements without an explicit transaction in the shown abstraction. Partial persistence after a mid-save failure needs review.
- **Updated in the 2026-12-30 follow-up below:** approval resolution now uses an atomic pending-state transition in both PostgreSQL and in-memory stores. It still records a device ID without proving device ownership; authenticated route-level authorization must be verified before exposure.
- Tool timeout/cancellation now stops the orchestrator waiting, but a tool that ignores AbortSignal may continue its external side effect in the background. Tool implementations must be cooperative and idempotent; external side effects need independent safeguards.
- Execution budget fields such as `maxToolCallsPerStep`, `maxTotalTokens`, and `maxExternalRequests` are declared but not all are enforced in the inspected orchestrator path.
- At the time of this initial audit note, CI test runs had not been returned. Later queued runs and the added typecheck job are recorded in the follow-up below; no pass is claimed until completion is observed.

This is a targeted source audit, not a complete audit of every route, migration, tool implementation, or app integration.


## OSIRIS approval atomicity and typecheck follow-up — 2026-12-30

- Added `TaskStore.resolveApprovalAtomic()` and changed the orchestrator to use it instead of a read-then-write approval update.
- PostgreSQL performs a single conditional update restricted to `status = 'pending'`; expiry is checked in the same statement and the resulting status is returned. The in-memory implementation follows the same single-use transition.
- Added a concurrent approval test: one of two competing decisions must win and the other must be rejected.
- Added a Postgres-store test asserting the conditional update and bound parameters.
- Added `typecheck: tsc --noEmit` to the OSIRIS package scripts and CI.
- GitHub Actions runs for commits `e65b960` and `9d4f3e6` were observed queued during this pass. Completion was not yet confirmed; no test/typecheck pass is claimed.
- Remaining: authenticated device ownership, route-level authorization, binding approval to immutable action payload/hash, execution-time revalidation, and verification of all API routes and tool adapters.


## CI evidence — 2026-12-30

- GitHub Actions run `52703063561`: Brain pytest job passed. The job executed `python -m pytest core/brain/tests -q`.
- In the same run, the OSIRIS job failed during dependency installation before tests. The repository has no `package-lock.json`, so `npm ci` could not run; fallback `npm install` failed with npm Arborist error `Cannot read properties of null (reading 'edgesOut')`.
- Workflow correction committed as `447cf72`: use `npm install --legacy-peer-deps --no-audit --no-fund`. This remains non-reproducible until a lockfile is generated and committed.
- OSIRIS Vitest and `tsc --noEmit` have not yet been observed to run successfully. No TypeScript test/build pass is claimed.


## OSIRIS source restoration and provider-policy hardening — 2026-12-30

- **Source comparison:** the reviewed OSIRIS source tree contains 811 files under `src/`. A comparison against the destination tree at commit `43dcfe4` still found 501 source files not migrated. This is a partial restoration, not a complete migration.
- **Restored:** the CCTV catalogue's missing regional provider modules used by the existing aggregator; Houston TranStar; camera snapshot/payload persistence, bounded fetch pool and cut-out geometry; Telegram public-channel parser; assistant freelance adapter/contracts, sync types, memory contract, self-improvement policy and Telegram control integration; OI UI/research primitives; camera/vision/lidar/map/wind/satellite/market/navigation UI support modules.
- **Safety adaptation:** the original `stealthFetch` generated fake residential `X-Forwarded-For` and `X-Real-IP` headers. It was not copied. The destination compatibility wrapper now sends an honest OSIRIS User-Agent and preserves caller headers without spoofing identity or evading provider rate limits.
- **Safety adaptation:** the source CCTV proxy replayed Referer headers to work around provider hotlink controls. The destination proxy now returns HTTP 410; RWS, Taiwan, Lithuania, Italy, France, Spain and Switzerland camera records link to provider pages rather than relaying restricted frames. Public provider restrictions are respected.
- **Assistant safety:** Telegram-created tasks now receive only `memory:read` and `osint:read` by default, not `git:write`. Reflection-based freelance learning records are marked unverified. Self-improvement path checks normalize traversal and block protected/security/runtime-data paths.
- **Assistant API:** restored task and approval endpoints are guarded by a fail-closed bearer-token check requiring a configured token of at least 32 characters. Request sizes and approval IDs are bounded. The source's unauthenticated sync-stream endpoint was deliberately not migrated.
- **CI evidence:** the last completed TypeScript run (before this restoration batch) failed with many unresolved imports and strict typing errors; Vitest also failed. The earlier Brain pytest job passed. The new source modules and tests have not yet been confirmed by a completed CI run.
- **CI changes:** Node 24, Vite peer dependency, pretest MapLibre worker preparation, and branch-scoped cancellation of superseded runs are configured. A lockfile is still absent; dependency installation remains non-reproducible.
- **Remaining:** finish the 501-file audit selectively; verify current Vitest/typecheck results; audit restored provider adapters for redirects, host validation and source terms; resolve remaining UI/type errors; add route-level ownership and action-payload binding to approvals; do not enable unattended execution or production deployment.


## OSIRIS integration verification and OI security gate — 2026-12-30

- GitHub Actions run `52709279615` passed Brain pytest, OSIRIS Vitest, and TypeScript typecheck. Autonomous-developer and Autoearn jobs were skipped by path filters.
- Destination inventory at commit `2cf449e`: 667 tracked files overall; 404 in `apps/osiris/`, 359 under `apps/osiris/src/`. The OSIRIS source tree has 811 `src/` files; 456 remain untransferred.
- Approval storage now uses a pending-only atomic transition. Null, malformed, and elapsed expiry values are rejected as expired; PostgreSQL and in-memory stores align. Concurrent-decision and invalid-expiry tests were added.
- Assistant task API reads bounded request streams, filters by configured owner user ID, caps returned tasks, and catches background task errors. RSS feed bodies are bounded while streaming.
- The original `stealthFetch` IP-spoofing behavior was not migrated. The compatibility wrapper uses honest OSIRIS identity headers. Camera proxying that replayed Referer to bypass provider hotlink controls is disabled; provider URLs are opened directly instead.
- OI self-location was removed from the recon tool set. The OI MCP backend was not migrated: source audit found paid model execution without a per-call approval gate, public run-ID read access to event streams, and forwarded-host trust in public origin generation. The source service is enabled unless explicitly disabled. These are blockers until default-off behavior, per-run spend consent, capability-token read authorization, and fixed-origin validation are implemented.
- No production build/deployment or unattended execution was performed. A package lockfile remains absent; CI currently installs with legacy peer dependency resolution.


## Approval API request-body hardening — 2026-12-30

- The approval route previously called `req.text()` before checking the actual body size, allowing an unbounded allocation when `Content-Length` was absent or misleading.
- Replaced it with streamed byte counting and an 8 KiB cap; non-object JSON is rejected.
- Added route tests for authentication rejection, malformed JSON, oversized streamed requests, invalid decisions, and valid decision dispatch.
- The API uses a shared bearer token and fixed owner-client ID. This is a single-owner gate, not per-device authentication. Do not treat the device ID string as proof of device possession.
- CI run `52709624094` passed OSIRIS Vitest/typecheck and Brain pytest before this route change. New route tests are pending run `52711028538`.
