# ROADMAP_COMPARISON (generated 2026-12-30 17:06 UTC)

Status legend: `EXISTS`, `PARTIAL`, `MISSING`, `UNVERIFIED`, `REUSE CANDIDATE`, `REQUIRES REWORK`.

| Workstream | Status | Evidence in repo | Gap / Next step |
|---|---|---|---|
| A. Shared Brain, orchestration, and memory | PARTIAL | `core/brain/orchestrator.py`, `core/brain/memory.py`, `contracts/v1/sqlite_store.py`, `apps/osiris/src/assistant/storage/pg-store.ts` | Reconcile SQLite/Postgres stores; `osiris-memory` remains UNVERIFIED |
| B. Model Router and model independence | PARTIAL | `core/brain/router.py`, `core/brain/dispatcher.py`, `apps/osiris/src/assistant/core/multi-model-router.ts` | Add health checks, cost/quota policy, and live provider benchmarks |
| C. AI Discovery and web research | PARTIAL | `core/brain/web_guard.py` | Add sandboxed fetch adapter and source provenance catalogue |
| D. Collaborative Project Intelligence | PARTIAL | `contracts/v1/schema.py` (`ProjectSpec`, `TaskEnvelope`, `ApprovalRecord`), `core/brain/staged_runner.py` | Wire persistent project task graph and approval UI/endpoints |
| E. Simulation Engine | MISSING | None verified | Define pluggable run/result contract after Phase 1/2 |
| F. Scientific Intelligence | PARTIAL | `platform/rsln/`, `apps/all-source/` | Audit `platform/rsln/` math modules and connect citation checks |
| G. Voice Engine and conversational identity | PARTIAL | `core/brain/voice.py`, `platform/osiris-ultimate/` | Integrate real STT/TTS provider behind `VoiceEngine` with text fallback |
| H. Cross-device platform and synchronization | PARTIAL | `core/brain/client_sync.py`, `core/brain/server_auth.py` | Mount `/proposals` & auth middleware in `core/brain/server.py`; wire Android client |
| I. Fitness Intelligence | MISSING | None verified | Opt-in private module planned in Phase 6 |
| J. Robotics Engine and physical systems | MISSING | None verified | Digital-twin & safety envelope planned in Phase 7 |
| K. Autonomous Economy / Easy Automation | PARTIAL | `apps/autoearn/` (5 unit tests passing) | Connect opportunity scoring to `contracts/v1` approval gate |
| L. Security, governance, and reliability | PARTIAL | `core/brain/guard.py`, `core/brain/sandbox_patcher.py`, `core/brain/server_auth.py` | Enforce auth on all HTTP routes and isolate code execution container |
| M. Repository integration and migration | PARTIAL | `docs/MIGRATION-STATUS.md`, `docs/SOURCE-MAP.md` | Complete per-module build/CI verification without TitanOS or OSIRIS-CORE |
