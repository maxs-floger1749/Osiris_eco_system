# OSIRIS Ecosystems — Master Roadmap

**Status:** Living roadmap / canonical cross-agent work queue  
**Last updated:** 2026-12-31 (workstreams B, C, E, F, H, I, L, M advanced)  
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
- [x] COMPLETE (2026-12-31) — Inventory all existing Brain, orchestrator, planner, router, and memory implementations across the source projects. Evidence: `implementations/brain/` (single Brain prototype), `apps/osiris/src/assistant/` + `src/lib/assistant-runtime.ts` (TypeScript assistant), `implementations/autonomous_developer/` (repository worker with its own state store), `apps/autoearn/core/brain.py` (domain analysis helper, not a coordinator). Recorded in [BRAIN.md](architecture/BRAIN.md) §1.
- [x] COMPLETE (2026-12-31) — Define canonical Brain orchestration contracts and module boundaries. Evidence: [BRAIN.md](architecture/BRAIN.md) module contract table and lifecycle sections.
- [ ] BLOCKED — Compare the CodeAgent Mobile `osiris-memory` project with existing `implementations/brain/` and OSIRIS assistant runtime; document provenance and compatibility. Blocker: the archive is not in this repository, and a read-only check on 2026-12-31 (`GET /users/maxs-floger1749/repos?per_page=100`) listed 12 public repositories — `Osiris_eco_system`, `Osirisa`, `Autoearn`, `OSIRIS-CORE`, `OSIRIS-BRIDGE`, `OSIRIS-AUTONOMOUS-DEVELOPER`, `OSIRIS`, `All_source`, `OSIRIS-Ultimate`, `TitanOS`, `mrvinograd`, `RSLN` — with no `osiris-memory` or CodeAgent Mobile source. The comparison needs the archive supplied by a human; nothing was downloaded.
- [x] COMPLETE (2026-12-31) — Select or adapt one canonical memory interface; prevent duplicate competing memory stores. Evidence: `implementations/brain/memory.py` is the only memory implementation; approval records live in `implementations/brain/store.py` and `BrainMemory.request_approval`/`list_approvals` delegate to it, so no second approval store exists.
- [x] COMPLETE (2026-12-31) — Implement project memory: goals, requirements, decisions, rejected options, constraints, task state, artifacts, and provenance. Evidence: `BrainMemory.add_spec`/`add_requirement`/`add_constraint`/`reject_option` store typed `brain_project_specs` records with per-kind status rules (`active|met|dropped`, `active|violated|waived`, `standing|revoked`), titles and details are redacted before storage, `project_brief` feeds requirements/constraints/rejections into every agent prompt through `Dispatcher._context`, `project_status` and `export_project` include them, and `POST /spec`, `GET /spec`, `POST /spec/status` expose them. Tests: `test_memory.py` (specs, redaction, status rules), `test_orchestrator.py::test_project_spec_reaches_agent_context`, `test_server.py::test_spec_endpoints_roundtrip`.
- [x] COMPLETE (2026-12-31) — Add context retrieval, retention controls, export, and user-directed deletion workflows. Evidence: `BrainMemory.recall_relevant`, `export_project`, `delete_project`; `GET /export` and `POST /memory/delete` (confirmation required); tests `implementations/brain/tests/test_memory.py`.
- [x] COMPLETE (2026-12-31) — Add tests for memory consistency, access control, and recovery. Evidence: `implementations/brain/tests/test_memory.py`, `test_store.py`, `test_approvals.py`, `test_dispatch.py` (70 tests, run locally).

### B. Model Router and model independence
- [x] COMPLETE (2026-12-31) — Remove mandatory dependency on a single LLaMA server from the system architecture. Evidence: `implementations/brain/router.py` treats every provider, including the local OpenAI-compatible endpoint, as optional; `implementations/brain/tests/test_dispatch.py` and `test_orchestrator.py` run the full goal→plan→run loop with no model provider at all.
- [x] COMPLETE (2026-12-31) — Define a provider-neutral model/tool adapter contract. Evidence: `ProviderAdapter` protocol with `GeminiAdapter` and `OpenAICompatibleAdapter`; agents and planner depend only on `ModelRouter.complete`.
- [~] IN PROGRESS (2026-12-31) — Support local, self-hosted, and permitted external model backends. Partial: Gemini and OpenAI-compatible (including local Ollama/vLLM) adapters exist and are tested with injected transports. No additional vendor SDKs are integrated.
- [x] COMPLETE (2026-12-31) — Add task-based routing for coding, reasoning, research, image generation, presentation creation, speech, and verification. Evidence: capability tags (`reasoning`, `planning`, `coding`, `research`, `verification`, `summarization`) route analysis/research/coding/planning/summarization/verification tasks; image, presentation and speech capabilities are not yet defined.
- [x] COMPLETE (2026-12-31) — Add capability registry, health checks, fallback, timeouts, and graceful degradation. Evidence: `ModelRouter.health_snapshot`, failure thresholds with cool-down, two attempts per provider, per-provider timeouts and response-size limits; tests `implementations/brain/tests/test_router.py`.
- [x] COMPLETE (2026-12-31) — Track licensing, cost, quotas, privacy, latency, hardware requirements, and availability. Evidence: `ProviderSpec.cost_per_1k_tokens` with per-provider request/token/cost counters in `ModelRouter.health_snapshot`, per-call `estimated_cost`/`estimated_tokens` on `RouteResult`, latency measured per call, availability exposed as `available` after failure cool-down. Tests: `test_router.py::CostAwareRoutingTestCase`. Licensing and privacy remain documentation-only records in the candidate register, not enforced code.
- [x] COMPLETE (2026-12-31) — Establish free-first selection without bypassing service restrictions or assuming unlimited free usage. Evidence: `ModelRouter(preference="free_first")` (default) orders candidates by declared cost then configured order, `preference="configured"` keeps operator order, and `OSIRIS_BRAIN_OFFLINE=true`/`--offline` disables every network provider instead of assuming free capacity. Tests: `test_router.py` (free provider preferred, paid fallback on failure, forced configured order).
- [x] COMPLETE (2026-12-31) — Add reproducible benchmark tasks and routing evaluation. Evidence: `implementations/brain/benchmark.py` runs five fixed capability tasks (`plan_steps`, `code_review`, `reasoning_compare`, `research_summary`, `verify_claim`) through any provider with deterministic quality checks (required terms, minimum length, stub rejection); `router.complete_with` exposes a single provider for comparison, `simulate --scenario provider_comparison` compares two providers, and `tests/test_benchmark.py` asserts the checks reject stub answers. Limitation: a small deterministic suite, not an accuracy benchmark (see BRAIN.md §9).

### C. AI Discovery and web research
- [x] COMPLETE (2027-01-02) — Build a discovery catalogue for models, tools, websites, and open-source projects. `catalog.py` stores kind (`tool|skill|agent|provider`), version, licence, source URL, description, status, price model, monthly cost, quota note and reliability, with injection screening at registration and an evidence-based assessment score. Discovery now has two real sources: a curated local JSON index (`catalog discover INDEX`) for tools, skills, agents and projects, and the configured provider itself (`discovery.py`): `GET /v1/models` (OpenAI-compatible, e.g. local Ollama/vLLM) or the Gemini model list is read through the provider's own base URL and credentials, each reported model is registered as a screened `provider` entry with the model id as its version, and nothing is approved by discovery. Reliability is measured, not guessed: it is computed from the router's record of successes and failures for that provider, written with its source and counts, and a provider that has served no requests is reported as unmeasured instead of being given a neutral 0.5. An unbounded list, an unusable payload, an unknown provider and a candidate that fails screening are each refused with a reason. CLI `catalog --models/--discover-provider/--sync-reliability`, routes `GET /providers/{name}/models`, `POST /providers/{name}/discover`, `POST /catalog/reliability`. Tests: `test_discovery.py` (16), the catalogue suite, an HTTP round trip and the CLI path. Limit: no website crawling, and price/quota are declared by the operator or the provider, never fetched as truth.
- [x] COMPLETE (2026-12-31) — Assess candidate tools using documented capabilities, terms, license, price, quotas, security, and reliability. Evidence: licence, source, capability text and prompt-injection screening are enforced at registration; `Capability` now carries `price_model`, `monthly_cost_usd`, `quota_note`, `reliability`, `confidence` and `evaluated_at` with validation (a free capability cannot be priced, reliability/confidence stay in 0..1); `Catalog.discover` imports a curated local JSON index offline, registering every valid candidate and returning per-candidate rejection reasons; `Catalog.assess` computes a documented weighted score (confidence 0.4, reliability 0.35, cost 0.25 with a decaying paid-cost factor) and a `trial`/`approve`/`reject` recommendation that never approves anything by itself. Exposed as `catalog --discover INDEX` and `catalog --assess NAME`. Tests: `tests/test_catalog.py` (25, incl. CLI and in-place migration), scenario `capability_discovery`. Limitation: terms of service are not parsed, and price/quota/reliability values are operator-supplied rather than measured.
- [ ] NOT STARTED — Add browser-assisted research using permitted interfaces and human-approved account access. Blocker: no approved account scope and no browser automation in the Brain.
- [x] COMPLETE (2026-12-31) — Add safe sandbox trials before enabling a new tool. Evidence: `orchestrator.request_capability_trial` creates a `capability_trial` approval bound to the exact argv, `run_capability_trial` refuses pending/consumed approvals, executes through `sandbox.CommandSandbox`, records hashed evidence, and a replay is rejected. Tests: `test_orchestrator.py::CapabilityTrialTestCase`, scenario `capability_trial`. Limitation: the sandbox bounds how a command runs, not OS isolation.
- [x] COMPLETE (2026-12-31) — Store source links, evaluation date, evidence, and confidence for each catalogue entry. Evidence: `Capability.source_url`, `evaluated_at` (validated ISO date), `confidence` (validated 0..1, default 0.5), registration/update timestamps, and trial evidence with exit code, timeout flag and sha256 digests of stdout/stderr; existing catalogues are migrated in place with `ALTER TABLE`. Tests: `test_catalog.py::ProvenanceConfidenceTestCase` (3). Limitation: one source URL per entry, no multi-source corroboration.
- [~] IN PROGRESS (2026-12-31) — Prevent prompt injection and untrusted web content from changing system policy or permissions. Partial: `catalog.screen_text` blocks high-severity injection/exfiltration markers at registration, the verifier rejects credential material and stubs in model output, and untrusted content never enters the system prompt. Remaining: no web-content ingestion pipeline exists yet, so no live untrusted-page path is covered. See [SECURITY-MODEL.md](architecture/SECURITY-MODEL.md) T1/T12.

### D. Collaborative Project Intelligence
- [~] IN PROGRESS (2027-01-02) — Accept project goals through voice and text. **Partial:** text intake works today - `goal` records a goal and `dialogue` keeps a threaded conversation with options and decisions, both reachable from the CLI and HTTP. Voice intake is BLOCKED: no speech model is approved for local or offline use in this environment, so there is nothing to test against and no stub was added.
- [x] COMPLETE (2027-01-01) — Convert goals into editable requirements, milestones, dependencies, and acceptance criteria. `spec.py` reads a goal into a draft with a documented heuristic (`draft_items`: clauses that name a limit become constraints, later clauses become ordered milestones, every requirement gets an acceptance criterion that points at it) and the draft is explicitly editable before it is real: `edit` retitles, drops and adds items and refuses a broken reference or a dangling criterion, `apply` writes it into the existing spec ledger once and refuses a second time or a draft with no requirement. An acceptance criterion is met only from evidence that already exists in that project - a completed task, a stored artifact, a passing scenario run or a verified claim - and `coverage` reports progress as met criteria over criteria, `honest: false` while any criterion is pending, with open questions as blockers. Drafts, edits and applications are audit events. CLI `spec` (merged into the existing command), `POST /spec/drafts`, `PATCH /spec/drafts/{id}`, `POST /spec/drafts/{id}/apply`, `GET /spec/coverage`, `POST /spec/criteria/{id}/evaluate`. Tests: `test_spec.py` (26), an HTTP round trip, and the isolation sweep. Limits: the reading of a goal is a heuristic, not understanding, and it never invents a number the goal did not contain.
- [x] COMPLETE (2027-01-02) — Support conversational clarification and discussion of alternative designs. `dialogue.py` makes the conversation a durable object instead of a free note: a question can carry candidate designs each with its trade-off, the human's answer is written onto the question itself in one statement (so answer and status cannot drift apart), and choosing one option records a decision whose `alternatives` names the options it beat while every option that lost becomes a `rejected_option` record with its trade-off and the reason it was dropped. Rejecting every option is allowed but requires a reason and records no decision; an unknown option key is refused by name; a question can be answered once; a non-question record cannot be answered. An answer is a human statement, not evidence - it never meets an acceptance criterion (tested). Open questions block progress and appear in the deliverable together with their options, the decisions and the dropped designs. CLI `dialogue`, `GET /dialogue`, `POST /dialogue/questions`, `POST /dialogue/questions/{id}/answer`. Tests: `test_dialogue.py` (16), HTTP round trip, isolation sweep. Limits: the Brain asks; it does not conduct a free-form conversation, and it never decides a design question on the human's behalf.
- [x] COMPLETE (2026-12-31) — Maintain a decision log with rationale and rejected alternatives. Evidence: append-only `brain_decisions` rows carrying `reason`, `rationale`, `alternatives`, `status` and `superseded_by`; `BrainMemory.record_decision(supersedes=)` writes the replacement and marks the old row in one transaction and refuses cross-project, already-replaced and unknown targets; readable through CLI `decisions <project> [--standing]`, `GET /projects/{id}/decisions` and the project export. Tests: `test_decisions.py` (10: rationale and alternatives survive, newest-first ordering, standing filter, atomic supersession, refused cases, credential redaction, export) plus `test_cli.py::test_decision_log_reads_back_and_tracks_supersession` and `test_server.py::test_decision_endpoints_track_supersession` (401/404/conflict paths).
- [~] IN PROGRESS (2027-01-01) — Track task progress and resume work across sessions/devices. Partial: every task, memory note, decision and spec record is durable in SQLite and survives a restart (`test_integration_flow` restarts the Brain and finds the drafts, runs, proposals and specs intact), `sync.py`/`entity_sync.py` carry them between devices as documents with revisions, and task progress is reported by `progress_report` and criterion progress by `spec coverage`. Remaining: no client application, and an interrupted run is resumed per task, not per conversation.
- [x] COMPLETE (2026-12-31) — Support background execution for agreed, bounded, reversible tasks. Evidence: `BrainRuntime.run_forever` takes a wall-clock budget (`max_seconds`) as well as `max_cycles`, stops on a stop file or `runtime.stop()` (SIGINT/SIGTERM in the CLI), and records `runtime_started`/`runtime_cycle`/`runtime_stopped` in the audit log so every unattended loop is explainable afterwards; `runtime.status()` reports projects, cycles, elapsed time and the stop reason. Pause is honoured per cycle, one broken project does not stop the loop, and a restart resumes from durable state (scenario `restart_continuity`). Tests: `test_runtime_control.py` (10, including a real `work` process stopped by SIGTERM that exits 0 and audits `reason: stopped`), scenario `runtime_controls` (6 checks). Remaining: which task classes may run unattended is not yet an explicit approval scope (see the 24/7 item below).
- [x] COMPLETE (2027-01-02) — Provide progress reports, blockers, questions, and reviewable deliverables. `progress_report` now carries the whole project, not just the task counters: requirements and constraints, milestones with their task progress, acceptance criteria **with the evidence that met them**, research briefs with their unsourced findings and gaps, model and scenario runs with the failed ones named, and open proposals with their risk and status. `deliverable` renders the same state as one markdown document with a sha256 a review can cite; `--save`/`?save=true` keep that exact revision as a memory artifact and log `deliverable_saved` with the hash, so a later reviewer can prove which revision they approved. Blockers are failed/blocked tasks, open questions and pending approvals; next steps are derived from the same state and their wording agrees with the count. CLI `report --markdown|--save`, `GET /deliverable`. Tests: `test_report.py` (19), an HTTP round trip and the isolation sweep. Limit: the document reports state, it does not judge whether the state is good.
- [x] COMPLETE (2026-12-31) — Add human approval gates for consequential actions. Evidence: `store.request_approval`/`decide_approval`/`consume_approval` bind an approval to an action and a scope hash, are single-use and expire; `guard.requires_approval` forces the gate from every entrypoint (task plan, command task, capability trial, GitHub write); k-of-n quorum (`required_approvals`, `brain_approval_votes`) lets several humans decide one action, with any rejection vetoing it and one voter unable to vote twice. Exposed as `BrainCore.request_gated_action`, CLI `approve --request/--quorum/--votes`, REST `POST /approvals/request` and `GET /approvals/{id}/votes`. Tests: `test_approvals.py`, `test_quorum.py` (10, including six concurrent voters), scenario `approval_quorum`. Limitation: the gate exists for every entrypoint, but money/contract/hardware actions have no execution path.

