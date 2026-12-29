# Migration status

Updated: 2026-12-29

## Completed modules (All 9 repositories synced to `main`)

| Source repository | Destination | Stack | Status |
|---|---|---|---|
| `OSIRIS` | `apps/osiris/` | Next.js / TypeScript | Transferred |
| `Autoearn` | `apps/autoearn/` | Python / AI Agents | Transferred |
| `All_source` | `apps/all-source/` | Fullstack (Python + Frontend) | Transferred |
| `OSIRIS-Ultimate` | `platform/osiris-ultimate/` | Android / Kotlin / JNI | Transferred |
| `RSLN` | `platform/rsln/` | Python Desktop Assistant | Transferred |
| `OSIRIS-AUTONOMOUS-DEVELOPER` | `platform/autonomous-developer/` | Python / Autonomous Worker | Transferred |
| `TitanOS` | `platform/titan-os/` | Node.js / Web OS | Transferred |
| `OSIRIS-BRIDGE` | `platform/osiris-bridge/` | Protocol / Inbox-Outbox | Transferred |
| `Osirisa` | `platform/osirisa/` | ML Training Pipeline | Transferred |

## Explicit exclusions
- `OSIRIS-CORE` (1.6 GB) remains an external source only (`https://github.com/maxs-floger1749/OSIRIS-CORE`).
- `.osiris_data/`, `.env*`, `*.db`, `*.sqlite*`, `node_modules/`, and `__pycache__/` are strictly excluded.
