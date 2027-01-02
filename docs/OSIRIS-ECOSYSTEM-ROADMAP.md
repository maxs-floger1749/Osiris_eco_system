# OSIRIS Ecosystems — Master Roadmap

**Status:** Living roadmap / canonical cross-agent work queue  
**Last updated:** 2027-01-01  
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
- [ ] NOT STARTED — Add tests for memory consistency, access control, and recovery.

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
- [ ] NOT STARTED — Integrate and reconcile OSIRIS, Autoearn, All_source, OSIRIS-Ultimate, OSIRIS-BRIDGE, autonomous developer, Osirisa, RSLN, and TITAN as separately owned project domains under the shared OSIRIS ecosystem contracts; preserve source-repository provenance and do not flatten independent projects into one codebase.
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
- [ ] NOT STARTED — Audit `core/brain/`, `apps/osiris/src/assistant/`, `assistant-runtime.ts`, model integrations, memory stores, and approval code.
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


### 2026-12-30 — Reuse-first strategy confirmed

The owner directed that OSIRIS should not be built entirely from scratch where suitable existing open-source components can be adapted. This is a reuse-first strategy, subject to license compatibility, attribution, security review, maintenance health, and integration tests. Superficial renaming to conceal copied code or evade license obligations is prohibited.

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
- [ ] NOT STARTED — Treat TITAN as a separate OSINT/analysis project domain with its own repository, lifecycle, permissions and integration contract; do not merge its full source tree into OSIRIS without a separately reviewed migration decision.

### 2027-01-01 — TITAN and RSLN added to the OSIRIS ecosystem scope

The owner clarified that TITAN and RSLN are to be brought under the overall OSIRIS Ecosystem direction so that OSIRIS Brain can coordinate work across them and OpenHands can develop each project in isolated branches. This does not mean moving their repositories into the monorepo immediately or granting agents direct write access to `main`.

- **TITAN** remains a separately maintained project in `maxs-floger1749/TitanOS`. Its intended domain is OSINT and analytical workflows using open-source information. The owner has described a future connection to OSIRIS; the exact integration boundary, allowed data sources, operational limits and interface remain to be specified. Treat the project as a future ecosystem domain, not as an already integrated component. Do not assume or import any sensitive operational capability from the concept document without an explicit, safe and lawful scope review.
- **RSLN** remains a separately maintained project in `maxs-floger1749/RSLN`. The concept document describes it as a cryptographic subsystem, currently a key-manager prototype, with planned work around HKDF, AES-256-GCM, key epochs and Shamir secret sharing. Its wider intended scope includes password/secret management and protection of files and communications; these are goals to validate, not claims of current implementation.
- **OSIRIS Brain** is the cross-project coordinator: it should maintain project context, plan and delegate bounded tasks, invoke approved development tools such as OpenHands, collect evidence, and report progress across OSIRIS, TITAN and RSLN. It does not need to own or merge all source code.
- **Repository workflow:** each project keeps its own repository and protected `main`; OpenHands and other agents work on dedicated feature branches and submit PRs. Integration into OSIRIS is via documented APIs/contracts and reviewed adapters. No automatic merge or direct main-branch write is authorized by this decision.

#### New workstream — TITAN project coordination and integration
- [ ] NOT STARTED — Read-only inventory of `maxs-floger1749/TitanOS`: default branch, active branches, open PRs, README, architecture, modules, tests, license and dependency state.
- [ ] NOT STARTED — Confirm the owner's intended TITAN scope and explicitly document permitted OSINT sources, collection limits, privacy constraints and prohibited capabilities.
- [ ] NOT STARTED — Define a stable project interface for Brain coordination: project manifest, task intake, status/evidence reporting and artifact references.
- [ ] NOT STARTED — Define a safe OSIRIS↔TITAN integration contract (API/events/data schema/authentication) without coupling Brain to TITAN internals.
- [ ] NOT STARTED — Create a branch/PR operating protocol for TITAN agents; protect `main` and require CI plus review before merge.
- [ ] NOT STARTED — Build and validate one bounded, non-sensitive OSINT workflow with provenance, source timestamps, confidence and reproducible output.
- [ ] NOT STARTED — Add integration tests and failure/permission tests before enabling Brain to dispatch TITAN work.