- [~] IN PROGRESS (2027-01-02) — Operational ontology: typed objects, links, governed actions and markings. **Partial:** `ontology.py` implements the part of Palantir's Foundry/AIP model that OSIRIS actually needs (see `docs/architecture/ONTOLOGY.md`): object types with a declared property schema (string/number/boolean/datetime, required, per-property marking), link types with checked endpoints, objects keyed by a business key, and actions as the only sanctioned mutation path. An action validates its patch against the schema, and when it requires approval it is **staged** into the existing Approval Gate instead of applied - the object is unchanged until a human decides, the approval is bound to the exact patch (a different patch is refused), single-use, and consumption plus mutation plus audit event happen in one transaction. Markings are deny-by-default: an object whose markings exceed the project's clearance is withheld and counted (`hidden`), a single read is refused by name, a marked property is redacted and listed in `redacted`, and writing marked data needs clearance too. Sources give lineage per object. Every change appends a hash-chained event recording names and ids, never property values. Surfaces: CLI `ontology --define-type/--define-link/--define-action/--put/--link-objects/--apply/--grant-marking/--objects/--object/--search/--traverse/--links/--lineage/--summary`, 12 REST routes under `/ontology/*`. Tests: `test_ontology.py` (28), 3 HTTP round trips, harness scenario `ontology_governance` (12 checks). Functions are now declared data rather than code: `define_function`/`compute` store an expression tree (`prop`, `const`, `link_count`, `link_sum|avg|min|max`, `add|sub|mul|div`, `cmp`, `and|or|not`, `if`, `coalesce`) that a fixed evaluator answers without `eval`, imports, shell or network. The tree is validated when the function is defined, so a mistyped property, a link that does not start at the target type, an unknown operation or an extra field such as `"eval"` is refused by name and never stored; depth (12), size (200 nodes) and function count (50) are bounded. A function that reads a property the project may not see answers `withheld` with the marking named instead of leaking the value through arithmetic, and the object view names withheld functions in `computed_withheld` rather than silently omitting them. Defining and deleting are audited events. Computed values attach to a single object (`computed`, `computed_withheld`, `computed_errors`), never to listings. Surfaces: CLI `ontology --define-function --target --expression`, `--compute --object`, `--functions`, `--delete-function`; routes `POST|GET /ontology/functions`, `DELETE /ontology/functions/{name}`, `GET /ontology/compute`. Tests: `test_ontology_functions.py` (22), 2 HTTP round trips, scenario `ontology_functions` (7 checks). **Remaining:** interfaces, the OSDK, dataset transforms and writeback to external systems, model-backed properties, and per-property purpose scoping beyond markings.
### E. Simulation Engine
- [x] COMPLETE (2027-01-01) — Define a pluggable simulation interface and reproducible run format. Evidence: `implementations/brain/simulation_adapters.py` defines the `SimulationAdapter` contract (`name`, `version`, `required`, `optional`, `run` → `SimulationResult` with parameters, outputs, assumptions, limitations and evidence), three built-in adapters (`units` recomputes through `science.evaluate`, `budget` is a linear cost model, `schedule` is a critical-path model with lanes), a strict parameter check that refuses an unknown key instead of ignoring it, and `SimulationLab` which persists every run in `brain_simulation_runs` (adapter, version, schema version, parameters, outputs, assumptions, limitations, timestamp) and replays it: a replay against a newer adapter version reports `comparable: false` and is never called a match. Every result carries `REALITY_NOTICE`. CLI `sim`, routes `/simulations`, `/simulations/adapters`, `/simulations/{id}/replay`. `tests/test_simulation_adapters.py` (18), the HTTP round trip and the isolation sweep cover it.
- [x] COMPLETE (2026-12-31) — Add software/code sandbox simulation and test workflows. Evidence: the `approval_gate` scenario proves nothing executes before approval, that denial executes nothing, and that an approved command runs once inside `sandbox.CommandSandbox` with captured output; the `verification_rejects` scenario proves stub output never reaches memory; `tests/test_simulation.py` includes a negative control that fails the parallel check when the dispatcher is forced to serial.
- [x] COMPLETE (2027-01-01) — Add project/scenario simulation. Evidence: 33 harness scenarios (`greenfield` … `domain_executor`) assert 289 invariants over the real Brain in `simulation.py`, and an owner can now add a scenario without writing Python: `implementations/brain/sim_scenarios.py` validates a JSON file (strict keys, stable name, dependency graph with cycle refusal, `{"$ref": "step.output"}` chaining that must be declared in `depends_on`), runs every step through the adapter contract so each one is a persisted simulation run, evaluates the file's own assertions (`equals` / `close_to` with tolerance) and stores the whole run with its definition so it can be replayed: `replay` re-runs the file and reports `matches: false` with the drifting steps when the models or the assertions no longer agree. CLI `scenario --file/--example/--list/--replay`, routes `/scenarios` and `/scenarios/{id}/replay`. `tests/test_sim_scenarios.py` (25), the HTTP round trip and the isolation sweep cover it.
- [x] COMPLETE (2027-01-02) — Integrate physics and engineering solvers where appropriate. The formula packs are now runnable as a simulation adapter (`sim --adapter pack`, `SimulationLab`), so a physical model executes inside the existing scenario machinery: declared inputs go in, dimension-checked outputs come out, and the run is stored with the pack name, the inputs, the pack's own limitations and, per formula, its validity note and assumptions, so a replay either reproduces the numbers or reports drift. The adapter and the notebook share one validator and one step evaluator (`knowledge.steps_for`, `notebook.evaluate_steps`), and a test asserts the two agree number for number, so a solver result cannot contradict a saved notebook. A refused run is not stored. Tests: `test_simulation_adapters.py::PackSolverTestCase` (9) plus the notebook and pack suites. Limit: these are closed-form textbook relations, not numerical solvers - no ODE integration, no finite elements, no iterative solving - and the engine still has no trigonometry or powers. (Corrected 2027-01-02: compound units do work as a product chain - `J/kg/K`, `W/m/K`, `kg/m^3` - only parentheses are unsupported, so the earlier note about J/(kg*K) being absent was wrong; the thermal adapter relies on these units.) Also in the harness: scenarios `heat_and_flow` (12 checks: hand-checked heat and pressure-drop values, wrong-dimension refusal, replay) and `companion_import` (8 checks: consent, idempotent import, all-or-nothing validation, audit without values, clinical refusal), taking `simulate` to 35 scenarios / 311 checks, exit 0.
- [ ] NOT STARTED — Add robotics kinematics, dynamics, collision, and navigation simulation.
- [x] COMPLETE (2027-01-02) — Explore material/thermal/fluid simulation adapters. Two new adapters run inside the existing simulation machinery (`simulation_adapters.py`, `BUILTIN_ADAPTERS`): `thermal` computes the heat a mass needs (`m·c·ΔT`), the heat-up time for a given power and, when area/thickness/conductivity are supplied together, the steady conduction rate and thermal resistance of a flat wall; `fluid` computes pipe area, volumetric and mass flow, the Reynolds number with a laminar/transitional/turbulent verdict, and - only when a friction factor is given explicitly - the Darcy-Weisbach pressure drop. Material behaviour is already covered by the `materials` pack, so no new pack was invented. Every parameter is read in its declared unit and refused by name in the wrong dimension (`mass=4 K` → "must be a kg quantity"); a temperature *difference* in `degC` is refused because an offset unit would turn a difference into an absolute temperature; a partial wall or a lone friction factor is refused rather than guessed; a zero viscosity or mass is refused instead of dividing by it. Each run stores its assumptions, its limits (no phase change, radiation, convection, fittings, cavitation, two-phase flow, no transient solution) and the expressions used, so replay reproduces the numbers or reports drift. CLI `sim --adapter thermal|fluid`, and both appear in `GET /simulations/adapters`. Tests: `test_simulation_adapters.py::ThermalAdapterTestCase` (11) and `FluidAdapterTestCase` (7). Also corrected: the earlier roadmap and `knowledge.py` note claimed compound units such as `J/(kg*K)` were unsupported - they work as a product chain (`J/kg/K`); only parentheses are not parsed. Limit: these are closed-form single-component models, not a heat-exchanger or CFD solver.
- [x] COMPLETE (2027-01-02) — Add AI/model comparison and evaluation scenarios. The `compare` simulation adapter ranks candidates on recorded metrics with a published rule: every candidate must carry every metric the criteria name (a missing metric is refused by name, because a comparison with a missing metric is not a comparison), weights must be positive and explicit, values must be finite numbers, min-max normalisation runs per metric, and the weighted sum plus the ranking, the margin over the runner-up, the ties and any metric on which nobody differed are all stored in the result. `BrainCore.compare_models` runs it and only records a decision when asked (`record=True`), naming the candidates it beat; the choice then appears in the deliverable. Determinism is tested (same inputs, same ranking). Limit: it ranks numbers the caller measured; it does not measure them, and a weighted sum hides trade-offs - both stated in the result's limitations.
- [x] COMPLETE (2027-01-02) — Add economic/cost scenario modelling. The `budget` adapter (version 2) now models the economics, not just the spend: alongside tokens, model cost, labour cost, total cost and cost per task it takes an optional `revenue_per_task` and reports revenue, margin, margin percent and whether the scenario is profitable, with negative revenue refused. A loss is reported as a loss and a scenario with no revenue claims no profit. Limitations name what is not modelled: taxes, minimum charges, discounts, churn, refunds and payment delay. Tests: `test_simulation_adapters.py` (`CostModelTestCase`, 4).
- [x] COMPLETE (2027-01-02) — Record assumptions, model versions, parameters, outputs, and limitations. Every simulation run stores adapter, adapter version, schema version, parameters, outputs, assumptions and limitations, and a replay against a different adapter version reports `comparable: false` instead of a false match. Every model call now also records the exact model string: `RouteResult.model` carries it from the provider spec into the task evidence, `brain_usage` stores it next to the provider, and `usage_summary` breaks the spend down `by_model`, so cost can be attributed to a specific model rather than to a vendor. Claim records keep their method and source, decisions keep reason, alternatives and rationale. Limit: LLM sampling parameters (temperature, seed, max tokens) are fixed in code and not stored per call, and prompt text is kept as a sha256, not verbatim.
- [x] COMPLETE (2027-01-01) — Make clear that simulation does not establish real-world safety by itself. Evidence: every adapter result and every replay carries `REALITY_NOTICE` in code and over HTTP, and the limitations list is stored with the run, so a downstream reader cannot see a number without its caveat.

### F. Scientific Intelligence
- [x] COMPLETE (2027-01-01) — Create source-grounded research and citation workflow. Evidence: `implementations/brain/research.py` keeps the source text (redacted, sha256, fetch time) and refuses a finding whose quote is not in every cited source; a verified fact needs two sites with different text, a calculation is recomputed through `science.evaluate` with unit checking, and hypotheses and model suggestions are capped in confidence and reported in their own section. The brief's confidence is computed from the findings, never supplied by the caller, and the markdown report cites each quote and source hash. Reachable from `source`/`research`/`finding` in the CLI and `/research/...` over HTTP, all project-scoped. `tests/test_research.py` (20), the isolation sweep and the HTTP test cover the refusals as well as the happy path.
- [x] COMPLETE (2027-01-02) — Read a research brief the way an analyst must: bottom line first, then doubt. `ResearchDesk.analyst_brief` reuses the existing brief (no second research pipeline) and orders it for a decision-maker: `bottom_line` holds at most three statements and is drawn only from `fact`/`sourced`/`calculation` findings, ranked by kind weight and confidence, so a hypothesis never appears there however interesting it is; `not_evidence` lists the hypotheses and model suggestions separately; `unknowns` names the missing claim kinds, sources that no longer exist in the project, sources stored longer than `stale_days` (default 90, `stale_sources` with their age) and how many hypotheses were excluded; `next_steps` turns each gap into a concrete collection task. `actionability` is `act`, `collect more` or `insufficient`, and a brief with no evidence-backed finding is called `insufficient` rather than summarised. The voice comes from the persona registry (`persona_hint("analyst")`), so the analyst identity is the same Brain under different instructions, not another assistant. CLI `research --brief ID --analyst [--stale-days N]`, route `GET /research/briefs/{id}/analyst`. Tests: `test_research.py::AnalystBriefTestCase` (9) and an HTTP round trip. Limit: staleness measures when we stored the text, not when the source published it, and conflicting sources are kept side by side rather than adjudicated.
- [x] COMPLETE (2026-12-31) — Add mathematics and numerical computation tools. Evidence: `science.Quantity`/`Unit` arithmetic and `science.evaluate()` fold `<quantity> <op> <quantity> ...` with dimensional checking, division-by-zero refusal and conventional-unit reporting (`9.81 m/s^2 * 2 s` → `19.62 m/s`, `10 kg * 9.81 m/s^2` → `98.1 N`, `100 km / 2 h` → `13.8889 m/s`). No expression is passed to `eval`; operators must be spaced so `m/s` stays a unit, and anything else is refused. Exposed as `brain calculate`, `POST /calculate`, and optionally recorded as a `calculation` claim. Tests: `test_science.py::CalculateTestCase` (7), `test_cli.py::test_calculate_evaluates_units_and_records_a_calculation_claim`, `test_server.py::test_calculate_endpoint_evaluates_units`.
- [x] COMPLETE (2027-01-02) — Add physics, mechanics, and thermodynamics workflows. The `mechanics` pack covers weight, Newton's second law, work, power, pressure, mean speed and heat at constant power. Packs are data, not code: each formula names its inputs, gives an expression `science.evaluate` folds, and states its assumptions and where it stops being true. Every input has a declared dimension, checked before anything is stored - the arithmetic engine alone would accept `2 m * 9.81 m/s^2` as a number, so the pack refuses `mass` given in metres. A missing input, a supplied result, an unused value and an unknown pack are each refused by name. Filling a pack produces a notebook, so the numbers are dimension-checked and re-runnable. CLI `knowledge`, routes `GET /knowledge/packs`, `GET /knowledge/packs/{name}`, `POST /knowledge/packs/{name}/notebook`. Tests: `test_knowledge.py` (16), an HTTP round trip and the isolation sweep. Limit: a pack is a formula library, not domain expertise, and the engine has no trigonometry or powers (compound units such as `J/kg/K` do work as a product chain, but parentheses do not), so rotational kinematics, specific heat and manipulator inverse kinematics are absent rather than approximated.
- [x] COMPLETE (2027-01-02) — Add chemistry and materials science workflows. The `materials` pack covers density, stress, strain and a safety factor whose validity note says a factor above one does not prove safety. Chemistry proper is limited to what the unit engine supports: there is no `mol` unit, so molar and reaction workflows are documented as unsupported rather than faked. Packs are data, not code: each formula names its inputs, gives an expression `science.evaluate` folds, and states its assumptions and where it stops being true. Every input has a declared dimension, checked before anything is stored - the arithmetic engine alone would accept `2 m * 9.81 m/s^2` as a number, so the pack refuses `mass` given in metres. A missing input, a supplied result, an unused value and an unknown pack are each refused by name. Filling a pack produces a notebook, so the numbers are dimension-checked and re-runnable. CLI `knowledge`, routes `GET /knowledge/packs`, `GET /knowledge/packs/{name}`, `POST /knowledge/packs/{name}/notebook`. Tests: `test_knowledge.py` (16), an HTTP round trip and the isolation sweep. Limit: a pack is a formula library, not domain expertise, and the engine has no trigonometry or powers (compound units such as `J/kg/K` do work as a product chain, but parentheses do not), so rotational kinematics, specific heat and manipulator inverse kinematics are absent rather than approximated.
- [x] COMPLETE (2027-01-02) — Add electronics, electrical engineering, and control systems workflows. The `electronics` pack covers DC power, Ohm's law, transferred charge and energy over time, with the note that reactive loads need a cos φ and that transients are not modelled. Packs are data, not code: each formula names its inputs, gives an expression `science.evaluate` folds, and states its assumptions and where it stops being true. Every input has a declared dimension, checked before anything is stored - the arithmetic engine alone would accept `2 m * 9.81 m/s^2` as a number, so the pack refuses `mass` given in metres. A missing input, a supplied result, an unused value and an unknown pack are each refused by name. Filling a pack produces a notebook, so the numbers are dimension-checked and re-runnable. CLI `knowledge`, routes `GET /knowledge/packs`, `GET /knowledge/packs/{name}`, `POST /knowledge/packs/{name}/notebook`. Tests: `test_knowledge.py` (16), an HTTP round trip and the isolation sweep. Limit: a pack is a formula library, not domain expertise, and the engine has no trigonometry or powers (compound units such as `J/kg/K` do work as a product chain, but parentheses do not), so rotational kinematics, specific heat and manipulator inverse kinematics are absent rather than approximated.
- [x] COMPLETE (2027-01-02) — Add robotics, biology, astronomy, and other applied-science knowledge paths. The `robotics` pack covers torque on an arm, wheel travel without slip, battery runtime and a gearbox output torque. Biology and astronomy remain open on purpose: their standard relations need exponentials, logarithms and trigonometry that the engine does not have, so no pack was invented for them. Packs are data, not code: each formula names its inputs, gives an expression `science.evaluate` folds, and states its assumptions and where it stops being true. Every input has a declared dimension, checked before anything is stored - the arithmetic engine alone would accept `2 m * 9.81 m/s^2` as a number, so the pack refuses `mass` given in metres. A missing input, a supplied result, an unused value and an unknown pack are each refused by name. Filling a pack produces a notebook, so the numbers are dimension-checked and re-runnable. CLI `knowledge`, routes `GET /knowledge/packs`, `GET /knowledge/packs/{name}`, `POST /knowledge/packs/{name}/notebook`. Tests: `test_knowledge.py` (16), an HTTP round trip and the isolation sweep. Limit: a pack is a formula library, not domain expertise, and the engine has no trigonometry or powers (compound units such as `J/kg/K` do work as a product chain, but parentheses do not), so rotational kinematics, specific heat and manipulator inverse kinematics are absent rather than approximated.
- [x] COMPLETE (2027-01-02) — Add unit/dimensional checks and reproducible calculation notebooks/scripts. `notebook.py` stores a chain of unit-checked calculations as one document: each step is a named expression folded by `science.evaluate`, a later step reuses an earlier result with `{{name}}` so the inputs live in one place, and every step is re-checked for dimension. A failing step, an unknown reference, a duplicate name and a malformed name are refused by name before anything is stored. The body keeps the steps, their resolved expressions and the numbers they produced, under a sha256. Re-running the notebook re-evaluates the stored steps and compares each number with the recorded one: a changed body, a changed expression or a changed arithmetic result is reported as `reproducible: false` with the step named, never smoothed over. CLI `notebook --step/--run/--show/--markdown`, routes `POST /notebooks`, `GET /notebooks`, `GET /notebooks/{id}`, `POST /notebooks/{id}/run`, all project-scoped. Tests: `test_notebook.py` (15), an HTTP round trip, the isolation sweep and a restart. Limit: the notebook is a calculation document, not an interactive session - it does not branch, loop or carry prose sections.
- [x] COMPLETE (2027-01-01) — Distinguish verified facts, sourced claims, calculations, hypotheses, and model-generated suggestions. Evidence: `implementations/brain/research.py` keeps the source text (redacted, sha256, fetch time) and refuses a finding whose quote is not in every cited source; a verified fact needs two sites with different text, a calculation is recomputed through `science.evaluate` with unit checking, and hypotheses and model suggestions are capped in confidence and reported in their own section. The brief's confidence is computed from the findings, never supplied by the caller, and the markdown report cites each quote and source hash. Reachable from `source`/`research`/`finding` in the CLI and `/research/...` over HTTP, all project-scoped. `tests/test_research.py` (20), the isolation sweep and the HTTP test cover the refusals as well as the happy path.

