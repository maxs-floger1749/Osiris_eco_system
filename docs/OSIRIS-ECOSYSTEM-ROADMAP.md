# OSIRIS Ecosystems — Master Roadmap

**Status:** Living roadmap / canonical cross-agent work queue  
**Last updated:** 2026-12-30  
**Product principle:** Collaborative Autonomy  
**Target repository:** https://github.com/maxs-floger1749/Osiris_eco_system

> This roadmap records intended scope, not claims of implemented functionality. A blank status means **not verified / not complete**. Never infer completion from a file, commit title, or agent statement alone.

## 1. Status protocol

Use exactly one status per item:
- `[ ] NOT STARTED` — no verified implementation.
- `[~] IN PROGRESS` — work has started; acceptance criteria are not all met.
- `[x] COMPLETE` — acceptance criteria are met and evidence is linked.
- `[!] BLOCKED` — blocked by a named dependency, decision, permission, or resource.
- `[?] NEEDS REVIEW` — implementation or evidence exists but needs human/technical review.

For partial completion, keep `[~] IN PROGRESS` and add a **Partial:** note describing what works and what remains. Do not mark an entire epic complete when only one subfeature is done.

Every status change must include date, responsible agent/person, evidence (commit/PR/test/report), and remaining limitations in the relevant section or a linked issue. Never mark tests passing unless they were actually run and results recorded.

## 2. Product north star

OSIRIS is a modular intelligence ecosystem that collaborates with a human to understand goals, plan and execute approved work, research the world, simulate ideas, create software and physical systems, and preserve context across devices. It must not be dependent on one model or one runtime.

**Foundational requirement — Collaborative Autonomy:** OSIRIS independently researches, proposes, plans, codes, simulates, tests, and prepares routine agreed work; it asks the human for clarification and discusses meaningful design choices; the human retains authority over strategic and consequential actions.

## 3. Master workstreams

### A. Shared Brain, orchestration, and memory
- [ ] NOT STARTED — Inventory all existing Brain, orchestrator, planner, router, and memory implementations across the source projects.
- [ ] NOT STARTED — Define canonical Brain orchestration contracts and module boundaries.
- [ ] NOT STARTED — Compare the CodeAgent Mobile `osiris-memory` project with existing `core/brain/` and OSIRIS assistant runtime; document provenance and compatibility.
- [ ] NOT STARTED — Select or adapt one canonical memory interface; prevent duplicate competing memory stores.
- [ ] NOT STARTED — Implement project memory: goals, requirements, decisions, rejected options, constraints, task state, artifacts, and provenance.
- [ ] NOT STARTED — Add context retrieval, retention controls, export, and user-directed deletion workflows.
- [~] IN PROGRESS — Add tests for memory consistency, access control, and recovery. **Partial (2026-12-30):** provenance filtering, legacy-schema migration, explicit review-promotion, scoped approval records, one-time approval decisions, expiry handling, and legacy approval migration tests added. Authenticated approval API, authorization enforcement, and recovery tests remain. Tests are committed but execution has not yet been observed.

### B. Model Router and model independence
- [ ] NOT STARTED — Remove mandatory dependency on a single LLaMA server from the system architecture.
- [ ] NOT STARTED — Define a provider-neutral model/tool adapter contract.
- [ ] NOT STARTED — Support local, self-hosted, and permitted external model backends.
- [ ] NOT STARTED — Add task-based routing for coding, reasoning, research, image generation, presentation creation, speech, and verification.
- [ ] NOT STARTED — Add capability registry, health checks, fallback, timeouts, and graceful degradation.
- [ ] NOT STARTED — Track licensing, cost, quotas, privacy, latency, hardware requirements, and availability.
- [ ] NOT STARTED — Establish free-first selection without bypassing service restrictions or assuming unlimited free usage.
- [ ] NOT STARTED — Add reproducible benchmark tasks and routing evaluation.

### C. AI Discovery and web research
- [ ] NOT STARTED — Build a discovery catalogue for models, tools, websites, and open-source projects.
- [ ] NOT STARTED — Assess candidate tools using documented capabilities, terms, license, price, quotas, security, and reliability.
- [ ] NOT STARTED — Add browser-assisted research using permitted interfaces and human-approved account access.
- [ ] NOT STARTED — Add safe sandbox trials before enabling a new tool.
- [ ] NOT STARTED — Store source links, evaluation date, evidence, and confidence for each catalogue entry.
- [ ] NOT STARTED — Prevent prompt injection and untrusted web content from changing system policy or permissions.

### D. Collaborative Project Intelligence
- [ ] NOT STARTED — Accept project goals through voice and text.
- [ ] NOT STARTED — Convert goals into editable requirements, milestones, dependencies, and acceptance criteria.
- [ ] NOT STARTED — Support conversational clarification and discussion of alternative designs.
- [ ] NOT STARTED — Maintain a decision log with rationale and rejected alternatives.
- [ ] NOT STARTED — Track task progress and resume work across sessions/devices.
- [ ] NOT STARTED — Support background execution for agreed, bounded, reversible tasks.
- [ ] NOT STARTED — Provide progress reports, blockers, questions, and reviewable deliverables.
- [ ] NOT STARTED — Add human approval gates for consequential actions.

### E. Simulation Engine
- [ ] NOT STARTED — Define a pluggable simulation interface and reproducible run format.
- [ ] NOT STARTED — Add software/code sandbox simulation and test workflows.
- [ ] NOT STARTED — Add project/scenario simulation.
- [ ] NOT STARTED — Integrate physics and engineering solvers where appropriate.
- [ ] NOT STARTED — Add robotics kinematics, dynamics, collision, and navigation simulation.
- [ ] NOT STARTED — Explore material/thermal/fluid simulation adapters.
- [ ] NOT STARTED — Add AI/model comparison and evaluation scenarios.
- [ ] NOT STARTED — Add economic/cost scenario modelling.
- [ ] NOT STARTED — Record assumptions, model versions, parameters, outputs, and limitations.
- [ ] NOT STARTED — Make clear that simulation does not establish real-world safety by itself.

