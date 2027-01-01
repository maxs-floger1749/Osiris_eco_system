# Source map

Original repositories remain authoritative until a reviewed migration is complete. The target currently contains **413 tracked files** (including repository documentation and configuration). This is a partial source import, not a complete mirror.

| Project | Source | Destination | Import status |
|---|---|---|---|
| OSIRIS | https://github.com/maxs-floger1749/OSIRIS | `apps/osiris/` | Partial: main UI, selected components/libraries/API routes, assistant core, Intel service and docs |
| OSIRIS-Ultimate | https://github.com/maxs-floger1749/OSIRIS-Ultimate | `platform/osiris-ultimate/` | Partial: Gradle config, manifest, selected Kotlin files, HUD asset and test |
| OSIRIS-BRIDGE | https://github.com/maxs-floger1749/OSIRIS-BRIDGE | `platform/osiris-bridge/` | Docs only; private inbox/outbox excluded |
| OSIRIS-AUTONOMOUS-DEVELOPER | https://github.com/maxs-floger1749/OSIRIS-AUTONOMOUS-DEVELOPER | `implementations/autonomous_developer/` | Partial: Python package, tests, policies, roadmap and operations docs |
| Autoearn | https://github.com/maxs-floger1749/Autoearn | `apps/autoearn/` | Partial: app, CRM, AI/core/agent modules and tests |
| All_source | https://github.com/maxs-floger1749/All_source | `apps/all-source/` | Partial: FastAPI backend, React/Vite frontend, Docker, Alembic and docs |
| RSLN | https://github.com/maxs-floger1749/RSLN | `platform/rsln/` | Partial: assistant, GUI, command strategy, configuration and utility modules; source repository remains authoritative for continued development |\n| TITAN | https://github.com/maxs-floger1749/TitanOS | Separate repository (not imported) | Separate OSINT/analysis project domain; future OSIRIS coordination/integration to be defined; no source migration claimed |
| Osirisa | https://github.com/maxs-floger1749/Osirisa | `platform/osirisa/` | Partial: training scripts, requirements, docs and launcher |
| OSIRIS-CORE | https://github.com/maxs-floger1749/OSIRIS-CORE | External link only | Blocked by source-project safety boundary; no archives downloaded or unpacked |

`implementations/brain/` is not imported from any source repository: it is the in-repository Brain module documented in [architecture/BRAIN.md](architecture/BRAIN.md). It therefore has no upstream commit to record, and it is excluded from the source-provenance table above.

TITAN is included in the wider OSIRIS Ecosystem roadmap as an independently maintained project. Its original `maxs-floger1749/TitanOS` repository remains authoritative and untouched by this documentation change; no code import or working integration is claimed.\n\n## Status vocabulary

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