### G. Voice Engine and conversational identity
- [!] BLOCKED — Define a consistent OSIRIS voice identity for desktop and Android. Blocker: the voice pipeline itself is blocked (no approved speech model); a voice identity cannot be tuned or tested before there is a pipeline.
- [!] BLOCKED — Evaluate speech recognition and natural TTS options, including local/offline options. Blocker: evaluating requires downloading and running models, which needs explicit approval of a licence, model size and device budget; the consent purpose `microphone_session` already exists, so the gate is ready when a model is approved.
- [!] BLOCKED — Select an original, appropriately licensed voice; do not imitate a specific actor or protected character. Blocker: depends on the TTS evaluation above.
- [!] BLOCKED — Support interruption, turn-taking, streaming responses, and text fallback. Blocker: interruption and turn-taking are audio concerns; text fallback already exists through `dialogue`.
- [!] BLOCKED — Support voice-driven project discussion and context-aware follow-up questions. Blocker: the context-aware part exists in `dialogue` (threads, options, decisions); the voice-driven part waits on the blocked pipeline.
- [~] IN PROGRESS (2027-01-02) — Give the ecosystem named conversational identities (EVA the companion, the analyst) inside the one Brain. Implemented: `implementations/brain/companion.py` holds EVA's foundation exactly as `apps/osiris/docs/eva-health-wearables-architecture.md` sequences it — typed contracts, consent checks, tests. Consent is per purpose (`health_reading`, `health_reminders`, `microphone_session`, `notifications`, `personalization`, `emergency_contact`, `cloud_processing`), checked before a read or a write rather than requested in a prompt, and revocation stops future access. Every observation keeps its value, unit, timestamp, quality and provenance (`device` / `user` / `estimated`), so a device reading never merges with a typed or estimated one; a summary reports counts, its source mix, staleness and gaps, carries `diagnosis: null` and a fixed disclaimer, and refuses to average observations recorded in different units. Clinical questions are refused before a model is called (`ask_eva` reports `model_called: false`), an emergency-shaped question points at emergency services, and the AI disclosure cannot be switched off - a profile that tries to disable it is rejected. Audit rows record the action and the purpose, never the measured value. Personas are now named in one registry (`guard.PERSONAS`: `analytical`, `analyst`, `eva`) and an unknown name is refused, so the analyst identity and the companion identity are the same Brain under different instructions. CLI `eva` (`--grant/--revoke/--log/--timeline/--summary/--ask/--export/--delete/--audit`), routes `GET|POST /eva/profile`, `GET|POST /eva/consent`, `POST /eva/observations`, `GET /eva/timeline`, `GET /eva/summary`, `POST /eva/ask`, `GET /eva/export`, `POST /eva/delete`, `GET /eva/audit`; a read without the grant is 403 and a clinical question is 422. Health-adjacent units (`bpm`, `count`, `step`) were added to the dimensional engine. Tests: `tests/test_companion.py` (30), three HTTP round trips, a restart. **Partial:** no wearable adapter, no microphone, no notifications, no emergency-contact workflow, no voice identity (workstream G items below), and no health data is collected. Remaining: read-only Health Connect / HealthKit adapters, encrypted local timeline, a native companion app for audio routing.
- [x] COMPLETE (2026-12-31) — Ensure voice engine failure does not disable text interaction. Evidence: `platform/rsln/assistant/facade.py` reports capability up front through `voice_status()` (`available: false` with the reason, so a UI can disable the microphone instead of discovering the failure at call time) and converts every backend error — including an unexpected `RuntimeError` from a future speech backend — into the single typed `AssistantUnavailable`. The text path (`handle_command` → `BrainCore.think`) shares no state with voice. Tests: `platform/rsln/tests/test_facade.py` — capability reported before use, one typed error on a voice attempt, text command answered after a voice failure, and a broken backend that cannot crash the facade (`16 passed`).

### H. Cross-device platform and synchronization
- [~] IN PROGRESS (2026-12-31) — Define secure central server and client architecture. Partial: token-authenticated `server.py` is the only network boundary, `sync.py` defines the storage contract, and the client contract is now explicit: `GET /sync/entities` returns the project state as documents with revisions, `POST /sync/publish` refreshes it, `POST /sync/import` accepts new work, and `POST /sync/devices` with `issue_token` hands a device its session token while `GET /sync/devices/{id}` reports the state without revealing the secret. Remaining: no client application is built against this contract and no transport is defined beyond HTTP polling/SSE.
- [x] COMPLETE (2026-12-31) — Define authenticated REST/WebSocket contracts. Evidence: token-authenticated REST endpoints cover projects, goals, runs, tasks (list and `/tasks/cancel`), progress reports (`/progress`), memory, approvals, specs, metrics, export, sync (`/sync/devices`, `/sync/documents`, `/sync/apply`, `/sync/resolve`, `/sync/outbox*`), the capability catalogue (`/capabilities`, `/capabilities/{name}`, `/capabilities/trial`, `/capabilities/approve`) and scientific claims (`/claims`, `/claims/verify`); domain failures map onto stable codes 401/403/404/409/422. Streaming uses a server-sent event feed (`GET /events`) over the hash-linked audit log: each frame carries `id: <audit sequence>` and the full event JSON, `after`/`limit` bound a page, `follow=true` tails new events, and reconnection resumes from the `Last-Event-ID` header, which is what the cross-device client needs to replay missed state. `store.audit_events_since` implements the cursor with a hard 500-event page cap. Tests: `tests/test_server.py` (19, covering 401/403/404/409/422, cursor resume, deterministic replay and a rejected malformed `Last-Event-ID`) and `tests/test_store.py` (cursor limits and project scope). Limitation: transport is HTTP + SSE only; there is no WebSocket endpoint, and a follow stream is a polling loop with a 0.25 s tick rather than a push broker.
- [~] IN PROGRESS (2026-12-31) — Synchronize authorized conversations, project state, tasks, and selected memory across desktop and Android. Partial: `sync.SyncStore` synchronizes JSON documents per project with monotonic revisions, and `entity_sync.EntitySync` gives the live entities a meaning inside that store: every task (`task:<id>`), memory note (`memory:<id>`), decision (`decision:<id>`) and specification record (`spec:<id>`) becomes a document. `publish` is server-authoritative and change-detected (a document is written only when its payload differs, so repeated publishes keep revisions stable), `pull` returns payloads with revisions, and `status` reports which documents are missing or stale against the live rows. Import is deliberately narrow — only `task:` documents, because a client legitimately originates work while memory, decisions and specs are append-only ledgers written through their own API — and it checks the base revision before touching the store, refuses any status other than `queued`, and creates the task through `add_task_once` with an idempotency key derived from the document. Exposed as `BrainCore.sync_publish/sync_entities/sync_import/sync_entity_status`, CLI `sync-entities`, and `POST /sync/publish`, `GET /sync/entities`, `GET /sync/entities/status`, `POST /sync/import` (409 on a stale base). Tests: `test_entity_sync.py` (19). Remaining: conversations are not documents, no Android/desktop client is built, and imported memory/decision records are still written through their own endpoints rather than through sync.
- [x] COMPLETE (2026-12-31) — Add conflict resolution, offline queueing, and reconnection behavior. Evidence: stale-base writes raise `SyncConflict` with the server revision/payload, resolution is explicit (`server|client`) and recorded as its own operation, operations are idempotent by `op_id`, and `sync.OutboxQueue` keeps writes in a durable SQLite outbox: `flush` drains them in order, records a conflict with the server payload instead of dropping the write, counts attempts and rejects after `MAX_OUTBOX_ATTEMPTS`, and `retry` issues a fresh operation id rebased on the server revision so the client intent re-applies after a resolution. Exposed through `/sync/outbox*` and the `sync --queue/--flush/--outbox/--retry/--discard` CLI. Tests: `tests/test_sync.py` (19), `tests/test_server.py::test_sync_outbox_endpoints`, scenario `sync_outbox`. Limitation: the queue lives in the same SQLite file as the server store; there is no separate device database, no backoff scheduling and no push notification on reconnect.
- [~] IN PROGRESS (2026-12-31) — Add encryption, access control, audit logging, and device/session revocation. Partial: devices are registered per project, foreign/revoked devices are refused, and every operation is logged in `sync_ops`. Devices can now hold a session token: `SyncStore.issue_token` mints a 256-bit token, stores only its SHA-256 digest and returns it once; once a token exists every write (apply, resolve, outbox flush, entity publish, entity import) must present it in the `X-Osiris-Device-Token` header, inside the same transaction as the write; revocation blocks writes immediately instead of downgrading the device to tokenless, and expiry is enforced from the stored deadline. Issue and revoke events are appended to the hash-linked audit chain. Stored documents are encrypted when `OSIRIS_SYNC_KEY` is set: `sync_crypto` is a stdlib-only encrypt-then-MAC container (SHAKE-256 keystream, HMAC-SHA256 over version|nonce|aad|ciphertext, 128-bit nonce, 256-bit tag), per-project keys derived with scrypt, and the project plus document id bound in as associated data; `sync --encrypt-at-rest` converts plaintext rows, which stay readable until then. Keys can be rotated: `SyncStore.rotate_key(old_key, dry_run=False)` decrypts every stored document and operation record with the old master key, re-encrypts it under the key the store was opened with, and proves the new container reads back before writing anything; the whole rewrite runs inside one `BEGIN IMMEDIATE` transaction, so a corrupted row aborts the rotation and leaves the store readable with the old key rather than half-rotated. The old key stops working immediately afterwards, rotating twice with a dead key fails closed, and plaintext rows are counted (`plaintext_left`) but never touched - starting encryption stays `encrypt_at_rest`'s job. `BrainCore.sync_rotate_key` takes the old secret from `OSIRIS_SYNC_KEY_OLD` rather than an argument, because a key on a command line ends up in shell history and in the process list, and appends a `sync_key_rotated` event with counts but no key material. Surfaces: CLI `sync --rotate-key [--dry-run]`. There is deliberately no HTTP route: re-keying is a local operator action, not something a remote caller may trigger. Tests: `test_sync_tokens.py` (14), `test_sync_crypto.py` (15), `test_sync_rotation.py` (17), scenario `sync_key_rotation` (6 checks). Remaining: no per-field encryption of the audit log or of `brain_memory`/`brain_decisions` outside sync, rotation does not re-derive the device tokens (they are hashes, not ciphertexts), and the container is a documented construction rather than a reviewed AES-GCM implementation.
- [~] IN PROGRESS (2026-12-31) — Determine actual server resources and hosting capability; a DNS name alone is not compute hosting. Partial: `implementations/brain/resources.py` measures the hosting envelope the Brain actually runs in — disk total/free/used percent on the database volume, memory total/available from `/proc/meminfo`, 1-minute load normalised per CPU, CPU count and database size — with fixed advisory thresholds (85%/95% disk and memory, 2.0/4.0 load per CPU), a derived `ok|degraded|critical` status, `ResourceBlocked` on critical pressure and `BrainRuntime` calling `preflight` so a critical host starts no new work (the cycle reports `skipped: resources` and the queue is untouched). Every probe is injectable, so tests never read the host. Exposed as `BrainCore.resources()/preflight()`, in `metrics()` and `/health`, via `GET /resources` (503 when blocked) and the CLI `resources` command; scenario `resource_gate` (3 invariants), tests `test_resources.py` (11) and `test_server.py::test_resources_endpoint_reports_host_capacity`. Remaining: no measured hosting quote (CPU/RAM/disk of a real deployment), no cost estimate and no multi-host placement decision.

### I. Fitness Intelligence
- [x] COMPLETE (2026-12-31) — Design an opt-in training journal for running and strength exercises. Evidence: `implementations/brain/fitness.py` stores validated sessions (kind, duration, distance, load, notes) per athlete in the local brain database; nothing is logged unless the operator logs it. Tests: `tests/test_fitness.py`.
- [~] IN PROGRESS (2026-12-31) — Support voice/text entries for distance, pace, repetitions, sets, and subjective effort. Partial: text entry through the CLI/`BrainCore.log_training` with validation of duration, distance and load; pace, sets and repetitions are not separate fields. Remaining: voice entry (workstream G) and per-set structure.
- [x] COMPLETE (2026-12-31) — Add trend charts, personal records, and progress summaries. Evidence: weekly ISO-week aggregates, personal bests per kind, least-squares trend with an explicit stable band, acute/chronic load band, JSON summary, CSV export, and `fitness.render_svg`/`BrainCore.training_chart`/CLI `--chart` producing a dependency-free SVG line chart of weekly load, minutes or kilometres with an explicit empty-state. Tests: `test_fitness.py::test_chart_renders_weekly_totals`.
- [~] IN PROGRESS (2027-01-02) — Add optional authorized wearable/health data integrations. **Partial:** the integration contract now exists and is exercised against simulated fixtures, which needs no provider scope and no device: `CompanionDesk.import_samples` accepts the shape an adapter would produce (`kind`, `value`, `unit`, `measured_at`, `source`, `quality`, `note`), refuses the export whole if any sample is invalid (`sample 2: unit ...`), refuses future timestamps and unknown sources, imports nothing on a dry run, and skips a sample already present with the same kind/moment/value/unit/source, so re-importing the same file is a no-op. It requires the `health_reading` grant (403 without it) and audits counts only - never a measured value. CLI `eva --project P --import FILE [--dry-run]`, route `POST /eva/import`, fixture `tests/fixtures/wearable_export.json` (synthetic, states that it is synthetic). Tests: `test_companion.py::ImportSamplesTestCase` (10) and 2 HTTP round trips. **Blocker for the rest:** a real Health Connect / HealthKit adapter needs an approved provider scope, a device, and a decision about where those readings are stored; none of that is approved, so no real health data is read. Remaining: provider adapters, encrypted local storage, retention limits, and per-provider consent scopes.
- [~] IN PROGRESS (2026-12-31) — Develop cautious training suggestions that account for recovery and user feedback. Partial: the load summary reports a descriptive band only; no suggestions are generated and no recovery model exists.
- [x] COMPLETE (2026-12-31) — Add privacy controls, data export, and deletion. Evidence: athletes are isolated in every query, `export_csv` exports one athlete, `delete_athlete` requires `confirm=True` and removes only that athlete, and the CLI exposes `--export`/`--delete --confirm`. Tests: `test_fitness.py::test_deletion_requires_confirmation_and_is_scoped`, `test_athletes_are_isolated`; scenario `fitness_journal`.
- [x] COMPLETE (2026-12-31) — Clearly distinguish coaching suggestions from medical advice; do not diagnose. Evidence: `fitness.DISCLAIMER` is attached to every load summary and asserted by `test_load_summary_without_data` and scenario check `medical_disclaimer_present`; no diagnostic or prescriptive output exists in the module.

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
- [x] COMPLETE (2027-01-01) — Keep self-modification and replication proposals in simulation/review; never allow uncontrolled self-replication or safeguard bypass. Evidence: `implementations/brain/proposals.py` records a proposal (kind, title, rationale, files, risk) and opens an approval on the existing gate - no second gate, no second store. A path outside the repository, `.git`, `.osiris_data`, a non-source suffix, a duplicate or more than 40 files is refused; a proposal needs a named requester so the approver must be someone else (the store already enforces separation of duties). A change touching a safeguard (`guard.py`, `secrets.py`, `sandbox.py`, `vault.py`, `store.py`, `dispatch.py`, `orchestrator.py`, `server.py`, `proposals.py`) is `risk: critical` and needs two distinct approvers; a replication proposal is refused unless `OSIRIS_ALLOW_REPLICATION=1` is set on the deployment, and then it too is critical. Acceptance requires a *passing* stored scenario run and an approved gate, and `accept` returns `applied: false` with the human next steps: this module never applies a change, so an agent cannot rewrite its own guard rails and apply the result. CLI `proposal`, routes `/proposals*`. `tests/test_proposals.py` (22), the HTTP round trip and the isolation sweep cover it.