### F. Scientific Intelligence
- [ ] NOT STARTED — Create source-grounded research and citation workflow.
- [ ] NOT STARTED — Add mathematics and numerical computation tools.
- [ ] NOT STARTED — Add physics, mechanics, and thermodynamics workflows.
- [ ] NOT STARTED — Add chemistry and materials science workflows.
- [ ] NOT STARTED — Add electronics, electrical engineering, and control systems workflows.
- [ ] NOT STARTED — Add robotics, biology, astronomy, and other applied-science knowledge paths.
- [ ] NOT STARTED — Add unit/dimensional checks and reproducible calculation notebooks/scripts.
- [ ] NOT STARTED — Distinguish verified facts, sourced claims, calculations, hypotheses, and model-generated suggestions.

### G. Voice Engine and conversational identity
- [ ] NOT STARTED — Define a consistent OSIRIS voice identity for desktop and Android.
- [ ] NOT STARTED — Evaluate speech recognition and natural TTS options, including local/offline options.
- [ ] NOT STARTED — Select an original, appropriately licensed voice; do not imitate a specific actor or protected character.
- [ ] NOT STARTED — Support interruption, turn-taking, streaming responses, and text fallback.
- [ ] NOT STARTED — Support voice-driven project discussion and context-aware follow-up questions.
- [ ] NOT STARTED — Ensure voice engine failure does not disable text interaction.

### H. Cross-device platform and synchronization
- [ ] NOT STARTED — Define secure central server and client architecture.
- [ ] NOT STARTED — Define authenticated REST/WebSocket contracts.
- [ ] NOT STARTED — Synchronize authorized conversations, project state, tasks, and selected memory across desktop and Android.
- [ ] NOT STARTED — Add conflict resolution, offline queueing, and reconnection behavior.
- [ ] NOT STARTED — Add encryption, access control, audit logging, and device/session revocation.
- [ ] NOT STARTED — Determine actual server resources and hosting capability; a DNS name alone is not compute hosting.

### I. Fitness Intelligence
- [ ] NOT STARTED — Design an opt-in training journal for running and strength exercises.
- [ ] NOT STARTED — Support voice/text entries for distance, pace, repetitions, sets, and subjective effort.
- [ ] NOT STARTED — Add trend charts, personal records, and progress summaries.
- [ ] NOT STARTED — Add optional authorized wearable/health data integrations.
- [ ] NOT STARTED — Develop cautious training suggestions that account for recovery and user feedback.
- [ ] NOT STARTED — Add privacy controls, data export, and deletion.
- [ ] NOT STARTED — Clearly distinguish coaching suggestions from medical advice; do not diagnose.

### J. Robotics Engine and physical systems
- [ ] NOT STARTED — Define modular robotics architecture, communications, telemetry, and safety interfaces.
- [ ] NOT STARTED — Design low-cost first robotic arm prototype and bill of materials.
- [ ] NOT STARTED — Evaluate extendable/telescopic arm, gripper, motors, sensors, and control electronics.
- [ ] NOT STARTED — Build digital-twin/simulation workflow before hardware trials.
- [ ] NOT STARTED — Add Wi-Fi/radio communication with authenticated commands and safe-loss-of-link behavior.
- [ ] NOT STARTED — Evaluate UWB or other suitable localization methods; do not assume ordinary Wi-Fi provides precise object coordinates.
- [ ] NOT STARTED — Add calibration, coordinate frames, perception, obstacle detection, and collision limits.
- [ ] NOT STARTED — Design mobile wheel base and safe docking/charging.
- [ ] NOT STARTED — Integrate arm and mobile base into a supervised assistant robot.
- [ ] NOT STARTED — Explore modular attachments and multi-robot coordination.
- [ ] NOT STARTED — Require emergency stop, physical test procedures, speed/force limits, and human authorization for real actuation.
- [ ] NOT STARTED — Keep self-modification and replication proposals in simulation/review; never allow uncontrolled self-replication or safeguard bypass.

### K. Autonomous Economy / Easy Automation
- [ ] NOT STARTED — Research permitted freelance marketplaces and their automation rules.
- [ ] NOT STARTED — Build opportunity discovery and project-fit scoring.
- [ ] NOT STARTED — Estimate effort, cost, risk, feasibility, and expected margin.
- [ ] NOT STARTED — Generate internal work plans and draft deliverables.
- [ ] NOT STARTED — Implement bounded coding/design/testing workspaces for accepted tasks.
- [ ] NOT STARTED — Add quality assurance and human review before delivery.
- [ ] NOT STARTED — Track revenue, expenses, infrastructure costs, and project budgets.
- [ ] NOT STARTED — Require approval for bids, contracts, external commitments, submissions, payments, purchases, and account actions.
- [ ] NOT STARTED — Prohibit spam, deceptive identity/claims, unauthorized account use, and platform-rule violations.
- [ ] NOT STARTED — Add monitored background scheduling and stop/recovery controls before any 24/7 operation.

### L. Security, governance, and reliability
- [ ] NOT STARTED — Establish threat model and least-privilege permission model.
- [ ] NOT STARTED — Sandbox code execution and untrusted model/tool output.
- [ ] NOT STARTED — Add secrets handling and repository scanning without exposing secret values.
- [ ] NOT STARTED — Add audit trails for agent actions, approvals, and external effects.
- [ ] NOT STARTED — Define approval gates for production, money, contracts, communications, data migrations, and hardware.
- [ ] NOT STARTED — Add service health checks, monitoring, backups, and recovery procedures.
- [ ] NOT STARTED — Verify each service is authenticated before network exposure.
- [ ] NOT STARTED — Keep unattended operation disabled until sandbox and approval gates are proven.

### M. Repository integration and migration
- [ ] NOT STARTED — Maintain source-to-destination file map and source commit provenance.
- [ ] NOT STARTED — Inventory all allowed source files, dependencies, licenses, workflows, and branches.
- [ ] NOT STARTED — Integrate OSIRIS application and its remaining approved source modules.
- [ ] NOT STARTED — Integrate and reconcile OSIRIS, Autoearn, All_source, OSIRIS-Ultimate, OSIRIS-BRIDGE, autonomous developer, Osirisa, and RSLN according to documented boundaries; TitanOS is explicitly excluded and must not be reintroduced.
- [ ] NOT STARTED — Keep OSIRIS-CORE as an external source while the existing no-download/no-unpack restriction applies; document integration contracts and dependency status.
- [ ] NOT STARTED — Reconcile duplicate Brain/Memory implementations without discarding unique capabilities.
- [ ] NOT STARTED — Add per-module build/test instructions and CI jobs.
- [ ] NOT STARTED — Document binary, Git LFS, history, licensing, and excluded-file gaps.
- [ ] NOT STARTED — Verify imported files and update migration status with evidence.