#### New workstream — RSLN cryptographic platform
- [ ] NOT STARTED — Read-only inventory of `maxs-floger1749/RSLN`: source layout, branches, PRs, dependencies, license, tests and current crypto implementation.
- [ ] NOT STARTED — Establish threat model and distinguish password verification (one-way password hashing) from recoverable encrypted secrets, data-encryption keys and device credentials.
- [ ] NOT STARTED — Review the existing PBKDF2/HMAC prototype and document parameter choices, key derivation boundaries and known limitations.
- [ ] NOT STARTED — Specify and test HKDF-based domain-separated key derivation, authenticated encryption (AES-256-GCM), nonce uniqueness, key versioning/epochs and rotation.
- [ ] NOT STARTED — Evaluate Shamir recovery design, threshold policy, backup handling and recovery drills; never imply that splitting a key alone guarantees secure recovery.
- [ ] NOT STARTED — Define vault format, metadata/versioning, access control, audit trail, backup/export and secure deletion behavior.
- [ ] NOT STARTED — Define a least-privilege RSLN API/CLI contract so OSIRIS and TITAN request approved operations without receiving master keys.
- [ ] NOT STARTED — Add independent cryptographic test vectors, negative tests, tamper tests, dependency review and security review before production use.
- [ ] NOT STARTED — Maintain RSLN in its own repository and branch/PR workflow; integrate through a reviewed adapter only after the contract is stable.

#### New workstream — Brain-led multi-repository development
- [ ] NOT STARTED — Define a project registry for OSIRIS, TITAN and RSLN with repository URL, default branch, allowed paths, owner, build/test commands and permission profile.
- [ ] NOT STARTED — Define provider-neutral executor adapter(s), initially including OpenHands, with explicit per-task repository and branch scope.
- [ ] NOT STARTED — Require isolated feature branches, bounded workspaces, no direct agent writes to `main`, and PR-based delivery.
- [ ] NOT STARTED — Add cross-repository task graph, dependency tracking, shared decision log and project-specific persistent context.
- [ ] NOT STARTED — Add PR/diff/CI evidence collection, overlap detection, conflict reporting and human approval gates for merges.
- [ ] NOT STARTED — Add resumable long-running task orchestration, budget/time limits, cancellation, retries and audit logs.
- [ ] NOT STARTED — Validate that a Brain task can dispatch one bounded change to each of two projects and report verified outcomes without merging either PR.

### 2027-01-01 — Updated immediate execution order

1. [ ] NOT STARTED — Complete a source-code-level audit of the owner's allowed OSIRIS, Autoearn, RSLN, OSIRIS-Ultimate, OSIRIS-AUTONOMOUS-DEVELOPER, OSIRIS-BRIDGE, All_source and Osirisa repositories, respecting all source restrictions.
2. [ ] NOT STARTED — Expand the open-source candidate register and perform due diligence on the strongest candidates.
3. [ ] NOT STARTED — Produce a feature-by-feature reuse matrix: existing owner code vs external candidate vs gap vs recommended approach.
4. [ ] NOT STARTED — Decide canonical architecture and integration boundaries, explicitly excluding Titan.
5. [ ] NOT STARTED — Implement the smallest end-to-end collaborative OSIRIS slice using selected existing components rather than unnecessary rewrites.
6. [ ] NOT STARTED — Expand the remaining ecosystem workstreams using the same evidence and reuse process.


### 2027-01-01 — Reconciliation with owner concept document OSIRIS v0.2

**Source reviewed:** `OSIRIS_concept_roadmap_v0.2.docx` (four pages; sections 1–6).  
**Repository baseline:** `feat/brain-deploy-android-sync`, tree at commit `cc6a7b65728fb3c241a106cb5254c17e9620e25c`.  
**Canonical destination:** this file, `docs/OSIRIS-ECOSYSTEM-ROADMAP.md`.  
**Review scope:** repository tree plus the canonical roadmap, product charter, agent instructions, migration/source maps, OSIRIS master/robotics roadmaps, Android/PC voice architecture, Device Lab, EVA wearable architecture, and the roadmap comparison/integration notes. This was a documentation and repository-structure reconciliation, not a line-by-line audit or test of every source file.

The concept document is treated as an input describing the owner's intended direction, not as evidence that its components exist or are approved to override the current product charter. The existing workstreams A–M already cover most of its broad capability goals. The following mapping makes the relationship and unresolved gaps explicit.