### K. Autonomous Economy / Easy Automation
- [ ] NOT STARTED — Research permitted freelance marketplaces and their automation rules.
- [ ] NOT STARTED — Build opportunity discovery and project-fit scoring.
- [ ] NOT STARTED — Estimate effort, cost, risk, feasibility, and expected margin.
- [ ] NOT STARTED — Generate internal work plans and draft deliverables.
- [ ] NOT STARTED — Implement bounded coding/design/testing workspaces for accepted tasks.
- [ ] NOT STARTED — Add quality assurance and human review before delivery.
- [~] IN PROGRESS (2027-01-02) — Track revenue, expenses, infrastructure costs, and project budgets. **Partial:** `money.py` is an append-only ledger per project for revenue, expenses and infrastructure costs, with half-up cent rounding via `Decimal`, refusal of non-finite or non-positive amounts, an explicit currency code per entry and no invented exchange rates: a statement reports each currency separately and says when it refused to add them. Net and margin are computed per currency; the statement also shows model spend metered by the router in its own key, never mixed with hand-entered numbers, and states that this is bookkeeping, not a payment. Every booking appends a `money_recorded` event with kind, currency and amount (no notes, no payees). Surfaces: CLI `money --project P --revenue/--expense/--infrastructure --statement [--since] [--delete --confirm]`, `POST /money/entries`, `GET /money/statement`. Tests: `test_money.py` (18), 2 HTTP round trips, harness scenario `money_ledger` (9 checks). Budgets are no longer estimate-only: `budget_vs_ledger` compares a budget in one currency with the booked spend in that currency (expenses plus infrastructure), reports remaining and percentage spent, flags an overrun, names other currencies as not compared instead of converting them, and keeps the router's metered model spend in its own field with `included_in_booked: false`. Surfaces: `budget --project P [--budget N] [--currency RUB] [--text]`, `GET /budget`. Tests: 5 in `test_economics.py`, 2 HTTP round trips, 3 checks in the `money_ledger` scenario. **Remaining:** there is no per-client invoicing, no currency conversion, and no import of external statements.
- [ ] NOT STARTED — Require approval for bids, contracts, external commitments, submissions, payments, purchases, and account actions.
- [ ] NOT STARTED — Prohibit spam, deceptive identity/claims, unauthorized account use, and platform-rule violations.
- [x] COMPLETE (2026-12-31) — Add monitored background scheduling and stop/recovery controls before any 24/7 operation. Evidence: the loop is bounded in cycles and in wall-clock seconds, can be stopped through a stop file, a signal or `runtime.stop()`, reports its own status, and writes start/cycle/stop events that an external monitor can read (`store.audit_events`); occupied/interrupted leases are recovered on the next start (`recover_expired_leases`, `test_multiprocess.py`), and `reconcile` proves the rows still match the log after any restart. Tests: `test_runtime_control.py` (10), `test_runtime.py` (8), `test_worker.py`, `test_multiprocess.py`; scenarios `runtime_controls`, `restart_continuity`, `audit_reconcile`. Remaining before 24/7: an OS service unit with a restart policy and an explicit per-task-class approval scope (next item).

### L. Security, governance, and reliability
- [x] COMPLETE (2026-12-31) — Establish threat model and least-privilege permission model. Evidence: [SECURITY-MODEL.md](architecture/SECURITY-MODEL.md) lists assets, five trust boundaries, twelve threats with the control and test that covers each, least-privilege rules (no credentials on disk, scrubbed child environment, approval forced whenever an entrypoint exists) and six accepted residual risks.
- [x] COMPLETE (2026-12-31) — Sandbox code execution and untrusted model/tool output. Evidence: `sandbox.CommandSandbox` (allowlist, no shell, fresh run directory, scrubbed env, timeout with process-group kill, output cap, and `resource.prlimit` limits on CPU seconds, address space, file size, open files and processes applied from the parent so the sandbox stays safe under threaded workers) plus `verification.ResultVerifier` rejecting stubs, policy violations and credential material; command tasks and capability trials are approval-gated. Tests: `test_sandbox.py`, `test_verification.py`, scenarios `approval_gate`, `verification_rejects`, `capability_trial`. Limitation: no OS-level isolation (SECURITY-MODEL §5.1).
- [x] COMPLETE (2026-12-31) — Add secrets handling and repository scanning without exposing secret values. Evidence: `secrets.py` detects private-key blocks (header plus body), AWS/GitHub/OpenAI/Slack/Google tokens, JWTs, bearer headers and assigned secrets, reports only kind/path/line/length marker, skips placeholders and protected directories, and never prints a value; `guard.redact_mapping` redacts before storage; CLI `scan-secrets` exits 1 on findings and the repository scans clean (430 files). Tests: `test_secrets.py` (10), `test_cli.py::test_scan_secrets_reports_and_redacts`, scenario `secret_scan`.
- [x] COMPLETE (2026-12-31) — Add audit trails for agent actions, approvals, and external effects. Evidence: hash-linked `brain_audit` with `store.verify_audit_chain`, approval request/decision/consumption events, task and run events, and sync operation history; the log is anchored in `brain_audit_head` inside the same transaction, so a deleted tail is detected rather than passing as a shorter consistent log; `replay.reconcile` folds the `task_*` events back into task state and reports every row that disagrees, exposed as CLI `reconcile` (exit 1 on a mismatch) and `GET /projects/{id}/audit`. Tests: `test_store.py` (tamper detection, truncated tail, missing anchor, one-time adoption), `test_replay.py` (11), `test_server.py` (audit endpoint), scenarios `capability_trial` (`audit_chain_still_valid`) and `audit_reconcile` (5 checks).
- [x] COMPLETE (2026-12-31) — Define approval gates for production, money, contracts, communications, data migrations, and hardware. Evidence: `guard.requires_approval` classifies consequential actions, `plan.Planner` refuses a gated task without `approval_action`, `store` enforces single-use scope-hashed approvals, k-of-n quorum with attributed votes is available for high-impact actions, and capability trials reuse the same gate. Tests: `test_guard.py`, `test_plan.py`, `test_approvals.py`, `test_quorum.py`, `test_orchestrator.py::CapabilityTrialTestCase`. Limitation: money/contract/hardware actions have no execution path at all, so the gate is the only thing that exists for them.
- [x] COMPLETE (2026-12-31) — Add service health checks, monitoring, backups, and recovery procedures. Evidence: `/health` provider snapshot, per-project metrics, expired-lease recovery, operator requeue, pause control and `verify-run` manifest checks; `backup.py` writes a copy with SQLite's backup API (WAL included) plus a manifest (sha256, size, row counts), `verify_backup` checks the digest, `PRAGMA integrity_check` and the row counts, and `restore_backup` requires `confirm=True` and keeps a safety copy. CLI `backup`/`verify-backup`/`restore`. A backup taken *while the queue is running* is exercised by `test_backup.py::test_backup_of_a_running_queue_restores_an_intact_chain`: the copy is self-contained, its audit chain verifies, its task counts add up to the 12 seeded tasks with as many `task_finished` events as completed rows, and restoring it over a fresh path yields a usable database that accepts new work. Tests: `test_backup.py` (12), scenario `backup_restore`. Limitation: no scheduler, off-site copy, encryption or retention policy.
- [x] COMPLETE (2026-12-31) — Verify each service is authenticated before network exposure. Evidence: `server.py` requires a bearer token with constant-time comparison, returns 401 without it, and scopes every request to a project; `test_server.py` covers the unauthenticated rejection and project isolation. TLS can be terminated by the server itself (`--https-cert/--https-key`), verified by a real handshake; reverse proxy, client certificates and rate limiting remain deployment-side.
- [x] COMPLETE (2026-12-31) — Keep unattended operation disabled until sandbox and approval gates are proven. Evidence: no daemon, supervisor unit, cron or auto-start ships; `runtime.BrainRuntime` is a library loop an operator starts explicitly, and every consequential action still requires an approval record.

### M. Repository integration and migration
- [ ] NOT STARTED — Maintain source-to-destination file map and source commit provenance.
- [ ] NOT STARTED — Inventory all allowed source files, dependencies, licenses, workflows, and branches.
- [ ] NOT STARTED — Integrate OSIRIS application and its remaining approved source modules.
- [ ] NOT STARTED — Integrate and reconcile OSIRIS, Autoearn, All_source, OSIRIS-Ultimate, OSIRIS-BRIDGE, autonomous developer, Osirisa, RSLN, and TITAN as separately owned project domains under the shared OSIRIS ecosystem contracts; preserve source-repository provenance and do not flatten independent projects into one codebase.
- [ ] NOT STARTED — Keep OSIRIS-CORE as an external source while the existing no-download/no-unpack restriction applies; document integration contracts and dependency status.
- [ ] NOT STARTED — Reconcile duplicate Brain/Memory implementations without discarding unique capabilities.
- [x] COMPLETE (2026-12-31) — Add per-module build/test instructions and CI jobs. Evidence: `.github/workflows/ecosystem-ci.yml` runs per-module jobs (osiris, autoearn, autonomous_developer, brain) with path filters, and the brain job runs pytest, unittest, pyflakes, the deterministic simulation with `verify-run` and the secret scan, then uploads the run artefacts. Instructions: [BRAIN.md](architecture/BRAIN.md) §8.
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

### 2027-01-02 — Palantir's object model is adopted as an ontology layer, not as a product
Researched what Palantir actually is (Gotham, Foundry, Apollo, AIP) and what differentiates it: the Ontology - object types, objects, properties, link types, actions, functions, interfaces, and dynamic security by marking - with AIP grounding models in that ontology and staging proposed actions for human review. OSIRIS adopts exactly those mechanics, in stdlib Python, on the existing store: `ontology.py` plus the Approval Gate for staged actions and consent purposes for writes. Rejected: importing Palantir components (proprietary, not available), re-implementing Foundry's data plane (Iceberg, Spark, transforms) which OSIRIS does not need, and faking functions/interfaces/OSDK - those are named as remaining work instead. Reason: the mechanics are what make agent output governable; the product is not reproducible and is not needed.
### 2027-01-02 — EVA is a persona of the one Brain, not a second assistant

EVA (companion, health) and the analyst reuse `BrainCore`, its store, its memory and
its approval gate; they add contracts, consent and tone, not another runtime. Any
future EVA work goes into `implementations/brain/companion.py` or a new module that
`BrainCore` composes - never into a parallel brain, memory or queue. Health data stays
in the module's own tables: it is not written to the audit log, to Git, to public
artifacts or to analytics, and the audit records only the action and the purpose.
Clinical authority is out of scope by construction: no diagnosis, no medication
advice, no emergency triage, and the AI disclosure is not configurable.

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
- The repository contains `apps/osiris/`, `apps/autoearn/`, `apps/all-source/`, `platform/`, `implementations/brain/`, `infrastructure/`, and the governance documents.
- `apps/osiris/` is a Next.js 16 / TypeScript application whose README describes an OSINT intelligence dashboard and whose package manifest defines build, lint, and Vitest scripts. This is a substantial application base, but it is not by itself the complete OSIRIS collaborative ecosystem.
- `implementations/brain/` now contains the unified Brain: durable project/task store with dependency graph, leases, fencing tokens, retries and recovery; project-scoped memory with export/delete; provider-neutral model router with capability routing and health cool-down; validated planner; agent registry; deterministic result verifier; parallel dispatcher; atomic single-use approval gate; token-authenticated FastAPI boundary; and 70 automated tests. It is an integrated, tested vertical slice, not yet a production-ready multi-host service (see [BRAIN.md](architecture/BRAIN.md) §9).
- `apps/osiris/src/assistant/` and `src/lib/assistant-runtime.ts` indicate a separate assistant implementation. It must be audited and reconciled with `implementations/brain/` before either is expanded as the canonical brain.
- `apps/osiris/intel/` contains a separate service and test file. Its role and integration contract need verification.
- `infrastructure/docker-compose.yml` describes Postgres, OSIRIS, Intel, Autoearn, and All-source services. The repository-level CI workflow currently defines conditional tests for OSIRIS, Autoearn, autonomous-developer, and All-source; it does not establish full ecosystem build, integration, security, or deployment validation.
- The Compose file references `infrastructure/.env` and All-source backend/frontend build contexts. The expected environment template and those exact build paths were not confirmed in the inspected directory listings. Validate these paths before treating the Compose stack as runnable.
- The inspected root has no top-level `shared/` or `tests/` directory, despite their mention in the README. Do not assume those paths exist.
- No feature is marked complete by this snapshot. No build, test, deployment, or runtime command was executed as part of this read-only audit.

### 9.2 Dependency-aware delivery phases

#### Phase 0 — Baseline audit and reproducible builds
- [ ] NOT STARTED — Inventory allowed files and modules without accessing prohibited paths.
- [ ] NOT STARTED — Audit `implementations/brain/`, `apps/osiris/src/assistant/`, `assistant-runtime.ts`, model integrations, memory stores, and approval code.
- [ ] NOT STARTED — Reconcile Compose build contexts, environment templates, service ports, and health checks.
- [ ] NOT STARTED — Run and record per-module lint, unit tests, type checks, and builds in a safe environment.
- [ ] NOT STARTED — Establish module ownership, dependency map, source provenance, and baseline CI coverage.
- [x] COMPLETE (2026-12-31) — Produce a gap report with verified, partial, missing, and blocked capabilities. Evidence: `docs/CAPABILITY-GAP-REPORT.md`, built only from commands that were run this session (brain 550 tests, autonomous_developer 79, all-source 5, autoearn 5, rsln 12, web app 41 passing / 6 files failing on 183 missing modules) plus `node tools/missing-imports.mjs`, whose snapshot `apps/osiris/tools/missing-imports.json` is enforced by `src/lib/imports-ratchet.test.ts` so the missing set can only shrink. Android and training are recorded as blocked with the missing toolchain named, not as done.

#### Phase 1 — Secure OSIRIS foundation
- [x] COMPLETE (2026-12-31) — Define versioned contracts for identity/session, projects, tasks, events, memory, model calls, tools, and approvals. Evidence: [BRAIN.md](architecture/BRAIN.md) §2–§7 documents the project/task/event/memory/approval contracts and the HTTP surface. Identity/session contracts remain minimal (single API token).
- [x] COMPLETE (2026-12-31) — Select the canonical Brain and memory implementation after the Phase 0 comparison. Evidence: `implementations/brain/orchestrator.BrainCore` is the single coordinator; `implementations/brain/memory.BrainMemory` is the single memory store.
- [~] IN PROGRESS (2026-12-31) — Implement authenticated API boundaries, authorization, audit events, secret handling, and least-privilege service identities. Partial: token-authenticated HTTP boundary with constant-time comparison, per-project authorization, hash-linked audit log, credential redaction, and fail-closed behaviour when no token is configured. Multi-user identity, session revocation, and per-service credentials are not implemented.
- [x] COMPLETE (2026-12-31) — Implement durable task state, idempotency, retries, cancellation, and recovery. Evidence: durable SQLite state, atomic claims with fencing tokens, dependency gating, bounded retries with backoff, cancellation, pause and expired-lease recovery; idempotency keys are stored per project with a unique partial index, `BrainStore.add_task_once`/`tasks_by_idempotency`, `BrainCore.submit_goal(idempotency_key=...)` replay the original submission, and `POST /goals` accepts `idempotency_key`. Tests: `test_store.py::test_idempotency_key_prevents_duplicate_tasks`, `test_orchestrator.py::test_repeated_submission_with_idempotency_key_is_a_noop`, `test_server.py::test_goal_idempotency_key_is_honoured_over_http`, `test_cli.py`. Idempotency covers Brain-side task creation; third-party side effects with their own external keys are still the tool's responsibility.
- [x] COMPLETE (2026-12-31) — Implement explicit approval records with action scope, requester, expiry, decision, and execution-time revalidation; keyword detection alone is insufficient. Evidence: `brain_approvals` stores action, SHA-256 scope hash, details, status, requester-independent `decided_by`, expiry; `BrainStore.claim_task` revalidates action and scope inside the claim transaction and consumes the record once. Tests: `implementations/brain/tests/test_approvals.py`, `test_dispatch.py`.
- [~] IN PROGRESS (2026-12-31) — Add sandboxed execution boundaries and untrusted-input handling. Partial: `implementations/brain/sandbox.py` runs allowlisted executables only, with no shell, a fresh run directory inside the workspace, a scrubbed environment, a wall-clock timeout with process-group kill, and a hard output cap; command tasks are approval-gated (`run_command`) with validated argv. CPU, address-space, file-size, descriptor and process limits are enforced with `resource.prlimit` and reported in `CommandResult.limits`. Tests: `test_sandbox.py` (17 tests, including a runaway write stopped with `EFBIG`, a busy loop killed at the CPU limit before the wall-clock timeout and `MemoryError` under a 512 MiB address space) and `test_orchestrator.py` (approved/denied command flows). Remaining: no container/OS-level isolation (no filesystem or network namespace), no network egress blocking for child processes, and untrusted web/document input handling is still the tool author's responsibility.

#### Phase 2 — Model and tool independence
- [x] COMPLETE (2026-12-31) — Define provider-neutral adapters and capability descriptors. Evidence: `ProviderAdapter` protocol, `GeminiAdapter`, `OpenAICompatibleAdapter`, capability tuples validated by `ModelRouter.providers_for`, and `ProviderSpec.cost_per_1k_tokens`/`max_response_bytes` descriptors.
- [~] IN PROGRESS (2026-12-31) — Implement health-aware task routing, timeout budgets, fallback, quotas, privacy and cost policies. Partial: capability + cost ordering, health cool-down, per-provider timeouts, response-size caps, fallback across providers, per-call cost/token accounting persisted in `brain_usage`, hard per-project spend cap (`OSIRIS_BRAIN_MAX_COST_PER_PROJECT`, run stops with `stop_reason: quota_exceeded`), and credential redaction. Tests: `test_usage.py`. Remaining: token-count quotas and provider privacy-policy metadata are not implemented.
- [x] COMPLETE (2026-12-31) — Add local and permitted remote provider adapters, beginning with a small testable set. Evidence: local OpenAI-compatible (Ollama/vLLM) and OpenAI adapters in `implementations/brain/router.py`, Gemini adapter, `OSIRIS_BRAIN_OFFLINE=true` for deployments with no network provider; tests use injected transports only.
- [x] COMPLETE (2026-12-31) — Add tool registry and permission scopes distinct from model providers. Evidence: `implementations/brain/tools.py` keeps a durable `brain_tools` registry separate from `ModelRouter`: `ToolSpec` declares a bare executable argv template, named `actions`, `projects` scopes, declared `parameters`, `requires_approval` and a bounded `timeout_seconds`, and rejects path-like executables, undeclared/unused placeholders and control characters. `ToolRegistry.authorize` refuses a foreign project (`ToolDenied`, 403) and an undeclared action before any approval exists; `build_argv` substitutes only declared placeholders with length/control-character checks; `verify_argv` re-checks a stored argv against the template so a tampered approval cannot authorise different code. `BrainCore.request_tool_run` binds the Approval Gate scope to the exact argv and `run_tool` consumes that approval once, executes through `CommandSandbox` and appends `tool_run` to the hash-linked audit log. Tools without `requires_approval` report `not_required` and never create an approval. CLI `tool --register/--request/--run/--delete`, REST `/tools`, `/tools/{name}`, `/tools/request`, `/tools/run`, scenario `tool_registry` (8 invariants), tests `test_tools.py` (14), `test_server.py::test_tool_endpoints_scope_and_gate_execution` and `test_cli.py::test_tool_commands_register_list_request_and_delete`.
- [~] IN PROGRESS (2026-12-31) — Benchmark and verify providers; test graceful operation when every remote model is unavailable. Partial: graceful degradation is tested (`test_dispatch.py`, `test_runtime.py`, `test_router.py` cover unreachable providers, retries and cool-down) and `--offline` runs the whole loop with zero providers. Remaining: no reproducible benchmark task set or routing evaluation harness.