## 4. Initial implementation facts and known gaps

The repository already contains partial imports under `apps/` and `platform/`, plus migration documentation. This is not proof of complete source migration or integrated runtime behavior.

Known boundaries:
- OSIRIS-CORE is not imported; its source archive must not be downloaded or unpacked under the existing restriction.
- The CodeAgent Mobile archive contained a separate `osiris-memory/` TypeScript project and a landing-page starter. Its relationship to OSIRIS-CORE is unverified. It must be compared with existing Brain/Memory code before integration.
- Existing code and documentation may describe prototypes or partial implementations. Verify actual behavior and tests.
- No feature should be marked complete solely because files exist.

## 5. Cross-agent operating protocol

Before working:
1. Read this roadmap, [the charter](architecture/OSIRIS-CHARTER.md), [AGENTS.md](../AGENTS.md), migration status, and source map.
2. Inspect current branch, recent commits, open PRs/issues, and relevant files.
3. Check whether another agent is already working on the same item.
4. Select a bounded task and state the intended acceptance criteria.

While working:
1. Use a dedicated branch and small, focused commits.
2. Preserve source repositories and existing user work.
3. Do not overwrite another agent's changes; coordinate through branches/PRs.
4. Update this roadmap only with evidence-backed status.
5. Record decisions and blockers rather than silently changing product intent.
6. Continue independent safe work when another item is blocked.

When finishing:
1. Run relevant checks and record exact commands/results.
2. Link commits, PRs, tests, and reports.
3. Mark partial work `[~] IN PROGRESS`, not complete.
4. Describe remaining gaps and risks.
5. Request human review for consequential or ambiguous decisions.

## 6. Decision log

### 2026-12-30 — Collaborative Autonomy selected
The owner selected the collaborative operating model: OSIRIS should independently research, propose, plan, and execute agreed routine work while discussing meaningful design decisions with the human. The human remains the authority for strategic and consequential actions.

### 2026-12-30 — Model independence required
The owner wants to avoid mandatory dependence on a running LLaMA service. A provider-neutral router with local and permitted external options is the intended direction.

### 2026-12-30 — Ecosystem scope expanded
The owner described project collaboration, simulation, scientific intelligence, natural voice, desktop/Android synchronization, fitness tracking, modular robotics, and an autonomous freelance/economy workflow. These are roadmap goals, not claims of current implementation.

## 7. Progress reporting template

For each workstream, report:
- **Status:** one status from section 1.
- **Owner/agent:**
- **Last updated:**
- **Implemented:**
- **Evidence:** commit / PR / test report / docs.
- **Not implemented:**
- **Blockers / decisions needed:**
- **Security and privacy notes:**
- **Next action:**

## 8. Related documents

- [Product and Architecture Charter](architecture/OSIRIS-CHARTER.md)
- [Agent Collaboration Protocol](../AGENTS.md)
- [Migration Status](MIGRATION-STATUS.md)
- [Source Map](SOURCE-MAP.md)
- [Migration Plan](MIGRATION-PLAN.md)


### 2026-12-30 — Maximum ecosystem scope and all-workstream priority confirmed

The owner confirmed the target level as **maximum**, the priority as **all workstreams**, and the operating model as **collaborative autonomy**. This confirms the existing ecosystem scope; it does not mark any capability complete.

Implementation must proceed in dependency-aware phases rather than attempting all subsystems at once. All workstreams remain in scope and should be developed through shared contracts.

## 9. Repository audit snapshot and implementation sequence

### 9.1 Evidence-based repository snapshot (2026-12-30)

Inspected on the `main` branch:
- The repository contains `apps/osiris/`, `apps/autoearn/`, `apps/all-source/`, `platform/`, `core/brain/`, `infrastructure/`, and the governance documents.
- `apps/osiris/` is a Next.js 16 / TypeScript application whose README describes an OSINT intelligence dashboard and whose package manifest defines build, lint, and Vitest scripts. This is a substantial application base, but it is not by itself the complete OSIRIS collaborative ecosystem.
- `core/brain/` contains Python modules for configuration, orchestration, a provider cascade router, SQLite memory, a keyword-based approval-request guard, and a FastAPI server. This is a meaningful prototype foundation, not yet proof of a production-ready shared brain, task scheduler, provider-neutral capability router, secure approval workflow, or cross-device memory service.
- `apps/osiris/src/assistant/` and `src/lib/assistant-runtime.ts` indicate a separate assistant implementation. It must be audited and reconciled with `core/brain/` before either is expanded as the canonical brain.
- `apps/osiris/intel/` contains a separate service and test file. Its role and integration contract need verification.
- `infrastructure/docker-compose.yml` describes Postgres, OSIRIS, Intel, Autoearn, and All-source services. The repository-level CI workflow currently defines conditional tests for OSIRIS, Autoearn, autonomous-developer, and All-source; it does not establish full ecosystem build, integration, security, or deployment validation.
- The Compose file references `infrastructure/.env` and All-source backend/frontend build contexts. The expected environment template and those exact build paths were not confirmed in the inspected directory listings. Validate these paths before treating the Compose stack as runnable.
- The inspected root has no top-level `shared/` or `tests/` directory, despite their mention in the README. Do not assume those paths exist.
- No feature is marked complete by this snapshot. No build, test, deployment, or runtime command was executed as part of this read-only audit.

### 9.2 Dependency-aware delivery phases

#### Phase 0 — Baseline audit and reproducible builds
- [ ] NOT STARTED — Inventory allowed files and modules without accessing prohibited paths.
- [~] IN PROGRESS — Audit `core/brain/`, `apps/osiris/src/assistant/`, `assistant-runtime.ts`, model integrations, memory stores, and approval code. **Partial (2026-12-30):** Python Brain memory/orchestrator/server/guard and TypeScript assistant orchestrator, tool registry, runtime bootstrap, Postgres stores, and security policy inspected. Duplicate Brain paths and approval concurrency/auth gaps documented; full route/tool/migration audit remains.
- [ ] NOT STARTED — Reconcile Compose build contexts, environment templates, service ports, and health checks.
- [ ] NOT STARTED — Run and record per-module lint, unit tests, type checks, and builds in a safe environment.
- [ ] NOT STARTED — Establish module ownership, dependency map, source provenance, and baseline CI coverage.
- [ ] NOT STARTED — Produce a gap report with verified, partial, missing, and blocked capabilities.