| Concept v0.2 item | Existing roadmap / repository location | Reconciliation and remaining work |
|---|---|---|
| OSIRIS Core, local + cloud-assisted models, RAG | A, B; `core/brain/`; `apps/osiris/src/assistant/`; model-router docs | Covered at ecosystem level. Add explicit small-model resource benchmarks, retrieval evaluation, offline degradation, and one canonical Brain/memory decision. Cloud API is an optional provider, not a training dependency. |
| Offline Russian voice, wake word, STT, TTS | G; `apps/osiris/docs/ARCHITECTURE_ANDROID_PC_VOICE.md` | Covered but not sufficiently acceptance-tested. Add Russian-language offline benchmark, wake-word false-accept/false-reject tests, latency/RAM/CPU targets, microphone privacy indicator, push-to-talk fallback, and text fallback. The current Android/PC architecture also describes remote STT providers; it must not be represented as offline until a local provider is tested. |
| Board/component vision and soldering instructions | F, E, G; OSIRIS Build / Workshop references | Missing as a distinct acceptance-tested capability. Add a camera-to-guidance vertical slice: a small labelled component dataset, confidence/unknown handling, board/component detection, step-by-step sourced instructions, and human confirmation. Do not claim AR glasses support before a real device prototype is validated. |
| Persistent personal/project memory and local vector search | A, D | Covered in intent; canonical store, embedding/index lifecycle, retention, deletion, export, access boundaries, and recovery remain unresolved. Avoid creating a second memory system before comparing existing stores. |
| Planning, code execution sandbox, document search | A, D, L; autonomous-developer and Brain modules | Covered broadly. Add explicit sandbox isolation, resource/network limits, artifact provenance, cancellation, reproducible test reports, and permission tests before any agent can execute code. |
| Watch telemetry, training and recovery context | I; `apps/osiris/docs/eva-health-wearables-architecture.md` | Covered by Fitness Intelligence and EVA. Add data provenance, freshness, units, missing-data behavior, consent scopes, and a scheduling policy that treats recovery suggestions as optional context rather than overriding user priorities. No diagnosis or medication guidance. |
| Device-to-device communication and reliable messaging | H, J; `platform/osiris-bridge/` and Device Lab | Covered in part. Add a versioned message envelope, authenticated peer identity, replay protection, monotonic sequence/epoch handling, delivery acknowledgement, bounded retry, expiry, offline queue, key rotation, and revocation tests. Do not assume radio transport is secure merely because the payload is encrypted. |
| RSLN cryptography: HKDF, AES-GCM, Shamir, key epochs | L, M; `platform/rsln/` | Existing RSLN is a partial imported module, not evidence that the proposed end-to-end protocol is implemented or reviewed. Audit primitives and threat model before adoption; use maintained libraries and standard constructions. Add nonce uniqueness, key separation, authenticated metadata, recovery/rotation tests, and independent review. Shamir shares are for recovery/escrow design, not a substitute for authentication or access control. |
| Radio link / GNU Radio / signal measurements | E, F, J | Not a general ecosystem blocker. A narrowly scoped, lawful communications research track may measure link quality, throughput, error rate and resilience using simulated or controlled benign test signals. Do not add interception, jamming, electronic-warfare, targeting or operational military capabilities. |
| TITAN OS / OSINT package | C and existing `apps/osiris/` | **Not adopted.** The current Charter and AGENTS.md explicitly exclude TitanOS/Titan from OSIRIS. Existing OSIRIS is a separate OSINT dashboard; retain its own provenance and boundaries. Do not reintroduce Titan names, code, dependencies or platform architecture. |
| ARES = TITAN OS + OSIRIS Core | Product charter and platform boundaries | **Not adopted as written.** It depends on the explicitly excluded Titan platform and conflates distinct modules. Any future umbrella name or packaging decision requires a separate owner decision and must preserve the Charter's exclusions. |
| Drone swarm, radio payloads, REB/RTR and signal interception | J; `apps/osiris/docs/robotics-platform-roadmap.md` | The current robotics roadmap is limited to lawful civilian/research platforms and safety-supervised operation. Keep robotics work to simulation, inspection, mapping, education, safe telemetry and authenticated non-harmful control. Do not add electronic-warfare, signal interception, weapon payload, targeting, pursuit or harmful interception functions. |
| Glasses, watches, phone, earbuds, rings and other wearables | G, H, I; EVA and Android/PC architecture | Broadly represented, but device-specific adapters, compatibility matrix, consent, background lifecycle, offline behavior and end-to-end tests remain. Prioritize phone/PC vertical slice, then one supported wearable; glasses/ring remain exploratory until hardware/API access is verified. |
| Smart-home interfaces | H, L | Missing as an explicit integration target. Add an opt-in adapter with device allowlist, read/write scopes, local-first operation, audit, safe defaults and fresh approval for locks, heating, alarms or other consequential controls. |
| Offline operation without Python on target devices | B, G, H, M | Add packaging/runtime acceptance criteria per platform: supported OS/CPU, model and asset sizes, memory budget, install/upgrade/rollback, signed artifacts, and operation when the server/network is unavailable. A Python-free client does not mean the whole ecosystem has no Python services. |
| Kill switch / ARES deactivation | L, J | Add a deterministic, independently enforced emergency-stop and agent-disable design. A language model or ordinary agent must not be able to invoke, suppress, reset or override the safety stop. Define separate authenticated operator authority, physical stop where applicable, audit, safe-state behavior and recovery procedure. |
| Steganography / hidden RSLN container | L | Not a foundational security milestone. Defer until core encryption, authentication, key lifecycle, threat model and independent review are complete. Steganography does not provide confidentiality or integrity and must not be used to conceal harmful activity or evade monitoring. |
| Long-horizon speculative topics (new-physics reactor, cognitive effects of music, accelerated thinking) | F, E | Keep as research questions only, with testable hypotheses, evidence standards, ethics and safety review. Do not place speculative outcomes on the critical implementation path or present them as established capabilities. |