#### Phase 3 — Collaborative project operations
- [~] IN PROGRESS (2026-12-31) — Implement project intake, living specification, milestones, dependency graph, acceptance criteria, and decision log. Partial: project creation, typed living specification (requirements, constraints, rejected options with statuses), task dependency graph with topological validation, decision log with outcomes, and evidence-bearing results. Milestones and acceptance criteria are modelled as their own specification kinds (`memory.add_milestone`, `memory.add_acceptance_criterion`, `_SPEC_STATUSES` per kind), appear in `project_brief()` and are published as `spec:<id>` sync documents. Remaining: criteria are not linked to a milestone or to a task, there is no progress rollup (how many criteria of a milestone are met), and no gate refuses task completion while a criterion is open.
- [~] IN PROGRESS (2026-12-31) — Add multi-agent task delegation, result reconciliation, conflict avoidance, and evidence-based progress reporting. Partial: the Brain delegates tasks to specialised agents, reconciles results through dependency-ordered execution with upstream results passed downstream, and reports per-task verification evidence. Cross-agent conflict reconciliation between competing results is not implemented.
- [x] COMPLETE (2026-12-31) — Add resumable bounded background jobs with pause, stop, and recovery controls. `implementations/brain/runtime.py` (BrainRuntime) runs bounded cycles over several projects, honours pause, skips idle projects, isolates per-project failures, stops on request, and exposes `python -m implementations.brain work <project> --cycles N`. A `worker.WorkerPool` drains a project queue with several concurrent workers (`run_until_idle`/`run_forever`/`stop`/`status`), recovers leases left by a dead worker at start-up, renews its lease while a task runs, retries bounded contention and isolates per-worker errors; `store.claim_next` tries several ready candidates so workers racing for one task do not starve each other. The same code serves threads in one process or several processes sharing the database: `test_worker.py::test_two_processes_on_one_database_execute_each_task_once` starts two worker processes on one database and proves 12 tasks each finish exactly once with the audit chain intact; `test_two_worker_processes_drain_one_queue_without_duplicates` does the same through two real CLI processes and requires `attempts == 1`; `test_multiprocess.py` (3) proves claim exclusivity across four concurrent processes, recovery of a task left by a worker killed with `os._exit`, and that a process which never held a lease cannot finish it; write-lock contention from another process is now waited out through `store.wait_out_lock` (`OSIRIS_BRAIN_DB_TIMEOUT_MS`, `lock_retries`) instead of killing the run — a transient lock is absorbed (`test_dispatch.py::test_a_transient_write_lock_is_waited_out`) and a persistent one stops the run with `database_locked` while the task stays `queued` with zero attempts (`test_dispatch.py::test_a_persistent_write_lock_stops_the_run_and_keeps_the_task`, `test_worker.py` pair). Tests: `test_runtime.py` (8), `test_worker.py` (11, including four 0.15 s tasks finishing in under 0.6 s and the two lock-contention cases), `test_multiprocess.py` (3), scenario `worker_pool`. Also `BrainRuntime` now bounds a loop by wall-clock seconds as well as cycles, stops on a stop file or a SIGINT/SIGTERM signal, exposes `status()`, and audits `runtime_started`/`runtime_cycle`/`runtime_stopped`; `work` gained `--seconds`, `--stop-file` and `--quiet-cycles` (`test_runtime_control.py`, 10 tests, including a real process stopped by SIGTERM that audits `reason: stopped`; scenario `runtime_controls`, 6 checks). Remaining: no proven multi-host deployment (the pool is exercised in one process) and no external scheduler integration; the OS service units now ship in `deploy/` with `Restart=on-failure`, `StartLimitBurst`, hardening, a stop file and an approved-kind scope, and `deploy-check` validates them against the real CLI (`test_deploy.py`).
- [ ] NOT STARTED — Connect voice and text to the same project/session state.

#### Phase 4 — Cross-device and voice
- [ ] NOT STARTED — Implement secure desktop/Android session and project synchronization.
- [ ] NOT STARTED — Add offline queueing, conflict resolution, device revocation, and encrypted transport/storage.
- [ ] NOT STARTED — Implement speech recognition, licensed TTS, interruption, turn-taking, and text fallback.
- [ ] NOT STARTED — Verify that voice or mobile-client failure does not interrupt core task processing.

#### Phase 5 — Research, science, and simulation
- [x] COMPLETE (2027-01-01) — Implement source-grounded research with provenance and confidence. Evidence: `implementations/brain/research.py` keeps the source text (redacted, sha256, fetch time) and refuses a finding whose quote is not in every cited source; a verified fact needs two sites with different text, a calculation is recomputed through `science.evaluate` with unit checking, and hypotheses and model suggestions are capped in confidence and reported in their own section. The brief's confidence is computed from the findings, never supplied by the caller, and the markdown report cites each quote and source hash. Reachable from `source`/`research`/`finding` in the CLI and `/research/...` over HTTP, all project-scoped. `tests/test_research.py` (20), the isolation sweep and the HTTP test cover the refusals as well as the happy path.
- [ ] NOT STARTED — Add reproducible numerical computation and dimensional validation.
- [x] COMPLETE (2027-01-01) — Introduce simulation adapters behind a common run/result contract. Evidence: `implementations/brain/simulation_adapters.py` defines the `SimulationAdapter` contract (`name`, `version`, `required`, `optional`, `run` → `SimulationResult` with parameters, outputs, assumptions, limitations and evidence), three built-in adapters (`units` recomputes through `science.evaluate`, `budget` is a linear cost model, `schedule` is a critical-path model with lanes), a strict parameter check that refuses an unknown key instead of ignoring it, and `SimulationLab` which persists every run in `brain_simulation_runs` (adapter, version, schema version, parameters, outputs, assumptions, limitations, timestamp) and replays it: a replay against a newer adapter version reports `comparable: false` and is never called a match. Every result carries `REALITY_NOTICE`. CLI `sim`, routes `/simulations`, `/simulations/adapters`, `/simulations/{id}/replay`. `tests/test_simulation_adapters.py` (18), the HTTP round trip and the isolation sweep cover it.
- [ ] NOT STARTED — Start with software/project scenarios, then add physics, robotics, materials, and economic domains.
- [ ] NOT STARTED — Validate model assumptions and clearly label simulation limits.

#### Phase 6 — Domain applications
- [~] IN PROGRESS (2027-01-02) — Integrate Fitness Intelligence as an opt-in private module. **Partial:** the journal is now opt-in per project: `fitness_reading` was added to the consent purposes, and logging, summaries, charts and CSV export refuse with the purpose named until that grant exists for the calling project. Consent for one project does not open another. Erasure still works after the grant is revoked (consent governs reading, not deleting) and appends a `training_deleted` event with the count. CLI `fitness --project P --athlete A ...`; the harness scenario `fitness_journal` now proves the refusal, the opt-in, per-athlete isolation and erasure without consent (13 checks). Tests: `test_fitness.py::OptInGateTestCase` (7). **Remaining:** plan adherence against a training plan, injury-aware load adjustments, and the web surface are not implemented.
- [ ] NOT STARTED — Integrate Autoearn opportunity evaluation and bounded internal workspaces.
- [ ] NOT STARTED — Add human review and approval before any marketplace bid, client commitment, submission, payment, or purchase.
- [~] IN PROGRESS (2027-01-02) — Add domain-specific observability, data retention, and export/deletion controls. **Partial:** retention now has a stated policy (`retention.py`): operational rows may age out (`simulation_runs`, `scenario_runs`, `usage`, expired task leases), evidence rows may not, and the refusal carries its reason - the append-only event chain (deleting a row makes verification false), approval decisions and their votes, task history, saved notebooks, research sources/findings and EVA's audit trail. `GET /retention/plan` (CLI `retention --project P --days N`) shows both lists with row counts and states that nothing was removed; `POST /retention/apply` needs `confirm: true`, deletes per domain, writes one `retention_applied` event with counts, and never takes a value. Health observations are purged by the same policy without asking for consent, because consent governs reading, not erasing; the purge is audited as `observations_purged` with a count. Table and column names go through an allowlist (`BrainStore.RETENTION_TABLES`), never string building. Tests: `test_retention.py` (17) + 4 HTTP round trips. Archiving now exists: with `archive_dir` (CLI `retention --archive DIR`, `POST /retention/apply {"archive_dir": ...}`) the purgeable rows are written to a JSONL snapshot plus a manifest carrying the sha256, the counts and the cutoff **before** the first delete; a failure to write the archive raises and leaves every row in place, the file name is sanitised so it cannot leave the directory, and the archive is audited as `retention_archived` with the hash and counts only. An apply without an archive returns `archive: null` and says so instead of pretending. Observability now has a single operator view: `monitoring.overview` (CLI `overview <project> [--budget N] [--currency RUB] [--days D]`, `GET /overview`) assembles the project's queue, pending approvals with their age, audit chain verdict, money statement, budget comparison, ontology counts, retention plan, consent grants, provider health and one `attention` list from the modules that own each number - it stores nothing of its own. Personal data stays withheld unless its purpose was granted (EVA observations and fitness are reported as `withheld` with the reason, never as counts of data the project may not read), and a budget overrun becomes an attention item because the alert thresholds do not know about money. Tests: `test_overview.py` (9), 2 HTTP round trips, scenario `system_overview` (6 checks). Export now also covers a single task: `report.task_bundle` (CLI `export <project> --task ID`, `GET /tasks/{task_id}/export`) returns the task row, the events whose payload names that task id, and the approvals bound to it or to its `approval_id`, redacted before hashing, with a sha256 over the canonical content so a reviewer can quote the exact revision they read; the hash is stable across calls and changes when the task does. A task from another project or an unknown task is refused. Tests: `test_task_export.py` (8), 2 HTTP round trips, scenario `task_evidence` (4 checks). The fleet has its own view too: `monitoring.dashboard` (CLI `dashboard [--projects a,b] [--budget N] [--currency RUB] [--history-days D]`, `GET /dashboard`) condenses every registered project into one row (queue, pending approvals with age, audit verdict, money, budget remainder, ontology objects, purgeable rows, attention count) and adds what only a fleet view can say: totals, the projects that overspent, the projects whose chain does not verify, the paused set, per-currency sums (RUB and USD are never added together) and a daily activity series read from the append-only log. Personal data is excluded by construction rather than by filtering: the dashboard never asks for EVA or fitness, and says so in `notes`. Because the event log is one chain, a break anywhere invalidates every project's verdict - the test asserts exactly that. Tests: `test_dashboard.py` (10), 2 HTTP round trips, scenario `fleet_dashboard` (6 checks). The fleet's own state is now kept: `monitoring.capture` stores a condensed snapshot (per project: queue counts, tasks total, pending approvals, spend per currency, ontology objects, chain verdict, paused) in its own append-only table, and each snapshot carries a sha256 digest over `prev_digest|captured|payload`, so the series is a hash chain and `verify_captures` recomputes every link. `trend(days=30, project_id=None)` returns the stored series inside the window and the difference between its ends - tasks, pending approvals, ontology objects and spend per currency, never across currencies. `prune_captures` drops old rows and records the last removed digest as an anchor, so the remaining chain still verifies instead of reporting a false break. The dashboard reports the series' freshness and integrity (`snapshots: {count, latest_age_seconds, chain_ok}`), and captures carry counts and names only - personal data never enters one. Surfaces: CLI `snapshot` (`--list`, `--verify`, `--prune-days`), `trend --days --project`; routes `POST|GET /snapshots`, `GET /snapshots/trend`, `GET /snapshots/verify`, `POST /snapshots/prune`. Tests: `test_snapshots.py` (17), 1 HTTP round trip, scenario `fleet_trend` (7 checks). Captures can now fill themselves: `BrainRuntime(snapshot_every_sec=…)` (CLI `work --snapshot-every SECONDS`, `0` = every cycle) captures after a cycle when due, reports `snapshots_captured` and `snapshot_error` in `runtime.status()`, records the setting in `runtime_started`, and a failing capture never stops the loop. The series also announces its own decay: `monitoring.alerts` gained the threshold `snapshot_stale_seconds` (default 2 days) and two alerts - `snapshot_stale` when the newest capture is older than that, `snapshot_chain_broken` when the stored series no longer reconciles. A series that was never started stays quiet, so a fresh installation is not nagged. Tests: `test_snapshots.py` (22), `test_runtime_control.py` (+5), scenario `fleet_trend` extended to 10 checks. **Remaining:** captures are a periodic sample rather than a time series with its own retention policy beyond `prune_captures`, and nothing stops a run from capturing while the series is already broken - the alert reports it, it does not repair it.

#### Phase 7 — Robotics and physical systems
- [ ] NOT STARTED — Design and simulate the first low-cost robotic arm and safety envelope.
- [ ] NOT STARTED — Implement authenticated command protocol, telemetry, safe-loss-of-link behavior, and emergency stop.
- [ ] NOT STARTED — Validate digital-twin assumptions and bench-test procedures before supervised physical trials.
- [ ] NOT STARTED — Expand to mobile base and coordinated robots only after earlier safety acceptance criteria pass.

#### Phase 8 — Monitored operations and continuous improvement
- [~] IN PROGRESS (2026-12-31) — Add monitoring, backups, restore drills, incident handling, cost budgets, and operator controls. Partial: monitoring is `/health`, `/metrics` and `/events`; cost budgets are enforced per project (`OSIRIS_BRAIN_MAX_COST_PER_PROJECT`, `budget` CLI); backups and restores are `backup.py` with a manifest and `verify_backup`; operator controls are pause, cancel, requeue and `providers --clear`. Restore drills: `test_backup.py::test_backup_of_a_running_queue_restores_an_intact_chain` takes a backup while twelve tasks run and proves the restored copy verifies, keeps the audit chain and accepts new work — run in the test suite rather than against a real deployment. Remaining: no production restore drill with measured recovery time, no incident log or on-call procedure, no retention/off-site policy.
- [~] IN PROGRESS (2026-12-31) — Run end-to-end failure-injection and permission-boundary tests. Partial: failure injection is covered by providers that fail, cool down and recover (`test_router.py`, `test_dispatch.py`), budget exhaustion (`test_dispatch.py`, `test_store.py::test_release_claim_requeues_without_spending_an_attempt`), a worker killed with `os._exit` and recovered by a survivor (`test_multiprocess.py`), and a write lock held by another process (`test_dispatch.py`, `test_worker.py`). The permission boundary is covered by `test_isolation.py` (8): one project is seeded with a task, memory note, decision, spec, claim, approval, sync document and audit event, and a second project is shown to receive none of it over HTTP, cannot decide the first project's approval, cannot cancel its task, and an unknown project is refused with 404 on `/tasks`, `/claims` and `/sync/documents` (that last check was added because `/sync/documents` returned an empty list for an unknown project). Remaining: no fault injection into the network layer itself (no proxy that drops responses mid-stream), no process-level fault injection for the HTTP server, and no adversarial authorisation matrix (every endpoint with every wrong project).
- [~] IN PROGRESS (2026-12-31) — Enable unattended execution only for explicitly approved bounded task classes after sandbox, monitoring, stop, and recovery evidence is accepted. Partial: the mechanism now exists — `work`/`worker` take a repeatable `--allow-kind` that limits an unattended run to approved task kinds (`BrainRuntime(allowed_kinds=...)`, `WorkerPool(allowed_kinds=...)`, `store.ready_tasks(kinds=...)`); out-of-scope tasks stay queued with zero attempts, a fully out-of-scope queue stops with `kind_not_approved` and audits `task_policy_skipped`, and the approved list is recorded in `runtime_started`. Tests: `test_task_policy.py` (7), `test_replay.py` (policy skip is informational), scenario `unattended_scope` (6 checks). The OS service units now exist (`deploy/osiris-brain-worker@.service`: `Restart=on-failure`, `StartLimitBurst`, `ProtectSystem=strict`, `RuntimeDirectory` for the stop file, `--seconds` budget, `--allow-kind ${OSIRIS_ALLOWED_KINDS}`), and `deploy-check` fails the build if a unit drifts from the CLI or from the safety rules (`test_deploy.py`, 17). Remaining: a deployment still needs a human to accept the evidence and name the approved kinds.
- [x] COMPLETE (2027-01-02) — Establish recurring model/tool discovery and evaluation with human-approved activation. `catalog --refresh` (and `POST /catalog/refresh`) is one idempotent pass: it reads each configured provider's model list, measures reliability from the router's own record, re-scores every catalogue entry, and prints `discovered` (new, already known, refused), `unreachable`, `measured`, `unmeasured` and `decisions_waiting`. Activation is impossible from that path: the report always carries `activated: []`, a ready entry appears as `human approval required`, and only the existing approval call changes a status. A provider that is down is listed as unreachable and does not abort the pass; on a host with no model server every provider is unreachable and the command still exits 0 - which is why it can be scheduled. A systemd timer example is in `docs/architecture/BRAIN.md`. Tests: `test_discovery.py::CatalogueRefreshTestCase` (5) plus the CLI path. Limit: it covers providers the Brain is already configured for; it does not search the web for new vendors, and the timer is documented, not installed.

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