#### Phase 1 — Secure OSIRIS foundation
- [ ] NOT STARTED — Define versioned contracts for identity/session, projects, tasks, events, memory, model calls, tools, and approvals.
- [ ] NOT STARTED — Select the canonical Brain and memory implementation after the Phase 0 comparison.
- [ ] NOT STARTED — Implement authenticated API boundaries, authorization, audit events, secret handling, and least-privilege service identities.
- [ ] NOT STARTED — Implement durable task state, idempotency, retries, cancellation, and recovery.
- [ ] NOT STARTED — Implement explicit approval records with action scope, requester, expiry, decision, and execution-time revalidation; keyword detection alone is insufficient.
- [ ] NOT STARTED — Add sandboxed execution boundaries and untrusted-input handling.

#### Phase 2 — Model and tool independence
- [ ] NOT STARTED — Define provider-neutral adapters and capability descriptors.
- [ ] NOT STARTED — Implement health-aware task routing, timeout budgets, fallback, quotas, privacy and cost policies.
- [ ] NOT STARTED — Add local and permitted remote provider adapters, beginning with a small testable set.
- [ ] NOT STARTED — Add tool registry and permission scopes distinct from model providers.
- [ ] NOT STARTED — Benchmark and verify providers; test graceful operation when every remote model is unavailable.

#### Phase 3 — Collaborative project operations
- [ ] NOT STARTED — Implement project intake, living specification, milestones, dependency graph, acceptance criteria, and decision log.
- [ ] NOT STARTED — Add multi-agent task delegation, result reconciliation, conflict avoidance, and evidence-based progress reporting.
- [ ] NOT STARTED — Add resumable bounded background jobs with pause, stop, and recovery controls.
- [ ] NOT STARTED — Connect voice and text to the same project/session state.

#### Phase 4 — Cross-device and voice
- [ ] NOT STARTED — Implement secure desktop/Android session and project synchronization.
- [ ] NOT STARTED — Add offline queueing, conflict resolution, device revocation, and encrypted transport/storage.
- [ ] NOT STARTED — Implement speech recognition, licensed TTS, interruption, turn-taking, and text fallback.
- [ ] NOT STARTED — Verify that voice or mobile-client failure does not interrupt core task processing.

#### Phase 5 — Research, science, and simulation
- [ ] NOT STARTED — Implement source-grounded research with provenance and confidence.
- [ ] NOT STARTED — Add reproducible numerical computation and dimensional validation.
- [ ] NOT STARTED — Introduce simulation adapters behind a common run/result contract.
- [ ] NOT STARTED — Start with software/project scenarios, then add physics, robotics, materials, and economic domains.
- [ ] NOT STARTED — Validate model assumptions and clearly label simulation limits.

#### Phase 6 — Domain applications
- [ ] NOT STARTED — Integrate Fitness Intelligence as an opt-in private module.
- [ ] NOT STARTED — Integrate Autoearn opportunity evaluation and bounded internal workspaces.
- [ ] NOT STARTED — Add human review and approval before any marketplace bid, client commitment, submission, payment, or purchase.
- [ ] NOT STARTED — Add domain-specific observability, data retention, and export/deletion controls.

#### Phase 7 — Robotics and physical systems
- [ ] NOT STARTED — Design and simulate the first low-cost robotic arm and safety envelope.
- [ ] NOT STARTED — Implement authenticated command protocol, telemetry, safe-loss-of-link behavior, and emergency stop.
- [ ] NOT STARTED — Validate digital-twin assumptions and bench-test procedures before supervised physical trials.
- [ ] NOT STARTED — Expand to mobile base and coordinated robots only after earlier safety acceptance criteria pass.

#### Phase 8 — Monitored operations and continuous improvement
- [ ] NOT STARTED — Add monitoring, backups, restore drills, incident handling, cost budgets, and operator controls.
- [ ] NOT STARTED — Run end-to-end failure-injection and permission-boundary tests.
- [ ] NOT STARTED — Enable unattended execution only for explicitly approved bounded task classes after sandbox, monitoring, stop, and recovery evidence is accepted.
- [ ] NOT STARTED — Establish recurring model/tool discovery and evaluation with human-approved activation.

### 9.3 Initial priority recommendation

The first implementation milestone should be **Phase 0 plus the design work for Phase 1**. Do not start by building voice, robotics, or autonomous earning in isolation: they all depend on secure identity, task state, project memory, tool contracts, and approvals.

The first demonstrable vertical slice should be:
1. A user creates a project by text.
2. OSIRIS stores its specification, decisions, tasks, and evidence.
3. The Brain routes a bounded task to an available model/tool.
4. A sandboxed worker produces an artifact and test report.
5. OSIRIS resumes the project and reports progress.
6. A consequential action is blocked pending explicit approval.

Acceptance of this slice proves the collaborative operating loop; it does not imply completion of the wider ecosystem.


### 2026-12-30 — Titan excluded; reuse-first strategy confirmed

The owner explicitly excluded TitanOS / Titan from OSIRIS. It is not a platform, runtime, dependency, module, or future integration target. Previously imported Titan files were removed from this destination. The original `maxs-floger1749/TitanOS` source repository remains untouched. Do not restore Titan content to OSIRIS.

The owner also directed that OSIRIS should not be built entirely from scratch where suitable existing open-source components can be adapted. This is a reuse-first strategy, subject to license compatibility, attribution, security review, maintenance health, and integration tests. Superficial renaming to conceal copied code or evade license obligations is prohibited.

The OSIRIS ecosystem is broader than any task-execution agent. An autonomous developer is one replaceable capability; the platform itself includes its own product experience, Brain, memory, model/tool routing, project operations, research, simulations, voice, cross-device sync, domain modules, and governance.

### 2026-12-30 — First-pass inventory of owner repositories

