# Phase 1 Memory Audit (2026-12-30)

- Branch: `phase1/canonical-contracts`
- Status: `[~] IN PROGRESS` (Partial: contracts and ledgers added; DB persistence and external `osiris-memory` diff pending)

## Compared implementations
1. `core/brain/memory.py` (Python, SQLite): `brain_memory`, `brain_decisions`, `brain_approvals` with `domain` and `kind`. No `expires_at`, `action_scope`, or execution-time revalidation.
2. `apps/osiris/src/assistant/storage/pg-store.ts` (TypeScript, PostgreSQL): `PostgresTaskStore`, `PostgresMemoryStore`, `PostgresSyncPublisher`.
3. CodeAgent Mobile `osiris-memory`: not present in this checkout; provenance and schema compatibility remain unverified.