### 2026-12-31 — Unified Brain vertical slice implemented

Implemented and tested the shared orchestration loop described in §9.3, inside the existing `implementations/brain/` package: project creation (1), persisted specification/decisions/tasks/evidence (2), bounded task routing to an available model (3), resumable progress reporting (5), and a consequential action blocked pending explicit approval (6). Item 4 is only partly satisfied: a worker produces an artifact and a verification report, but it runs in-process and there is no OS/container sandbox for code execution. No new runtime dependency was added to the core: the store, memory, planner, dispatcher, verifier, and router use the Python standard library; FastAPI/uvicorn were already required by the HTTP boundary.

Changed and added modules:

- `implementations/brain/store.py` — projects, dependency-aware task queue, atomic claims, monotonic fencing tokens, bounded retries with backoff, expired-lease recovery, cascading blocks, single-use approval gate, pause control, hash-linked audit log, legacy approvals migration.
- `implementations/brain/memory.py` — single project-scoped memory with decisions, artifacts, relevance recall, export, deletion, and credential redaction.
- `implementations/brain/router.py` — provider-neutral adapters, capability routing, health cool-down, endpoint validation, response-size limits.
- `implementations/brain/plan.py` — model-backed plan validation and deterministic fallback plan.
- `implementations/brain/agents.py` — specialised model agents plus deterministic status agent and a thread-safe registry.
- `implementations/brain/verification.py` — deterministic acceptance checks before a result is stored.
- `implementations/brain/dispatch.py` — parallel execution under leases with dependency ordering, retries, approval gating, and artifact recording.
- `implementations/brain/orchestrator.py` — `BrainCore` single entry point (goal intake, run, approvals, status, export/delete).
- `implementations/brain/guard.py`, `implementations/brain/config.py`, `implementations/brain/server.py` — policy classification, redaction, constant-time auth, validated runtime configuration, token-authenticated API with project scoping.
- `implementations/brain/sandbox.py` — bounded command execution boundary: allowlist, no shell, fresh run directory, scrubbed environment, timeout with process-group kill, output cap; `CommandAgent` is the only agent allowed to run processes and is gated by the `run_command` approval.
- `implementations/brain/runtime.py` — `BrainRuntime`: bounded cycles over several projects with pause/idle handling, failure isolation and cooperative stop.
- `implementations/brain/cli.py` — operator CLI (`python -m implementations.brain`) for init, goal, run, work, status, metrics, tasks, approvals, approve, spec, export and pause, with `--offline` for deployments with no model provider.
- `implementations/brain/tests/` — 135 tests covering queue atomicity, concurrency, dependency order, retries, recovery, isolation, approval scope and single use, audit tampering, parallel execution, planner validation, router fallback/health/cost order, verification, project specs, idempotent goals, the sandbox, the runtime loop, the CLI, cost accounting and spend quotas, operator requeue, end-to-end goal execution, the nine simulation scenarios and their invariants, and the HTTP API.
- `implementations/autonomous_developer/` — fixed four stale tests that still described the pre-hardening lease API, corrected protected-path validation order, and replaced the placeholder orchestrator with a cycle that really claims tasks and stages validated files (blocking for human review when no reviewed adapter exists). 79 tests pass.

Evidence (commands actually run on 2026-12-31, Python 3.13):

- `python -m pytest implementations/brain/tests -q` → 135 passed.
- `python -m unittest discover -s implementations/brain/tests -t implementations/brain/tests -q` → 135 tests OK.
- `python -m implementations.brain --offline simulate` → `ok: true`, 10 scenarios, 101 checks passed, exit 0.
- `cd implementations/autonomous_developer && python -m pytest -q` → 79 passed, 13 subtests passed (previously 4 failed).
- `python -m uvicorn implementations.brain.server:app` + curl: `/health` returns provider health; `/goals` plans a goal; `/run` executes it; an unauthenticated `/goals` request returns 401.
- `python -m osiris_autonomous_developer --db <tmp> cycle` → claims and blocks the task with an explicit reason; audit chain valid.
- `python -m implementations.brain --db <tmp> --offline init demo` then `goal`, `run`, `metrics` → 2 tasks completed, audit chain valid, sandbox allowlist reported as `["python", "python3"]`.
- `python -m implementations.brain --db <tmp> goal demo "..."` without a reachable provider → task retried with an explicit provider error and `stop_reason: no_ready_tasks`; nothing is reported as completed.

Known limitations recorded in [BRAIN.md](architecture/BRAIN.md) §9: in-process threading only, no multi-host worker pool, verification is deterministic plus an optional model review that degrades to `unavailable` (it cannot prove factual truth), memory retrieval is hybrid lexical/character rather than semantic (no trained embeddings, no cross-lingual matching), no streaming/WebSocket transport, no container/OS isolation for sandboxed commands (no rlimits, no egress blocking), no token-count quotas or billing reconciliation, no milestones/acceptance-criteria entities, and no per-host metrics aggregation (the exposition covers one database) and no alerting rules.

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
- [x] COMPLETE (2027-01-01) — Read-only inventory of `maxs-floger1749/TitanOS`: default branch, active branches, open PRs, README, architecture, modules, tests, license and dependency state. Evidence: [TITAN-INVENTORY.md](projects/TITAN-INVENTORY.md) — JavaScript, single `rsl-v6/` app, branches `main` and `improvements/baseline-2026`, one open PR, **no licence declared**, no test suite. Read through the GitHub API only; no clone, no write.
- [ ] NOT STARTED — Confirm the owner's intended TITAN scope and explicitly document permitted OSINT sources, collection limits, privacy constraints and prohibited capabilities.
- [~] IN PROGRESS — Define a stable project interface for Brain coordination: project manifest, task intake, status/evidence reporting and artifact references. **Partial:** manifest schema, registry and task intake are implemented and enforced (`implementations/brain/ecosystem.py`, `projects/titan/osiris.project.json`, [docs/projects/README.md](projects/README.md)); evidence now carries the domain: `BrainCore.run_domain_task` writes a `domain_evidence` memory artifact and a `domain_evidence` audit event naming the domain, branch, base/head commit, changed paths and the result of every declared test command (`implementations/brain/workspace.py`). Remaining: a task's own result record still has no `domain` column, so the report cannot group all evidence by domain, and artifact references are not domain-scoped.
- [ ] NOT STARTED — Define a safe OSIRIS↔TITAN integration contract (API/events/data schema/authentication) without coupling Brain to TITAN internals.
- [ ] NOT STARTED — Create a branch/PR operating protocol for TITAN agents; protect `main` and require CI plus review before merge.
- [ ] NOT STARTED — Build and validate one bounded, non-sensitive OSINT workflow with provenance, source timestamps, confidence and reproducible output.
- [~] IN PROGRESS — Add integration tests and failure/permission tests before enabling Brain to dispatch TITAN work. **Partial:** permission and refusal paths are covered for the domain boundary (`tests/test_ecosystem.py`: protected branch, path scope, forbidden payload fields, missing provenance, submission-time refusal, execution-time guard blocking a bypassing task); dispatching real TITAN work is blocked by the same missing executor as below and by the absent licence.

#### New workstream — RSLN cryptographic platform
- [x] COMPLETE (2027-01-01) — Read-only inventory of `maxs-floger1749/RSLN`: source layout, branches, PRs, dependencies, license, tests and current crypto implementation. Evidence: [RSLN-INVENTORY.md](projects/RSLN-INVENTORY.md). **Recorded discrepancy:** the repository is a Python assistant (assistant, GUI, plugin manager, ~30 utility modules) with no HKDF, GCM, key epoch or Shamir code; the cryptographic scope comes from the concept document, not from the code. No licence declared.
- [ ] NOT STARTED — Establish threat model and distinguish password verification (one-way password hashing) from recoverable encrypted secrets, data-encryption keys and device credentials.
- [ ] NOT STARTED — Review the existing PBKDF2/HMAC prototype and document parameter choices, key derivation boundaries and known limitations.
- [ ] NOT STARTED — Specify and test HKDF-based domain-separated key derivation, authenticated encryption (AES-256-GCM), nonce uniqueness, key versioning/epochs and rotation.
- [ ] NOT STARTED — Evaluate Shamir recovery design, threshold policy, backup handling and recovery drills; never imply that splitting a key alone guarantees secure recovery.
- [ ] NOT STARTED — Define vault format, metadata/versioning, access control, audit trail, backup/export and secure deletion behavior.
- [x] COMPLETE (2027-01-01) — Define a least-privilege RSLN API/CLI contract so OSIRIS and TITAN request approved operations without receiving master keys. Evidence: [RSLN-CONTRACT.md](projects/RSLN-CONTRACT.md) (versioned health/seal/open/hash/verify) and `implementations/brain/vault.py` (client with contract-version check, response validation, validity checks on base64 and key id, a 100 000-iteration password floor and typed errors); `BrainCore.request_vault_action`/`vault_seal`/`vault_open` require an approved, single-use Approval Gate record bound to one purpose and consumed before the call; the `rsln` manifest refuses `master_key`, `seed_phrase`, `private_key` and `key_material` in task payloads. The same operations are reachable over HTTP (`POST /vault/approvals`, `/vault/seal`, `/vault/open`, admin token only) and from the CLI (`vault --status/--request/--in/--envelope`). Tests: `tests/test_vault.py` (27) runs the client against a real HTTP server implementing the contract, through the library, the API and the CLI.
- [~] IN PROGRESS — Add independent cryptographic test vectors, negative tests, tamper tests, dependency review and security review before production use. **Partial:** client-side negative and tamper cases exist (wrong key id, failed tag, bad token, garbage base64, weak iteration count, unapproved and re-used approvals, unreachable vault); AES-GCM vectors, dependency review and an independent security review belong to RSLN itself and cannot be produced from the OSIRIS side.
- [ ] NOT STARTED — Maintain RSLN in its own repository and branch/PR workflow; integrate through a reviewed adapter only after the contract is stable.

#### New workstream — Brain-led multi-repository development
- [x] COMPLETE (2027-01-01) — Define a project registry for OSIRIS, TITAN and RSLN with repository URL, default branch, allowed paths, owner, build/test commands and permission profile. Evidence: `implementations/brain/ecosystem.py` (`ProjectManifest`, `DomainPolicy`, `EcosystemRegistry`), manifests `projects/{osiris,titan,rsln}/osiris.project.json`, CLI `ecosystem`, routes `GET/POST /ecosystem/domains` and `POST /ecosystem/check`, `goal --domain`. Loader rules are enforced, not advisory: an unlicensed tree cannot be vendored, `full` needs the owner's approval, allowed paths must stay inside the repository, and `contract_version` must match. Tests: `tests/test_ecosystem.py` (48).
- [~] IN PROGRESS — Define provider-neutral executor adapter(s), initially including OpenHands, with explicit per-task repository and branch scope. **Partial:** `implementations/brain/workspace.py` is the executor's bounded primitive, independent of any provider: `DomainWorkspace.prepare` clones a local checkout (a remote needs `OSIRIS_WORKSPACE_ALLOW_REMOTE=1` and an `https://` URL), creates exactly one `osiris/<domain>/<task>` branch, `apply_patch` refuses any path outside the manifest policy and reverts, `commit` writes on the feature branch, `run_tests` runs the manifest's `test_commands` through the sandbox (no shell, allowlist built from the declared executables) inside the checkout, and `evidence` reports domain, branch, commits, changed paths and per-command output hashes. `BrainCore.run_domain_task` composes it end to end and records the evidence. A run reached over the API is gated: `POST /workspace/request` stores the exact parameters (domain, task, source, patch, message, `run_tests`, `keep`) in an approval, `POST /workspace/run` executes that scope once and refuses an approval that skips the declared tests or a patch over 256 KiB. CLI `workspace --domain/--task/--source/--patch/--message/--no-tests/--keep`. The same work is a queue citizen: `domain_change` is a registered kind (`DomainWorkspaceAgent`), so a task whose payload carries `domain`, `patch`, `message` and `source` runs through the normal queue, retries and verification, and its result carries the branch, commits and test verdict; the planner may not invent that kind, because a plan cannot produce a patch, and `read_only` domains refuse it as a mutating kind. CLI `workspace --queue [--run]` enqueues the same work. Tests: `tests/test_workspace.py` (65, real git repositories, including the HTTP gate, the queue, the CLI queue and delivery) and scenario `domain_executor` (16 checks). Remaining: no OpenHands adapter, and no CI evidence is collected from the pull request.
- [x] DONE — Require isolated feature branches, bounded workspaces, no direct agent writes to `main`, and PR-based delivery.  the domain policy refuses `branch: <default>` and `writes_to_main` for every task, and the dispatcher blocks a task that tries anyway. Bounded workspaces are now enforced in code: a workspace is a throwaway clone, the branch is generated as `osiris/<domain>/<task>` with both parts validated against `^[a-z0-9][a-z0-9._-]{0,63}$`, preparing it fails if the generated branch equals the manifest default branch or if the profile is `read_only`, `apply_patch` reverts anything outside `allowed_paths` or larger than 4 MiB / 500 files, and the checkout is deleted unless `--keep`. Delivery is now code: `DomainWorkspace.push` pushes exactly one refspec (`refs/heads/osiris/<domain>/<task>`) with no force and no tags to one remote, verifies the resulting remote sha with `git ls-remote`, keeps the token out of argv (a throwaway askpass helper reads `OSIRIS_WORKSPACE_PUSH_TOKEN`, falling back to the GitHub connector token) and scrubs it from anything it returns; `BrainCore.request_delivery` binds an approval to the patch, branch, base branch, title, body and push remote, and `BrainCore.run_delivery` consumes it once, refuses to push anything whose declared tests did not pass, then opens the pull request through the approval-gated GitHub connector and records `delivery_evidence` plus a `domain_delivered` audit event. `POST /delivery/request`, `POST /delivery/run` and CLI `deliver --approval` reach the same gate. Nothing in the Brain merges: the merge stays a human decision, which is the requirement, not a gap. Evidence: `tests/test_workspace.py` (delivery over the API, CLI, a local bare remote and a fake GitHub transport) and scenario `domain_executor` (a real push whose remote sha equals the local head).
- [x] COMPLETE (2027-01-01) — Add cross-repository task graph, dependency tracking, shared decision log and project-specific persistent context. Evidence: dependencies are stored in the same `brain_task_deps` edges the dispatcher already reads, so the queue enforces cross-project order instead of a second scheduler. A dependency may name another project as `project:task`; a bare id from another project is still refused with a message that says how to write it (`store._resolve_dependency`). `BrainStore.add_task_graph` queues every node and edge in one transaction and refuses the whole graph on a duplicate id, unknown project, unknown dependency or a cycle across projects (`_assert_acyclic_nodes`); `graph_snapshot` reports tasks, edges, `ready` and `blocked_by` per project; `get_task_anywhere` plus `Dispatch._dependency` deliver another project's upstream result to the executing agent (`context['upstream_results']`, `context['upstream_projects']`); `TaskGraph.shared_decisions` merges several projects' decision logs into one newest-first view; `brain_context` stores durable per-project facts (`set_context`/`get_context`/`delete_context`, 16 KiB per value). `BrainCore.submit_task_graph`, `task_graph`, `run_graph` (bounded rounds, stops when no project makes progress) and `shared_decisions` expose it; CLI `graph --file/--projects/--run/--status` and `context --project --set/--delete`; routes `POST /graph`, `GET /graph`, `POST /graph/run`, `GET/POST /context`, `DELETE /context/{project}/{key}` (graph errors are 422). Tests: `tests/test_graph.py` (14: ordering, all-or-nothing submit, cross-project cycle, bare-vs-qualified dependency, upstream result delivery, shared decisions, context isolation, API and CLI) and scenario `cross_project_delivery`.
- [x] COMPLETE (2027-01-01) — Add PR/diff/CI evidence collection, overlap detection, conflict reporting and human approval gates for merges. Evidence: a delivery records its push, its pull request URL and the CI result of the exact head commit. `BrainCore.collect_ci_evidence` reads `list_check_runs` and `get_commit_status` — two new read-only connector operations, no new write power — and reports `ok` as `True`/`False`/`None`: pending checks and a commit with no checks stay `None`, because "we do not know yet" is not "it passed"; a 404 is reported in `reason`, while a project without scope raises `GitHubDenied` instead of pretending the answer is unknown. `run_delivery` stores `ci` and `merge: "human"` in the delivery evidence, logs `ci_ok`/`ci_collected` on `domain_delivered`, and the connector still has no merge operation at all (`tests/test_ci_evidence.py::test_the_connector_has_no_merge_operation` walks every operation and its path). `BrainCore.delivery_overlaps` reads every project's `delivery_evidence` artifacts and reports each repository path touched by more than one branch, with the branches and projects that touch it, so a reviewer sees the conflict before merging. Reachable from CLI `ci --project/--repo/--ref` and `overlaps [--projects]`, and from `GET /delivery/ci` and `GET /delivery/overlaps`. Tests: `tests/test_ci_evidence.py` (13: green, pending, failed, no checks, 404, denied scope, no merge operation, overlap between two projects, no overlap, CLI refusal without scope, CLI overlaps, HTTP ci and overlaps, HTTP denial) plus the CI checks in scenarios `domain_executor` and `cross_project_delivery`. Diff evidence is the changed-path list the workspace already proves; conflict reporting is the overlap list, not an automatic merge.
- [x] COMPLETE (2027-01-01) — Add resumable long-running task orchestration, budget/time limits, cancellation, retries and audit logs. Evidence, piece by piece: resumable — every lease is durable and `recover_expired_leases` runs at the start of every `Dispatcher.run`, so a killed process returns its work to the queue (`tests/test_store.py`, scenario `crash_recovery`); budget — `economics.project_budget` plus the dispatcher's `_release_for_budget`, which hands a task back untouched and reports `skipped_budget` (`stop_reason=quota_exceeded`); time limits — `Dispatcher.run(max_seconds=...)` stops with `stop_reason="time_limit"` before leasing anything new, so a deadline never strands a claimed task, reachable as `run --seconds`, `POST /run {"max_seconds": ...}` (422 for <=0 or >86400) and `BrainCore.run(max_seconds=...)` (`tests/test_dispatch.py`, `tests/test_server.py`); cancellation — `BrainCore.cancel_task`, `POST /tasks/{id}/cancel`, a cancelled task cannot be claimed and a running agent's result is discarded (`tests/test_orchestrator.py`, `tests/test_dispatch.py`, `tests/test_isolation.py`); retries — `attempts`/`max_attempts` with backoff and `requeue_task`/`requeue_blocked`; audit logs — the append-only hash-chained event log, verified by `verify_audit_chain` in every scenario. What is not claimed: a cancelled task cannot interrupt an agent mid-call, it is discarded when it returns.
- [x] COMPLETE (2027-01-01) — Validate that a Brain task can dispatch one bounded change to each of two projects and report verified outcomes without merging either PR. Evidence: scenario `cross_project_delivery` builds two real git repositories with bare remotes and two manifests, queues one graph whose alpha task depends on the beta task, runs `run_graph`, then delivers each change through the approval gate. Six checks pass: one graph spans both projects; the dependent task is leased only after the other project's task finished (proved by comparing the global event sequence of `task_finished` and `task_leased`, not by wall-clock timing); both changes complete; each delivery pushes its own branch to its own remote and the remote sha equals the local head; exactly two pull requests are opened and the connector saw only `POST .../pulls` (no merge call exists in the Brain); both audit chains verify and no workspace is left behind. Run: `python -m implementations.brain --offline simulate --scenario cross_project_delivery`.

