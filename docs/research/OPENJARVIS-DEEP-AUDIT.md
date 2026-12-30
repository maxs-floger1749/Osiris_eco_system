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