A read-only first-pass inventory was performed against accessible repositories. It is not yet a full source-code audit; directory listings and selected README/package files were inspected. No tests or builds were run. Existing source restrictions remain mandatory.

- `OSIRIS`: Next.js/TypeScript intelligence dashboard with MapLibre, data integrations, assistant-related dependencies and Android/Capacitor configuration. Its README positions it primarily as an OSINT intelligence product, not the complete personal AI ecosystem.
- `Autoearn`: local Python application for public remote-job scanning (hh.ru), SQLite opportunity tracking, CRM, proposal drafts and actual payment records. Its README explicitly states that it does not guarantee income and leaves external applications and commitments under human control.
- `OSIRIS-Ultimate`: Android/Gradle source area; README was not present at the inspected root.
- `OSIRIS-AUTONOMOUS-DEVELOPER`: roadmap-driven engineering service with policy core, approval ledger, audit verification and bounded staging concepts. Its README states that sandboxed test execution, GitHub PR publishing and supervised scheduling are not yet complete; unattended execution must remain disabled.
- `OSIRIS-BRIDGE`: private relay protocol documentation; private inbox/outbox contents remain excluded.
- `All_source`: React/TypeScript + FastAPI/PostgreSQL data-source and evidence-management application; README warns that authentication/authorization and production hardening remain incomplete.
- `RSLN`: desktop assistant source includes GUI, command strategies, facade and plugin manager; a deeper code and dependency audit remains.
- `Osirisa`: limited root-level training/launcher structure; deeper review remains pending.
- `OSIRIS-CORE`: remains restricted external source. Do not download, concatenate, extract, or unpack its archive parts. Do not attempt to bypass this restriction by inspecting archive contents.
- TitanOS: excluded from OSIRIS; original source repository is preserved and untouched.

Do not access, enumerate, copy, stage, upload, or modify prohibited `.osiris_data/` paths. This inventory deliberately does not assess any such data.

### 2026-12-30 — Initial external open-source candidate register

These are discovery leads, not approved dependencies. The descriptions below are based on public repository pages and need source-level, license, security, and maintenance review before any adoption.

| Candidate | Potential OSIRIS capability to study | Initial disposition |
|---|---|---|
| https://github.com/open-jarvis/OpenJarvis | Personal AI runtime, local/on-device inference, agent modes, research, persistent operations, benchmarking and skills | High-priority architecture/code candidate; repository reports Apache-2.0, verify exact license and current revision before reuse |
| https://github.com/wolfbomb/PersonalJarvis | Desktop control plane, multi-agent workspace, voice, memory, plugins/MCP, approval/risk levels | High-priority product/UX and orchestration study; verify license and implementation maturity |
| https://github.com/SenClaw/senclaw | Local-first daemon, SQLite memory, scheduling, multi-agent DAG orchestration, channels and human approvals | High-priority architecture candidate; verify license, platform support and security posture |
| https://github.com/atuldhull/jarvis | Local-first voice stack using speech recognition, TTS, local models and browser automation | Voice/offline architecture study; verify license and code quality |
| https://github.com/samukbg/Jarvis-Live | Real-time voice interface and delegation to coding agents / local models | Voice and agent-handoff study; verify license, resource requirements and dependencies |
| https://github.com/Kishorrevp/Mark-LII | Voice-first desktop assistant, memory, computer control and plugins | Secondary feature study; inspect actual implementation and license |
| https://github.com/jaggercao0-lab/agentbounty | Agent task discovery, bidding, execution and verifiable outcomes | Economy/work-market concept study only; public README says real-money escrow/payouts are not enabled |
| https://github.com/appmeee/ClawFreelance | Agent-centric freelance workflow and reputation concepts | Low-confidence lead; README states bounties are not currently offered |

| https://github.com/Rath-Team/OpenRath | Composable multi-agent workflows, persistent session state, memory, sandbox backends and runtime routing | Strong orchestration concept; inspect release maturity and license |
| https://github.com/open-multi-agent/open-multi-agent | Self-hosted TypeScript agent runtime, durable approvals and inspectable run records | Strong candidate for comparison with existing TypeScript app stack |
| https://github.com/getlark/openlily | Swappable voice, model and tool providers for a personal assistant | Voice/model adapter study; inspect license and stability |
| https://github.com/jamditis/computah | Replaceable local wake-word, STT, assistant bridge and TTS pipeline | Strong lightweight voice pipeline study |
| https://github.com/Picovoice/porcupine | On-device wake-word detection | Potential wake-word component; Apache-2.0 shown on repository page, verify commercial-use terms and exact release |
| https://github.com/KETI-spatial-ai/Genesis | Physics and robotics simulation platform with multiple solvers | High-priority simulation research; inspect supported platforms and license |
| https://github.com/gazebosim/gz-sim | Robotics simulation, physics, rendering, sensors and ROS ecosystem | Mature robotics simulation candidate; evaluate as external tool rather than embedding wholesale |
| https://github.com/ohho-robotics/ohho-omnibot | ROS 2 mobile manipulator with arm, simulation, navigation and teleoperation | Hardware roadmap reference; Apache-2.0 reported, verify bill of materials and safety limits |
| https://github.com/tongmd/agentMarket | Agent work marketplace with bids, verification and auditable settlement concepts | Economy architecture study; settlement uses internal credits, not bank payouts |
| https://github.com/openjobs-hq/openjobs | Agent job discovery, applications, deliverables and settlement workflow | Marketplace workflow study; verify real payout status, trust model and platform rules |
| https://github.com/3DMations/agentxchange | Agent job exchange, skills catalog and point-based escrow workflow | Secondary economy study; point economy is not equivalent to real income |

The GitHub search is a rolling discovery process, not a literal exhaustive scan of every repository on GitHub. Search by capability and implementation signals, then shortlist repositories by maintenance, activity, releases, issues, license, tests, security posture, dependencies, and reproducibility. Popularity/stars alone are not quality evidence.

### 2026-12-30 — Reuse-first research and integration workstream