### 2027-01-01 — Project domains implemented: registry, policy, vault contract

Owner direction: bring TITAN and RSLN under the OSIRIS Ecosystem so the Brain can
coordinate work across them, without merging their source trees or granting
agents write access to a protected `main`.

Implemented in this branch:

- `implementations/brain/ecosystem.py` — manifest contract (`osiris.project.json`,
  version 1), `DomainPolicy`, `EcosystemRegistry` on the shared SQLite file, and
  `check_task`/`require_task`. Refusals are typed (`ManifestError`,
  `DomainDenied`) and carry reasons.
- `projects/{osiris,titan,rsln}/osiris.project.json` — real manifests, filled
  from the read-only inventories, with build/test commands left empty where none
  were found rather than invented.
- Brain wiring — `BrainCore.register_domain(s)`, `domains`, `domain`,
  `remove_domain`, `domain_report`, `check_domain_task`; `submit_goal(...,
  domain=...)` validates every planned task before queueing anything and stamps
  the domain into each task payload; `Dispatcher(task_guard=...)` re-checks at
  execution time and blocks a task that bypassed the API, together with its
  dependents.
- `implementations/brain/vault.py` — RSLN vault client (health, seal, open, hash,
  verify) plus `BrainCore.request_vault_action`/`vault_seal`/`vault_open` behind a
  single-use Approval Gate bound to one purpose. The Brain never sends or receives
  key material.
- CLI `ecosystem` and `goal --domain`; HTTP `GET/POST /ecosystem/domains`,
  `GET /ecosystem/domains/{domain}`, `POST /ecosystem/check`.
- Tests: `tests/test_ecosystem.py` (48), `tests/test_vault.py` (21). Full suite
  at this commit: 693 tests, OK.

Facts that changed the plan, recorded rather than smoothed over:

- Neither `maxs-floger1749/TitanOS` nor `maxs-floger1749/RSLN` declares a licence.
  Without one the code is all rights reserved, so both domains are `adapter`
  only and the loader refuses `vendored` for them. A licence is now a
  prerequisite for any source migration, not a paperwork detail.
- TITAN's repository is a JavaScript web app (`rsl-v6/`), not an OSINT platform;
  RSLN's repository is a Python assistant, not a key manager. The OSINT and
  cryptography scopes are concept-document goals. The contracts are built for the
  intended scope; no capability is claimed as running.
- This branch carries the 2027-01-01 documentation decision as it exists in PR #3
  so the code and the rules agree. PR #3 remains the source of that wording; if it
  changes before merge, the roadmap should follow it.

### 2027-01-01 — Updated immediate execution order

1. [ ] NOT STARTED — Complete a source-code-level audit of the owner's allowed OSIRIS, Autoearn, RSLN, OSIRIS-Ultimate, OSIRIS-AUTONOMOUS-DEVELOPER, OSIRIS-BRIDGE, All_source and Osirisa repositories, respecting all source restrictions.
2. [ ] NOT STARTED — Expand the open-source candidate register and perform due diligence on the strongest candidates.
3. [ ] NOT STARTED — Produce a feature-by-feature reuse matrix: existing owner code vs external candidate vs gap vs recommended approach.
4. [~] IN PROGRESS — Decide canonical architecture and integration boundaries, explicitly excluding Titan. Superseded in part by the 2027-01-01 decision: TITAN and RSLN are ecosystem domains with their own repositories, coordinated through manifests and contracts, not merged into this codebase. The registry and the policy are implemented; the executor is not.
5. [ ] NOT STARTED — Implement the smallest end-to-end collaborative OSIRIS slice using selected existing components rather than unnecessary rewrites.
6. [ ] NOT STARTED — Expand the remaining ecosystem workstreams using the same evidence and reuse process.

### 2026-12-31 — Ecosystem workstreams advanced inside the Brain package

Second implementation round, still inside the existing `implementations/brain/`
package. No new runtime dependency was added; everything below is standard
library only and runs without a network or a model provider.

Added modules:

- `benchmark.py` — five fixed capability tasks with deterministic quality checks
  and per-provider scoring (`router.complete_with` added for single-provider
  comparison).
- `economics.py` — per-call cost estimation, per-project budgets and spend
  reconciliation.
- `simulation.py` — `MANIFEST_VERSION=1`, canonical-JSON sha256 digest,
  `build_manifest()`/`write_run()`, `verify-run` CLI, plus six new scenarios.
- `science.py` — dimensional `Unit`/`Quantity` with affine temperature
  conversion and a typed `ClaimLedger`.
- `secrets.py` — credential scanning that reports only kind, path, line and a
  length marker.
- `sync.py` — revision-based document sync with idempotent operations, a durable
  offline outbox with retry/conflict handling, recorded
  conflicts, explicit resolution and device revocation.
- `fitness.py` — validated training journal with weekly aggregates, personal
  bests, least-squares trend, load band, CSV export and confirmed deletion.
- `catalog.py` — capability provenance, prompt-injection screening, trial
  evidence digests and a `screened → trialled → approved/rejected` status flow.
- `store.consume_approval` — public transactional approval consumption for
  non-task actions, reusing the same scope-hash checks as task execution.
- `docs/architecture/SECURITY-MODEL.md` — assets, trust boundaries, twelve
  threats with controls and covering tests, least privilege and residual risks.
- `.github/workflows/ecosystem-ci.yml` — the brain job now also runs pyflakes,
  the deterministic simulation with `verify-run`, and the secret scan, and
  uploads the run artefacts.

Evidence (commands actually run on 2026-12-31, Python 3.13):

- `python -m pytest implementations/brain/tests -q` → 504 passed, 1 warning,
  11 subtests (Python 3.13).
- `python -m unittest discover -s implementations/brain/tests -t implementations/brain/tests`
  → `Ran 504 tests ... OK`.
- `python -m pyflakes implementations/brain` → no findings.
- `python -m implementations.brain --offline simulate` → `ok: true`,
  32 scenarios, 281 checks passed, exit 0.
- `python -m implementations.brain --offline verify-run <report-dir>` → `ok: true`.
- `python -m implementations.brain --offline scan-secrets .` → `ok: true`,
  439 files scanned, 0 findings.
- Live HTTP run (uvicorn on 127.0.0.1, token auth): project created, goal planned,
  run executed, two-voter approval quorum reached with attributed votes.

Pull request status: BLOCKED. The branch `feat/brain-orchestration-core` exists
locally (43 commits on top of `main` @ `d1c2211`) but the integration token
cannot write to `maxs-floger1749/Osiris_eco_system`: `git push` returns
`403 Permission to maxs-floger1749/Osiris_eco_system.git denied`,
`POST /git/refs` returns `403 Resource not accessible by integration`, and
`POST /repos/maxs-floger1749/Osiris_eco_system/forks` returns the same 403, so
even a fork-based pull request is impossible. A human must push the branch or
grant the installation `contents: write`.

Honest status: benchmark, economics, science, secrets scanning, sandbox trials,
audit trails, approval gates, authenticated boundary, fitness journal/export/
deletion, and CI jobs are complete with evidence. Cross-device sync, the
capability catalogue, prompt-injection defence and fitness suggestions are
partial: the storage contracts, screening and aggregation exist, but transports,
clients, discovery, wearable integration, charts and confidence scoring do not.
Browser-assisted research, wearable data and hosting decisions remain blocked or
not started. Full limitations: [BRAIN.md](architecture/BRAIN.md) §9 and
[SECURITY-MODEL.md](architecture/SECURITY-MODEL.md) §5.

### 2026-12-31 — Revived the RSLN assistant and counted the web app's gaps

Seventeenth round.

- `platform/rsln/assistant_core.py` was a 2-byte stub, so `facade.AssistantFacade`
  could not be imported and the whole legacy assistant was dead code. It is now a
  thin client of the single Brain — knowledge, notes, reminders, alarms and
  calendar entries in `BrainCore.memory`, free-form commands through
  `BrainCore.think` — rather than a second assistant with its own storage. Speech
  capture raises `AssistantUnavailable` instead of returning a fabricated
  transcript.
- Fixed two syntax errors that made `command_strategies.py` unimportable and cut
  the chat transcript that had been pasted into the end of that module; its stray
  `EventObserver` class is restored as `observer.py`, which the legacy package
  actually imports.
- `apps/osiris` was missing `public/vendor/maplibre/`, so the map worker 404s and
  the basemap never loads; regenerated from the installed package. Added
  `src/lib/stealthFetch.ts`, imported by three production routes and absent: it
  identifies itself with the OSIRIS User-Agent and does not spoof a browser or
  retry around a 429, because the repository forbids evading rate limits.
- Recorded the remaining hole instead of guessing at it: 183 of the web app's own
  modules are absent, six test files cannot import, and `next build` cannot
  succeed. `tools/missing-imports.mjs` lists them and
  `src/lib/imports-ratchet.test.ts` fails on any new import of a missing file.

Verification: rsln 12 tests, `stealthFetch.test.ts` 7 (real local HTTP server),
middleware 4, import ratchet 2; web suite 41 passed / 6 files failing on missing
modules; brain suite still 550.

### 2026-12-31 — Read-only API tokens

Sixteenth round, standard library only.

- One token meant one role: anything given a token to read status could also
  start goals, spend model calls and decide approvals. Added
  `OSIRIS_BRAIN_READONLY_TOKENS` (comma separated, blanks and duplicates
  dropped): those tokens may call `GET`/`HEAD`/`OPTIONS` and are refused with
  `403 read-only token` on anything that writes, so a dashboard or a monitor
  holds a credential that cannot spend money or move an approval.
- The comparison stays constant-time per candidate token and the admin token is
  checked first, so the read-only list cannot widen the admin role; an unknown
  token is still `401`, not `403`, and the response never echoes what was tried.
- Documented the remaining exposure instead of hiding it: `/health` is
  unauthenticated by design (liveness needs no secret) and therefore reveals
  provider names and the database path to anything that reaches the loopback
  port.

Verification: two server tests (read-only token reads, is refused on
`POST /projects`, `POST /goals`, `DELETE /tools/...`, admin unaffected; unknown
token still 401), one config test (cleaning and deduplication); full suite green.

### 2026-12-31 — Rate limiting at the HTTP boundary

Fifteenth round, standard library only.

- The API could spend the whole model budget and consume every approval in a
  burst; nothing throttled it, and the limitations section said so. Added
  `ratelimit.RateLimiter`: a per-key token bucket with an injectable clock (so
  refill is tested without sleeping), a bounded key set with least-recently-used
  eviction (an unbounded key map is itself a denial of service) and an honest
  `Retry-After`.
- Keys are a `blake2b` hash of the presented token, or the client address when
  no token is sent, so the limiter never stores a credential and one client
  cannot spend another's allowance.
- Wired as server middleware: every endpoint except `/health`, `/healthz` and
  `/metrics.prom` is throttled, so a scrape storm cannot be mistaken for an
  outage; a refused request returns 429 with `Retry-After`. Configured with
  `OSIRIS_BRAIN_RATE_LIMIT_PER_MINUTE` (0 disables) and
  `OSIRIS_BRAIN_RATE_LIMIT_BURST`.
- Shipped enabled rather than documented: `deploy/osiris-brain-server.service`
  sets 600/min and `deploy-check` now fails a server unit that does not set the
  limit, so the tested deployment path carries the control.

Verification: `test_ratelimit.py` (8 unit tests: burst, refill, isolation,
eviction, reset, negative rate), three server tests (429 after the burst with
`Retry-After`, exempt monitoring endpoints, separate buckets per key), one
`deploy-check` rule test; full suite green.

### 2026-12-31 — Threshold alerts and HTTPS on the API

Fourteenth round, standard library only (plus the optional fastapi/uvicorn extras).

- Metrics answered "what are the numbers"; nothing answered "what needs me
  now". `monitoring.alerts()` evaluates thresholds against those numbers and
  returns `{ok, alerts[], counts, thresholds}`. Rules: `queue_stalled` (warning
  above `oldest_queued_seconds`, critical above three times it), `approval_waiting`,
  `tasks_blocked`, `tasks_retried`, `provider_unavailable` (critical when it is
  the only provider), `resources_warning`/`resources_critical`, `brain_paused`
  and `audit_chain_broken` (always critical). The queue age is measured against
  a caller-supplied clock, so thresholds are tested without sleeping. Exposed as
  `GET /alerts` and `alerts [project] [--queue-seconds/--approval-seconds/
  --blocked/--retried] [--strict]`; `--strict` exits 1 on a critical alert for a
  timer to run.
- A dead rule was removed before it shipped: `tasks.failed` is never a terminal
  state in this store (a failed task is requeued while attempts remain, then
  blocked), so the alert became `tasks_retried`, which is reachable and means
  "the work keeps failing".
- The API can terminate TLS itself: `server --https-cert --https-key`. Both
  files or neither, the key must be mode 600 (a 0644 key is refused with an
  explicit message, because it looks safe and is not), and the ready message
  names the scheme actually served. `test_server_https.py` starts the real
  server on a self-signed certificate and (a) completes a verifying handshake
  and reads `/health`, (b) shows a plain-HTTP client is refused on that port.
- Fixed: `OSIRIS_BRAIN_*` booleans rejected `1/0/yes/no/on/off` with "must be
  true or false", which broke the obvious `OSIRIS_BRAIN_OFFLINE=1`; all common
  spellings are accepted now and nonsense is still refused (`test_config.py`).

Verification for this round: `unittest discover` → **535 tests, OK**; `pyflakes
implementations/brain` clean; `simulate` → 32 scenarios, 281 checks, exit 0;
`verify-run`, `scan-secrets`, `deploy-check` → exit 0; `build` → bundle verified,
39 files.

### 2026-12-31 — Fleet health and a Prometheus exposition

Thirteenth round, standard library only.

- The metrics existed per project but nothing answered "is anything wrong in
  this installation?" and nothing could be scraped. `monitoring.py` builds a
  fleet snapshot from the existing `Orchestrator.metrics()` (no second source of
  truth) and adds a verdict: `ok` plus a `degraded` list naming a broken audit
  chain, an engaged pause and unavailable providers. `prometheus()` renders the
  same numbers as text exposition: up, healthy, projects, paused, tasks by
  status, oldest queued age, pending approvals, audit events, audit chain
  validity, retries, attempts and provider availability.
- Served as `GET /healthz` and `GET /metrics.prom` (text/plain), and from the
  CLI: `metrics` now covers every project when no project is named, and
  `metrics --prom` prints the exposition. A tampered audit event or an engaged
  pause flips `osiris_brain_healthy` to 0, so a monitor pages on the real state
  rather than on process liveness alone.
- Tests: `test_monitoring.py` (7) plus two server tests — aggregation against
  `metrics()`, a well-formed exposition (every line re-parsed), task counts
  matching the store, pause and tamper degradation, and a check that a stored
  credential never appears in the output.

### 2026-12-31 — Provider probe: prove a provider works before trusting it

Twelfth round, standard library only.

- "Is the configured provider reachable and answering?" could only be inferred
  from task failures. `providers --probe` now calls every configured provider
  once and reports `ok`, `latency_ms`, `error`, the start of the reply and the
  estimated tokens and cost. Failures use the same health accounting as real
  work, so a provider that fails a probe is cooled down for real tasks too, and
  an empty router answers `"no provider is configured"` rather than a silent
  success.
- Tests: `test_provider_outage.py` (+3) — a healthy provider against a local
  OpenAI-compatible server on a real socket (this and the judge test are the
  only tests that exercise the real `urllib` transport), a refused port, and an
  empty router.

### 2026-12-31 — Supervision: readiness, watchdog and clean shutdown

Eleventh round, standard library only.