#### Additional acceptance criteria added to the existing workstreams

- **A / D — Brain and project memory:** define a single canonical memory API; store project state and provenance; test retrieval quality, conflict resolution, retention, export/deletion, authorization and crash recovery.
- **B / G — Offline model and voice:** publish a reproducible device benchmark (model, quantization, hardware, RAM, cold-start, tokens/second, Russian task quality, STT/TTS latency); define a tested offline mode and a clear online-provider boundary.
- **F / E — Visual technical assistance:** evaluate component recognition on held-out board images; expose confidence and abstain when uncertain; link instructions to reviewed source material; require user confirmation before consequential physical work.
- **H / L — Messaging and device security:** test replay, duplicate, reorder, stale epoch, revoked device, clock drift, reconnect and key-rotation cases; use authenticated encryption with unique nonces and explicit peer authorization.
- **I — Health-aware scheduling:** use opt-in, quality-labelled wearable observations; allow the user to set work/deadline priority; provide explainable, non-diagnostic suggestions and never silently reschedule critical tasks based on a single sensor value.
- **L / J — Emergency and physical safety:** keep emergency stop outside the agent permission graph; require independent deterministic enforcement, fail-safe behavior and human-controlled reset; do not permit remote or model-driven bypass.
- **H — Smart-home integration:** add scoped adapters and per-device approval policies; default to read-only until write actions are separately reviewed and authorized.
- **M — Build and deployment:** document target-specific runtime requirements, signed packages, update/rollback and offline installation; verify on actual target hardware before marking platform compatibility complete.

#### Dependency-aware ordering refinement

The concept's six stages are retained as historical source context, not copied as the delivery sequence: they put cryptography, radio, OSINT and steganography ahead of the shared platform contracts and safety foundation. The canonical dependency-aware phases in section 9 remain authoritative. Refine execution within those phases as follows:

1. Complete Phase 0 inventory, source provenance, build/test baselines and canonical Brain/memory comparison.
2. Establish Phase 1 identity, task/event contracts, authenticated APIs, approval ledger, audit and sandbox boundaries.
3. Deliver one text-first project vertical slice with durable memory, provider-neutral routing and resumable bounded tasks.
4. Add Android/PC synchronization and a tested local Russian voice path, keeping text available.
5. Add RAG/document search and visual component-assistance prototype with confidence/abstention.
6. Add opt-in wearable/fitness timeline and health-aware scheduling after privacy and data-quality controls.
7. Add controlled communications research and robotics digital twins; hardware actuation remains separately gated.
8. Add smart-home and further wearable/device adapters only after the same authentication, consent, audit and rollback contracts are proven.
9. Defer steganography and speculative research from the critical path.

No status in workstreams A–M is changed to COMPLETE by this reconciliation. Existing code presence, documentation, a prior commit, or tests for unrelated contracts do not establish end-to-end capability. The current branch's recent Brain/Android work should be recorded against the exact modules and tests it verifies in a separate evidence-based status update after the relevant files and CI results are reviewed.

### 2027-01-01 — Concept v0.2 reconciliation recorded
The concept's safe, compatible capabilities are mapped to existing workstreams and acceptance criteria above. Charter-level exclusions (TitanOS/Titan and harmful electronic-warfare or weaponized robotics scope) remain in force. This entry records planning alignment only; it is not an implementation or test-completion claim.
