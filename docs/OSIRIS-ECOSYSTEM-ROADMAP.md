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
- [ ] NOT STARTED — Integrate Autoearn, All_source, OSIRIS-Ultimate, OSIRIS-BRIDGE, autonomous developer, Osirisa, RSLN, and TitanOS according to documented boundaries.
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