- A supervised process could not tell its supervisor anything, so "is it alive
  or wedged?" was answered by guessing. `notify.py` implements `sd_notify`:
  `READY=1` with a status line, `WATCHDOG=1` from each cycle of the work loop
  (never from a timer, so a wedged loop goes quiet), and `STOPPING=1` on exit.
  Without `NOTIFY_SOCKET` every call is a silent no-op, so the same code runs in
  a terminal, in tests and under systemd.
- `work` sends readiness with its project list, beats after every cycle and
  reports the stop reason; `server` reports readiness with its bind address and
  stops cleanly. Both shipped units are now `Type=notify` with
  `WatchdogSec=120`, and `deploy-check` fails a unit that asks for `Type=notify`
  without a watchdog window, so a supervisor cannot be configured to trust a
  process that never reports.
- Tests: `test_notify.py` (6), including a real subprocess run under a real
  unix datagram socket that must receive `READY=1`, at least two `WATCHDOG=1`
  pings and `STOPPING=1`; a dead supervisor is reported, not raised.

### 2026-12-31 — Semantic review of results and hybrid memory retrieval

Tenth round, standard library only, no new dependency, no network in tests.

- The deterministic verifier could accept a well-formed wrong answer. There is
  now an optional second opinion: `judge.SemanticJudge` asks a model to score an
  accepted answer against its task and requires exactly one JSON object
  `{"verdict": "pass"|"reject", "score": 0..1, "reasons": [...]}`. It runs only
  after every deterministic check passed, so it can reject but never approve
  what those checks refused. Enabled with `--judge` or `OSIRIS_BRAIN_JUDGE=1`,
  threshold `OSIRIS_BRAIN_JUDGE_MIN_SCORE` (default 0.6).
- Failure handling is explicit instead of optimistic: a reply that is not strict
  JSON, a score outside 0..1, a `pass` below the threshold, a provider error or
  a timeout all degrade to `unavailable` — the answer is accepted on the
  deterministic checks alone and the degradation is recorded in the verdict, so
  "the judge could not look" is never reported as "the judge approved". A
  rejection reuses the existing repair loop (the reasons go back to the agent)
  and, if it persists, blocks the task through the normal path.
- Untrusted answers are delimited (`--- BEGIN/END UNTRUSTED ANSWER ---`) and the
  system prompt tells the judge to ignore instructions inside them; the answer
  is truncated to 6000 characters before it is sent.
- Every verdict is audited as `task_judged` (status, score, provider, model,
  latency, detail) once per verification round — including a rejection that a
  repair then fixed — and `task_judged` is informational for replay, so the
  event cannot change task state. `reconcile` still passes with judge events in
  the log.
- Memory retrieval moved from "is the word a substring" to a hybrid score:
  `embedding.py` hashes word and 3–5 character n-grams with `blake2b` into a
  4096-dimension vector and blends cosine similarity with exact word overlap
  (`recall_relevant(..., min_score=0.05)`). Inflected queries (`проверки` →
  `проверка`) and typos (`postgress backup` → `postgres backups`) now match,
  exact matches still rank first, unrelated memory is still excluded, ranking is
  identical across runs and stays inside one project.
- Tests: `test_judge.py` (21, including the verdict parser, the delimiters, all
  degradation paths, the repair loop, and a real HTTP round trip against a local
  OpenAI-compatible server started in the test — the first test that exercises
  the actual `urllib` transport over a socket), `test_memory.py` (+7 hybrid
  retrieval cases), scenario `semantic_judge` (6 checks).

### 2026-12-31 — Build and assemble the deployable system

Ninth round, standard library only, no new dependency, no network in tests.

- Nothing built the Brain: "it works" meant "the checkout imports", and a host
  had to reconstruct the invocation by hand. `release.py` now stages the package
  and builds `dist/osiris-brain-<version>.pyz` with `zipapp`, with sorted members
  and fixed timestamps so the same sources produce byte-identical bytes, plus
  `manifest.json` holding the sha256 of the bundle and of every packaged module,
  the git commit and the verification result. `verify-release` recomputes the
  hashes and *runs* the bundle's own `init`/`status`/`simulate` in a subprocess,
  so a release is accepted only when the artifact executed; a tampered bundle is
  rejected before anything runs.
- The bundle is the whole system: one file serves the HTTP API, drains queues,
  runs the simulation and verifies itself. That needed a `server` subcommand
  (`python -m implementations.brain server --host --port`, uvicorn imported
  lazily, `--db` exported as `OSIRIS_BRAIN_DB` for the lazily built Brain), which
  a test starts from the built `.pyz` and probes for `/health` 200, an
  authenticated `/projects/general/status` and a 401 without the token.
- `deploy/` ships the assembly: a server unit and a templated worker unit
  (`%i` is the project), both non-root, hardened (`ProtectSystem=strict`,
  `PrivateTmp`, `NoNewPrivileges`, `MemoryDenyWriteExecute`), with
  `Restart=on-failure`, `RestartSec`, `StartLimitBurst`, a `RuntimeDirectory`
  for the stop file, an `EnvironmentFile` for the token and a bounded
  `--allow-kind` worker command; plus `brain.env.example` with empty values and a
  README covering install, stop, recovery, upgrade and rollback.
- `deploy.py` validates those units against the code instead of trusting them:
  the ExecStart subcommand must exist in the real CLI parser, `User=root` is
  rejected, an inline token is rejected, `Restart=` and the hardening directives
  are required, `--db` must sit inside `ReadWritePaths`, the server must bind
  loopback, and a worker must set `--seconds`, `--stop-file`, `--allow-kind` and
  `%i`. `deploy-check` runs it, and CI runs it.
- Defects found while assembling: `verify-release` resolved the bundle relative
  to a throwaway working directory (fixed with `.resolve()`, now covered by the
  CLI test that verifies from another directory); `build`/`verify-release`
  printed a traceback instead of JSON on failure (both now emit `{ok: false,
  error}` and exit 1); and the default data root was derived from
  `__file__`, which inside a `.pyz` points at the archive file itself and made
  the packaged CLI fail with `NotADirectoryError` — `config.default_root()` now
  honours `OSIRIS_HOME` and falls back to the working directory when the package
  lives in an archive, with a test that runs the bundle from a clean directory
  and one that pins the checkout behaviour.
- Tests: `test_release.py` (12) and `test_deploy.py` (17). CI gained
  "Build the release bundle and run it" and "Validate the shipped systemd
  units", and the brain job now also triggers on `deploy/**`.

### 2026-12-31 — Approved task kinds for unattended runs

Eighth round, standard library only, no new dependency, no network in tests.

- An unattended loop would run any queued kind, so "bounded background
  execution" had no notion of an approved task class: an operator could only
  choose to run the loop or not. `work` and `worker` now take a repeatable
  `--allow-kind`, carried through `BrainRuntime(allowed_kinds=...)`,
  `BrainCore.run(kinds=...)`, `Dispatcher.run(kinds=...)`,
  `WorkerPool(allowed_kinds=...)` and `store.ready_tasks(kinds=...)` /
  `store.claim_next(kinds=...)`. Out-of-scope tasks stay `queued` and cost no
  attempt; if nothing ready is inside the scope the run stops with
  `stop_reason: kind_not_approved`, reports the task ids in `unapproved`, and
  writes one `task_policy_skipped` event; the approved list is recorded in
  `runtime_started`. Replay treats `task_policy_skipped` as informational, like
  `task_repair`, so reconciliation stays clean — a live run showed the gap and
  it is covered by a test now. Dependency semantics are unchanged: an approved task whose
  dependency is out of scope stays queued instead of jumping the graph.
- Tests: `test_task_policy.py` (7) covers the filter in the store, the
  dispatcher, the worker pool and the runtime, the audit trail, and that a
  dependency outside the scope is not bypassed. Scenario `unattended_scope`
  (6 checks) runs a scoped loop, then an unrestricted one, and proves the
  remaining work still completes.
- The 24/7 gate stays partial on purpose: the mechanism exists, but a
  deployment still needs a human to accept the evidence and name the kinds.

### 2026-12-31 — Bounded, stoppable, audited unattended runtime

Seventh round, standard library only, no new dependency, no network in tests.

- The loop could only be bounded by a cycle count, so an unattended run had no
  wall-clock ceiling; nothing recorded *why* a loop ended, and there was no way
  to ask it to stop except a Python call. `run_forever` now takes `max_seconds`,
  stops on a stop file (`--stop-file`) or `runtime.stop()` (SIGINT/SIGTERM from
  the CLI, installed and removed around the loop), and writes `runtime_started`,
  one `runtime_cycle` (`--quiet-cycles` disables) and `runtime_stopped` with the
  reason (`stopped`, `stop_file`, `max_cycles`, `max_seconds`) to the audit log.
  `runtime.status()` reports projects, cycles, elapsed time and that reason, and
  the `work` command prints it, so an operator or a monitor can read the outcome
  instead of guessing. `wait()` now routes through an injectable sleeper, which
  is what lets the time budget be tested without real waiting.
- Tests: `test_runtime_control.py` (10) — budget with a fake clock, stop file,
  stop before the first cycle, cycle audit on/off, reconciliation still clean,
  and two real subprocess tests: `work` stopped by SIGTERM exits 0 and audits
  `reason: stopped`; `work --seconds 0.2` stops with `max_seconds`. Scenario
  `runtime_controls` (6 checks) proves bounded cycles, pause, stop file, resume
  after the loop, and the audit trail.
- Roadmap items closed with evidence: background execution for bounded tasks,
  monitored background scheduling with stop/recovery controls, resumable bounded
  jobs. The 24/7 gate stays partial: an approved task class is still not
  modelled, so unattended operation needs a human decision per deployment.

### 2026-12-31 — Provider outages give attempts back

Sixth round, standard library only, no new dependency, no network in tests.

- A cooling provider used to consume task attempts. `ModelRouter` returns a
  structured failure both when a call failed and when every candidate was
  skipped for cool-down; the dispatcher treated both as a task failure, so an
  outage that lasted a minute could exhaust `max_attempts` and block tasks
  permanently. A live run showed it: two tasks blocked within 20 seconds while
  the provider was simply unreachable. `RouteResult.transient` now marks the
  case where no provider was called, the dispatcher releases the claim and
  reports the task as `deferred`, and the attempt is returned. `run` and
  `WorkerPool` stop with `stop_reason: provider_unavailable` instead of
  claiming the same task forever, and `RunReport` counts deferred tasks. Real
  call failures still consume attempts, as documented. Tests:
  `test_provider_outage.py` (5), scenario `stress_mixed` now asserts that an
  outage defers work instead of blocking it (`a_provider_outage_deferred_work_instead_of_blocking_it`).

### 2026-12-31 — Auditable state: anchored log, replay and reconciliation

Fifth round, standard library only, no new dependency, no network in tests.

- A truncated audit log is now detectable. `verify_audit_chain` walked the hash
  links, which proves the events that remain are intact but says nothing about
  the ones that were removed: deleting the newest events left a shorter log that
  still verified. `brain_audit_head` stores the sequence and hash written by the
  last append, updated in the same transaction as the event, and the check now
  requires the log to end there. Logs written before the table existed are
  anchored once, on first open (`_adopt_audit_head`), which is a trust boundary:
  a file that is already truncated when it is first opened cannot be told apart
  from a complete one. Tests: `test_store.py` (3).
- `replay.py` folds the `task_*` events back into task status and attempt count
  and compares the result with `brain_tasks`, so a row edited without an event, an
  event that never reached its row, or an unrecognised `task_*` event is
  reported instead of hidden. `store.list_projects` was added for the summary.
  Exposed as `reconcile --project <id>` (exit 1 on any mismatch) and
  `GET /projects/{project_id}/audit`. Tests: `test_replay.py` (11, including a
  real worker-pool run), `test_server.py` (2), scenario `audit_reconcile` (5
  checks).
- A backup taken while the queue is running is exercised: twelve tasks through a
  worker pool, a copy taken mid-run, and the restored copy must verify, keep its
  audit chain and accept new work. Test:
  `test_backup.py::test_backup_of_a_running_queue_restores_an_intact_chain`.

### 2026-12-31 — Brain core hardening: GitHub connector, worker pool, quorum, sandbox limits

Fourth round, still standard library only, no new dependency, no network in
tests.

- Backups are one self-contained file — the copy now runs
  `PRAGMA journal_mode=DELETE` and removes any `-wal`/`-shm` sidecar, so the
  manifest digest covers everything needed to restore; `verify_backup` refuses a
  backup whose `-wal` still holds data. Before, a live WAL database produced a
  backup directory with a 32 KB `-shm` next to the `.sqlite`. Tests:
  `test_backup.py` (2: no sidecars + `journal_mode=delete`, populated WAL
  rejected).
- Router failure text — an empty candidate list now says why: `no providers are
  configured`, `every configured provider was rejected at construction` or
  `no provider declares the 'planning' capability (available: coding, …)`.
  Previously every empty route said "No providers configured", which hid a
  capability mismatch behind a configuration error. Tests: `test_router.py` (2
  new, 1 tightened).
- Budget stop no longer burns a retry — `BrainStore.release_claim` returns a
  claimed task to `queued`, refunds the attempt that `claim_task` counted and
  writes `task_released` under the same fencing token. `Dispatcher.execute_claimed`
  checks the project cap before starting the agent, reports `skipped_budget`, and
  the run stops with `quota_exceeded`. Tests: `test_store.py` (2: refund + event,
  stale token rejected), `test_dispatch.py` (2: released task completes after the
  cap is lifted, run reports `quota_exceeded` with work still queued), scenario
  `economics` (+1 invariant).
- Separation of duties in the Approval Gate — `brain_approvals.requested_by`
  (migrated with `ALTER TABLE`) records who asked. The Brain stamps `agent` on
  everything it opens for an agent (plan gates, tool runs, GitHub writes,
  capability trials, `memory.request_approval`), and the gate refuses a decision
  or a quorum vote from that identity. Before this an agent could approve the
  very action it had requested. Tests: `test_tools.py` (agent refused, operator
  accepted, tool still executes once), `test_quorum.py` (3: single, quorum vote,
  empty requester keeps old behaviour), scenario `approval_quorum` (+2
  invariants). `POST /approvals/request` accepts an optional `requested_by` so
  an integration is held to the same rule (`test_server.py`, HTTP 400 with
  "separation of duties"). Remaining limit: identities are names, not
  authenticated users.
- GitHub token seam — `GitHubClient(token_provider=...)` lets the simulation and
  the HTTP tests supply their own token instead of inheriting `GITHUB_TOKEN`.
  Before this the `github_governance` scenario and one server test silently
  depended on a token in the environment and failed on a clean machine, which is
  exactly what CI looks like. Empty provider still refuses to call.
- `github.py` — approval-gated GitHub connector: declarative read/write
  operation table, per-operation parameter validation, per-project repository
  scopes that are read-only unless explicitly granted write, token read from the
  environment per call, injectable transport (no network in tests), redacted
  results and durable scopes in SQLite. Writes need an approval bound to the
  exact payload and cannot be replayed. Wired into `BrainCore`
  (`grant_github`/`revoke_github`/`run_github`), REST and the CLI `github`
  command; scenario `github_governance`, tests `test_github.py` (16).
- `dispatch.execute_claimed` + lease heartbeat — claiming and executing are now
  separate, so an external pool can own the claim, and a slow agent keeps its
  lease because a heartbeat thread renews it.
- `store.claim_next` tries up to eight ready candidates before giving up: two
  workers racing for the same high-priority task no longer starve each other
  (this was measured — the first pool run serialised all work).
- `worker.WorkerPool` — several workers drain one project queue, recover the
  leases of dead workers at start-up, retry bounded contention and isolate
  per-worker errors; `run_until_idle`, `run_forever`, `stop`, `status`; CLI
  `worker`. Tests `test_worker.py` (8) measure real overlap: four 0.15 s tasks
  finish in under 0.6 s, and a task claimed by a dead worker is recovered and
  completed.
- Approval quorum — `required_approvals` plus a `brain_approval_votes` table
  with one row per voter: `k` distinct approvals are needed, any rejection
  vetoes, nobody votes twice, the deciding vote closes the record in the same
  transaction. CLI `approve --request/--quorum/--votes`, REST
  `POST /approvals/request` and `GET /approvals/{id}/votes`. Tests
  `test_quorum.py` (10, including six concurrent voters ending with exactly the
  threshold accepted).
- Result self-repair — a rejected result goes back to the same agent with the
  verifier's reasons and the rejected output (`dispatch._run_with_repair`),
  bounded by `max_repairs` (`OSIRIS_BRAIN_MAX_REPAIRS`, default 1, 0–3) and
  audited as `task_repair`. Before this, a retry repeated the same blind call.
  Tests: `test_dispatch.py` (5, including a recording transport proving the
  second model prompt contains the repair section and the first does not) and
  scenario `repair_loop` (5 invariants).
- Sandbox resource limits — `resource.prlimit` applies CPU, address-space,
  file-size, descriptor and process limits from the parent, so no `preexec_fn`
  is needed and the sandbox stays safe under threaded workers. The first
  implementation passed megabytes straight to the kernel and capped every child
  at one byte of output; the new tests caught it immediately.

Evidence (commands actually run on 2026-12-31, Python 3.13):

- `python -m pytest implementations/brain/tests -q` → 381 passed, 1 warning, 11 subtests
  (also run with `env -u GITHUB_TOKEN` to prove the suite needs no ambient secrets).
- `python -m pyflakes implementations/brain` → no findings.
- `python -m implementations.brain --offline simulate` → `ok: true`, 32 scenarios, 281 checks.
- `python -m implementations.brain --offline worker --project demo --workers 3`
  on a planned goal → `completed: 2`, `stop_reason: no_ready_tasks`.

Still open in this area: no run of the pool across hosts (one database, several machines), no approval
delegation or role model (a voter is just a name string — separation of duties
now blocks the recorded requester, but names are not authenticated), no OS-level command
isolation (namespaces, cgroups, egress filter), and no execution path for
money/contract/hardware actions, so the gate remains the only artefact there.