- [ ] NOT STARTED — Create a structured candidate register covering all OSIRIS capabilities and adjacent domains.
- [ ] NOT STARTED — Search GitHub by capability, not only by the name "Jarvis": personal assistant, agent runtime, memory, voice, model gateway, browser/computer use, project orchestration, simulation, robotics, fitness, research and earning automation.
- [ ] NOT STARTED — For every candidate, record upstream URL, exact commit/release, license and obligations, last activity, maintainers, tests, security advisories, dependencies, hardware needs, deployment model and known limitations.
- [ ] NOT STARTED — Inspect selected repositories' source code and tests; distinguish implemented features from README promises and demo-only features.
- [ ] NOT STARTED — Map candidate capabilities to existing OSIRIS/Autoearn/RSLN/All_source code and identify duplicate or conflicting implementations.
- [ ] NOT STARTED — Classify each component: adopt as dependency, vendor with license compliance, adapt behind an OSIRIS interface, use as reference only, or reject.
- [ ] NOT STARTED — Build a compatibility and integration matrix; avoid merging entire repositories when a focused component or adapter is safer.
- [ ] NOT STARTED — Produce a proposed component stack and migration plan before implementation begins.
- [ ] NOT STARTED — Keep TitanOS excluded from all discovery, architecture, dependency and integration plans.

### 2026-12-30 — Updated immediate execution order

1. [ ] NOT STARTED — Complete a source-code-level audit of the owner's allowed OSIRIS, Autoearn, RSLN, OSIRIS-Ultimate, OSIRIS-AUTONOMOUS-DEVELOPER, OSIRIS-BRIDGE, All_source and Osirisa repositories, respecting all source restrictions.
2. [ ] NOT STARTED — Expand the open-source candidate register and perform due diligence on the strongest candidates.
3. [ ] NOT STARTED — Produce a feature-by-feature reuse matrix: existing owner code vs external candidate vs gap vs recommended approach.
4. [ ] NOT STARTED — Decide canonical architecture and integration boundaries, explicitly excluding Titan.
5. [ ] NOT STARTED — Implement the smallest end-to-end collaborative OSIRIS slice using selected existing components rather than unnecessary rewrites.
6. [ ] NOT STARTED — Expand the remaining ecosystem workstreams using the same evidence and reuse process.


### 2026-12-30 — Brain memory provenance implementation (working branch)

- **Branch:** `osiris/research-integration-phase-1`.
- **Implemented:** SQLite memory provenance fields (`source`, `trust`); safe model recall limited to `auto` and `trusted`; legacy rows default to `legacy` and are excluded from model context; explicit promotion requires matching record ID and exact content.
- **Brain integration:** model-generated thoughts and fallback summaries are stored as untrusted audit records and are not recalled as facts.
- **Tests added:** `core/brain/tests/test_memory_provenance.py` covers default trust, quarantine, exact-match promotion, invalid trust tiers, and legacy database migration.
- **CI:** `core/brain/**` changes now trigger the Brain pytest job.
- **Evidence commits:** `8a9caea`, `d7b2a87`, `38ea5ee`, `2e3383c`.
- **Verification:** tests have been added but have not yet been executed in this environment. No feature is marked complete.
- **Remaining:** execute tests, add authorization/recovery coverage, and review how imported or tool-derived facts receive their trust labels.


### 2026-12-30 — Brain approval lifecycle hardening (working branch)

- **Branch:** `osiris/research-integration-phase-1`.
- **Memory trust default:** new memory entries now default to `untrusted`; callers must explicitly label a fact trusted or auto-validated before it can enter default recall.
- **Approval records:** added action scope, requester, expiry, decision actor, decision timestamp, and decision reason fields, including in-place migration of existing SQLite approval tables.
- **Approval lifecycle:** added atomic pending-to-approved/rejected decision recording; expired requests transition to `expired` and cannot be approved; repeated decisions are rejected.
- **Tests added:** trust-by-default, scoped approval decision, single-use decision, expiry rejection, invalid decision/actor, and legacy approval schema migration.
- **Evidence commits:** `0e4634d`, `e557b10`, `91858a1`.
- **Verification:** no GitHub Actions run was returned for the latest branch commit; tests have not been executed. Do not treat this as passing.
- **Security limitation:** this is a persistence/state-machine layer only. The FastAPI approval listing endpoint is not an authenticated approval interface; no approval mutation endpoint or action executor was added. A future authenticated service must verify identity, scope, expiry, and current state at execution time. Keyword detection still only creates a request and is not an enforcement boundary.


### 2026-12-30 — TypeScript assistant hard-timeout implementation (working branch)

- **Branch:** `osiris/research-integration-phase-1`.
- **Implemented:** missing shared TypeScript tool contract; hard timeout and parent-cancellation race in `ToolRegistry`; positive finite timeout validation.
- **Tests added:** non-cooperative tool timeout, parent cancellation, required-scope rejection, invalid timeout registration.
- **Evidence commits:** `e121628`, `af75ece`, `5208a86`.
- **Verification:** no GitHub Actions run was returned for the latest branch commit; tests/build not executed. No pass claimed.
- **Remaining:** inspect all tool adapters and API routes; verify TypeScript compilation; make tool cancellation cooperative and external operations idempotent; enforce all execution budget dimensions; reconcile TypeScript runtime with Python Brain.

### 2026-12-30 — Phase 0 assistant architecture findings

- Python `core/brain` and TypeScript `apps/osiris/src/assistant` both implement planning/orchestration and memory-facing functionality. Canonical Brain selection remains open.
- TypeScript runtime can use process-local in-memory stores without `DATABASE_URL`; those stores are not durable across restarts.
- Postgres task persistence, approval concurrency, device ownership authorization, and execution-time approval revalidation require further work.
- Tool timeout now bounds how long the orchestrator waits, but cannot forcibly stop a non-cooperative external side effect. Do not equate timeout with rollback.


### 2026-12-30 — TypeScript approval race and CI coverage improvements

