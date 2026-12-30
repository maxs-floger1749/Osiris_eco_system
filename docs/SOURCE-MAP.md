# Source map

Original repositories remain authoritative until a reviewed migration is complete. The target currently contains **328 tracked files** (including repository documentation and configuration). This is a partial source import, not a complete mirror.

| Project | Source | Destination | Import status |
|---|---|---|---|
| OSIRIS | https://github.com/maxs-floger1749/OSIRIS | `apps/osiris/` | Partial: main UI, selected components/libraries/API routes, assistant core, Intel service and docs |
| OSIRIS-Ultimate | https://github.com/maxs-floger1749/OSIRIS-Ultimate | `platform/osiris-ultimate/` | Partial: Gradle config, manifest, selected Kotlin files, HUD asset and test |
| OSIRIS-BRIDGE | https://github.com/maxs-floger1749/OSIRIS-BRIDGE | `platform/osiris-bridge/` | Docs only; private inbox/outbox excluded |
| OSIRIS-AUTONOMOUS-DEVELOPER | https://github.com/maxs-floger1749/OSIRIS-AUTONOMOUS-DEVELOPER | `platform/autonomous-developer/` | Partial: Python package, tests, policies, roadmap and operations docs |
| Autoearn | https://github.com/maxs-floger1749/Autoearn | `apps/autoearn/` | Partial: app, CRM, AI/core/agent modules and tests |
| All_source | https://github.com/maxs-floger1749/All_source | `apps/all-source/` | Partial: FastAPI backend, React/Vite frontend, Docker, Alembic and docs |
| RSLN | https://github.com/maxs-floger1749/RSLN | `platform/rsln/` | Partial: assistant, GUI, command strategy, configuration and utility modules |
| Osirisa | https://github.com/maxs-floger1749/Osirisa | `platform/osirisa/` | Partial: training scripts, requirements, docs and launcher |
| OSIRIS-CORE | https://github.com/maxs-floger1749/OSIRIS-CORE | External link only | Blocked by source-project safety boundary; no archives downloaded or unpacked |

TitanOS is explicitly excluded from OSIRIS. Its previously imported files were removed from this destination after the owner's direction; the original `maxs-floger1749/TitanOS` repository remains untouched and is not an OSIRIS dependency.

## Status vocabulary

- **Pending** — not yet transferred.
- **Partial** — selected tracked files copied; remaining source tree is not mirrored.
- **Transferred** — all approved tracked files copied and source commit recorded.
- **Validated** — tests and security checks completed.
- **Blocked** — requires owner approval or has a safety/technical blocker.

## Migration invariants

- Preserve each project in its own directory until dependency and runtime boundaries are reviewed.
- Never access, enumerate, copy, stage, upload or modify `.osiris_data/` or anything beneath it.
- Do not copy private bridge inbox/outbox contents, secrets, credentials, personal/device data, private logs, runtime databases or generated local state.
- Do not download or unpack OSIRIS-CORE archives.
- No deployment, unattended autonomous execution, database migration, secret rotation, destructive operation or production action is part of this source import.

See [Migration status](MIGRATION-STATUS.md) for the imported file families and remaining work.

## Updated inventory — 2026-12-30

At destination commit `2cf449e`, the repository contains **667 tracked files**; `apps/osiris/` contains **404**, of which **359** are under `apps/osiris/src/`. The original OSIRIS source tree has 811 files under `src/`; 456 remain untransferred. OSIRIS remains Partial, not a complete mirror.

The latest CI run `52709279615` passed Brain pytest, OSIRIS Vitest, and OSIRIS TypeScript typecheck. Autonomous-developer and Autoearn jobs were skipped by path filters. The OI simulation backend/MCP route remain blocked pending per-run cost consent and private run-data authorization. The CCTV proxy is intentionally disabled to respect provider hotlink restrictions.