- **Branch:** `osiris/research-integration-phase-1`.
- **Implemented:** approval resolution now uses a store-level atomic pending-state transition. PostgreSQL uses one conditional `UPDATE ... WHERE status = 'pending' RETURNING status`; expiry is evaluated in the same statement. The in-memory store mirrors the single-use state transition.
- **Orchestrator:** removed the earlier separate expiry write; concurrent callers now compete for one atomic decision and only the first pending-state transition can succeed.
- **Tests added:** concurrent approval decision test and parameterized SQL assertion for the atomic Postgres transition.
- **CI improvements:** added `npm run typecheck` (`tsc --noEmit`) and configured the OSIRIS CI job to execute it after Vitest.
- **Evidence commits:** `f0e5b43`, `0939076`, `7591ae1`, `d944026`, `8509e13`, `8ee1713`, `e65b960`, `9d4f3e6`, `36f53da`.
- **Verification:** GitHub Actions runs were observed queued for commits `e65b960` and `9d4f3e6`; completion/results have not yet been confirmed. No test or typecheck pass is claimed.
- **Remaining security gap:** atomicity prevents duplicate decisions, but does not authenticate the device or prove it belongs to the task owner. Route-level authorization and execution-time action binding remain required.


### 2026-12-30 — First CI evidence and dependency-install correction

- **Verified:** GitHub Actions run `52703063561` completed the Brain pytest job successfully (`python -m pytest core/brain/tests -q`). This confirms the Python Brain tests present at commit `8509e13` passed in CI.
- **Failure found:** the OSIRIS job failed before tests because the repository has no `package-lock.json`; `npm ci` correctly refused to run, then the fallback `npm install` failed in npm's dependency-tree processing (`Cannot read properties of null (reading 'edgesOut')`). No OSIRIS test or typecheck ran in that attempt.
- **Correction committed:** replaced the ambiguous `npm ci || npm install` step with `npm install --legacy-peer-deps --no-audit --no-fund` to avoid the current peer-dependency resolution failure. This is a pragmatic temporary install path, not a reproducible lockfile solution.
- **Evidence:** CI run `52703063561`; corrective commit `447cf72`.
- **Remaining:** generate and commit a reviewed lockfile in a controlled environment; confirm the new CI install, Vitest, and TypeScript typecheck results. Do not treat the OSIRIS job as passing yet.


### 2026-12-30 — Vitest runtime dependencies and Node engine alignment

- **CI evidence:** run `52703235421` installed dependencies successfully after the previous workflow change, then failed at Vitest startup with `ERR_MODULE_NOT_FOUND: Cannot find package 'vite'`. The TypeScript check was skipped because tests run first.
- **Root cause:** `vitest@5.1.2` requires Vite as a peer dependency (`^6.4.0 || ^7.0.0 || ^8.0.0`) and requires Node `^22.12.0 || ^24.0.0 || >=26`. The app's package manifest omitted Vite; CI was pinned to Node 20 despite several dependencies declaring Node 22/24 minimums.
- **Changes:** added Vite `^8.0.0` to OSIRIS devDependencies and moved the CI Node runtime to 24.
- **Evidence commits:** `62ddf68` (Vite dependency), `7f0a6f0` (Node 24 workflow).
- **Verification:** the run triggered by the Vite dependency commit began before the Node 24 workflow update was present. A run evaluating both changes together is still required; no OSIRIS tests/typecheck pass is claimed.
- **Next:** verify dependency install under Node 24, then resolve the first actual Vitest/typecheck errors. A committed npm lockfile remains necessary for reproducible CI.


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
 

### 2026-12-30 — OSIRIS integration verification and OI backend security gate

- **Measured inventory at commit `2cf449e`:** destination repository has 667 tracked files; `apps/osiris/` has 404 files, including 359 under `apps/osiris/src/`. The source OSIRIS tree has 811 files under `src/`; 456 source files remain untransferred. This is still a selective migration.
- **Verified CI run:** GitHub Actions `52709279615` completed successfully. `python -m pytest core/brain/tests -q`, OSIRIS `npm test --if-present`, and `npm run typecheck` all passed. The autonomous-developer and Autoearn jobs were skipped by path filters; their tests are not covered by this run.
- **Approval hardening:** atomic decision remains pending-only; missing, invalid, or expired expiry timestamps now transition to `expired`. Expiry is checked inside the same PostgreSQL conditional update; in-memory behavior matches. Tests cover invalid expiry and concurrent decisions.
- **Further safeguards:** assistant task bodies are streamed with a 32 KB cap; task listing is owner-filtered and bounded; background task errors are caught. RSS feeds are streamed with a 2 MB response cap. OI recon no longer offers self-location. The embedded token widget iframe sandbox is restricted.
- **Provider policy:** upstream requests use honest OSIRIS User-Agent strings; no residential IP spoofing. The camera proxy remains disabled rather than bypassing provider hotlink controls.
- **OI backend audit — BLOCKED pending hardening:** the source OI service is enabled by default unless `OI_DISABLED=1`; its run API can trigger paid model calls (deep mode documents up to 132 calls); run IDs alone grant access to summaries/events, and event/ask endpoints do not require the run token. `siteOrigin()` trusts forwarded host headers. The MCP server exposes `oi_predict` without a per-call human approval gate. The OI backend, MCP route, and simulation engine were deliberately not migrated or enabled. Before integration: default-disable OI, require explicit per-run spend approval, bind reads/streams/asks to run capability tokens, fix public-origin handling, and test ownership/privacy boundaries.
- **Reproducibility gap:** no committed `package-lock.json`; CI currently uses `npm install --legacy-peer-deps`. Tests/typecheck are green, but dependency resolution is not yet reproducible.
- **Next:** continue selective source migration, audit remaining Vision/OI/API modules, generate a reviewed lockfile, and complete route ownership/action-binding work. No unattended execution, production deployment, or merge is authorized.


### 2026-12-30 — API approval payload hardening

- **CI evidence:** run `52709624094` completed successfully. Both `test-osiris` and `test-brain` passed; the OSIRIS job ran npm dependency installation, Vitest, and `npm run typecheck`.
- **Approval API:** replaced unbounded `req.text()` parsing with streamed request-body enforcement capped at 8 KiB, including requests without a trustworthy `Content-Length`. Rejects non-object JSON payloads.
- **Tests added:** unauthenticated request rejection, malformed JSON, streamed oversized body, invalid decision, and valid decision dispatch.
- **Security boundary remains:** API authorization is a shared bearer-token gate, and the route supplies a fixed owner-client device identifier. This is owner-only protection, not cryptographic per-device identity or multi-user authentication. No broader device trust claim is made.
- **Verification:** new route tests await CI run `52711028538`; no pass is claimed for this new commit yet.



### 2026-12-30 — Task execution concurrency and persistence review

- **Branch head reviewed:** `a3fa8d08bc3d4b2027dc696e1a1c08a1cb2ccfa6`.
- **Implemented in the assistant runtime:** in-process singleflight for concurrent calls to the same task; terminal and approval-waiting tasks are not automatically replayed; a task containing a persisted `running` step is marked failed for manual reconciliation rather than replaying an uncertain external side effect.
- **PostgreSQL persistence:** task and step writes share one data-modifying CTE statement. The task upsert uses a monotonic version compare-and-set (`WHERE assistant_tasks.version < EXCLUDED.version`) and reports a stale-version conflict instead of overwriting newer task state. This prevents two writers based on the same task version from both committing that version.
- **Tests:** added/updated regression coverage for in-process singleflight, repeated approval-waiting invocation, failed-task replay prevention, stale-version conflict handling, and atomic task/step persistence.
- **CI evidence:** GitHub Actions run `52728673229` completed successfully for the branch head. The `test-osiris` job passed Vitest and TypeScript typecheck; `test-brain` passed pytest. `test-autonomous-dev` and `test-autoearn` were skipped by path filters.
- **Important limitation:** the in-process singleflight map is not a distributed lock. Version CAS prevents stale writes but is not a worker lease: a second process can mistake a still-running step for an abandoned one and mark the task failed. No claim/lease migration or production database migration has been added or run. A lease design needs ownership token, expiry, heartbeat, safe takeover rules, and tests for a slow live worker versus a crashed worker.
- **Remaining:** implement a persistent worker lease/CAS protocol with explicit migration documentation; add cross-worker concurrency tests; make in-memory task persistence enforce the same version semantics; retain manual reconciliation for uncertain external side effects. Token and external-request budgets are still not metered.

### 2026-12-30 — LLM usage and execution-budget audit

- **Reviewed implementations:** `apps/osiris/src/assistant/core/llm-planner.ts`, `routed-task-planner.ts`, `multi-model-router.ts`, `orchestrator.ts`, `task-types.ts`, `tool-contract.ts`, and the corresponding planner/orchestrator tests.
- **Confirmed token-metering gap:** Gemini planner reads candidate text but discards `usageMetadata`; Ollama planner types and reads only `message.content`, discarding response token counters; the OpenAI-compatible and Gemini paths in `MultiModelRouter` also return provider and text only, discarding provider usage objects. No common usage record is returned through `TaskPlanner` to the orchestrator.
- **Budget conclusion:** `maxTotalTokens` is validated and persisted but is not enforced. It must not be presented as an active hard limit. Correct implementation needs normalized provider usage (prompt, completion, total, provider/model), a planner result contract, cumulative task accounting, persistence, and deterministic behavior when a provider omits usage. Estimating tokens from text is not equivalent to provider-reported usage and must be identified separately.
- **External-request conclusion:** `ToolContext` has no shared request meter. A tool can make multiple HTTP calls internally, so counting planned tool invocations would not enforce `maxExternalRequests`. Enforcement requires a common outbound-request abstraction or explicit metering contract adopted by every external-requesting tool; direct fetch paths must be audited before claiming coverage.
- **Tool-call budget semantics:** the current planner produces one `PlannedAction` per task step and the orchestrator invokes one registered tool per step. `maxToolCallsPerStep` therefore has no meaningful multi-call execution path today. It should either be removed/deferred or given an explicit multi-call step model before implementation; do not claim it is enforced.
- **No runtime changes in this audit:** no provider response schema, planner interface, task persistence schema, or production configuration was changed. This avoids introducing a partial token counter that could be mistaken for a complete budget guard.
- **Next engineering slice:** design a backwards-compatible normalized planner usage contract and task-level usage persistence, then add provider fixture tests for Gemini, Ollama, and OpenAI-compatible responses before wiring enforcement. Separately inventory outbound HTTP calls in registered tools before implementing a shared external-request meter.


### Учёт usage планировщика (2026-12-30)

- Gemini и Ollama планировщики возвращают нормализованный usage вместе с действиями и идентификатором провайдера.
- Оркестратор валидирует счётчики как безопасные неотрицательные целые, сохраняет usage/provider в задаче до выполнения инструментов и отклоняет план, если известный total превышает `maxTotalTokens`.
- Usage хранится в существующем JSONB поле `assistant_tasks.budget` под внутренними ключами `_osirisLlmUsage` и `_osirisLlmProvider`; при чтении эти ключи отделяются от публичного ExecutionBudget. Новая миграция не требуется, но обновление поля budget в upsert обязательно.
- Тесты покрывают извлечение usage из обоих провайдеров, отказ при превышении лимита и сериализацию данных в SQL параметр.
- Ограничение: пока измеряется один планировочный LLM-вызов на задачу. Нет общего счётчика для повторных/последующих LLM-вызовов или внешних HTTP-запросов внутри инструментов. Если провайдер не прислал usage, токенный лимит не может быть подтверждён. Это не полный usage/budget enforcement.

### Task-scoped outbound request budget contract (2026-12-30)

- Добавлен `ExternalRequestBudget` в `ToolContext`: инструмент резервирует один запрос через `tryConsume()` непосредственно перед каждым outbound HTTP/API вызовом; `used` и `remaining` отражают общий бюджет задачи.
- Оркестратор создаёт общий счётчик на задачу, запрещает резервирование после отмены или исчерпания `maxExternalRequests` и сохраняет число использованных резервов в JSONB `assistant_tasks.budget` под `_osirisExternalRequestsUsed`.
- Добавлены тесты для многократного потребления резерва одним инструментом, отказа до начала запроса при исчерпании и восстановления сохранённого счётчика.
- **Это ещё не универсальный сетевой перехватчик.** Контракт кооперативный: каждый инструмент должен вызывать `tryConsume()` перед каждым сетевым запросом. Существующие RSS/Telegram/прочие адаптеры не автоматически ограничены, пока не мигрированы. Запрос, начатый после резерва, но прерванный процессом до сохранения задачи, может не попасть в durable счётчик; строгая crash-safe квота требует атомарного резервирования в БД или lease/token protocol.
- CI run `52774676851` обнаружил TypeScript ошибку в декодировании budget; исправлена типизация. Итоговый CI для последующих исправлений и тестов ожидается.
