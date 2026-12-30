# Migration status

Updated: 2026-12-30

> This document describes the partial file import into this monorepository. It does not claim that all source repositories, Git histories, branches, binaries, or runtime integrations have been fully migrated. The master product roadmap is [OSIRIS Ecosystems Roadmap](OSIRIS-ECOSYSTEM-ROADMAP.md).

## Current known state

The destination repository contains a partial selection of files from several source repositories. Previous inventory notes recorded 328 tracked files at one checkpoint; later commits and additions may have changed that count. Re-count the current tree before publishing a new total.

| Source repository | Destination area | Current assessment |
|---|---|---|
| OSIRIS | `apps/osiris/` | Partial import; most source files remain to be assessed/imported |
| Autoearn | `apps/autoearn/` | Partial selected-file import |
| All_source | `apps/all-source/` | Partial selected-file import |
| OSIRIS-Ultimate | `platform/osiris-ultimate/` | Partial selected-file import; binary Gradle wrapper not imported |
| RSLN | `platform/rsln/` | Partial selected-file import |
| OSIRIS-AUTONOMOUS-DEVELOPER | `platform/autonomous-developer/` | Partial selected-file import |
| OSIRIS-BRIDGE | `platform/osiris-bridge/` | Documentation/protocol files imported; private inbox/outbox excluded |
| Osirisa | `platform/osirisa/` | Selected files imported; empty training data excluded |
| OSIRIS-CORE | External reference only | Not imported; archive download/unpack prohibited by existing source restriction |

TitanOS is explicitly excluded from OSIRIS. Its previously imported destination files were removed; the original source repository was not modified.

## Explicit exclusions and safety boundaries

- `.osiris_data/` and all descendants: never read, enumerate, copy, stage, upload, or modify.
- OSIRIS-CORE archives: do not download or unpack. Keep as an external reference and document integration contracts only.
- Credentials, tokens, private keys, private configuration, personal/device data, private logs, runtime databases, and private inbox/outbox contents are excluded.
- Binary artifacts and Git LFS objects may be absent.
- No source repository was intentionally deleted or modified as part of this destination import.

## Validation state

- File presence is not proof of working integration.
- Do not claim a full build or complete test suite passed unless it has actually been run and recorded.
- Some CI jobs have previously been skipped; a green workflow summary alone must not be interpreted as full test coverage.
- Full Git history, tags, and branches have not been proven preserved in this file-by-file import.

## Required next steps

1. Re-inventory all source repositories and the current destination tree.
2. Record source commit SHA and file-level provenance for each imported module.
3. Identify remaining approved files and exclusions without accessing prohibited paths.
4. Compare duplicate Brain and Memory implementations, including the separately supplied `osiris-memory` project, before integration.
5. Establish safe build/test workflows per module.
6. Update this document with measured file counts and evidence, not estimates.
7. Track product capabilities separately in the [Master Roadmap](OSIRIS-ECOSYSTEM-ROADMAP.md).

## Related documents

- [Master Roadmap](OSIRIS-ECOSYSTEM-ROADMAP.md)
- [Architecture Charter](architecture/OSIRIS-CHARTER.md)
- [AI-agent instructions](../AGENTS.md)
- [Source Map](SOURCE-MAP.md)
- [Migration Plan](MIGRATION-PLAN.md)


## Measured destination inventory — 2026-12-30

At destination commit `2cf449e`, GitHub's recursive tree reports **667 tracked files** overall, including **404 files in `apps/osiris/`** and **359 files under `apps/osiris/src/`**. The reviewed source OSIRIS repository has **811 files under `src/`**; **456 source files remain untransferred**. Counts are file-tree measurements, not proof of complete functionality.

OSIRIS migration status remains **Partial**. Selected CCTV providers, assistant modules, OI UI/research components, Vision/Lidar/map support, and tests have been restored. The OI simulation backend/MCP route remain deliberately blocked pending paid-call consent and run-data privacy hardening. The camera proxy remains disabled rather than bypassing provider restrictions.

## Latest validation evidence

- GitHub Actions run [52709279615](https://github.com/maxs-floger1749/Osiris_eco_system/actions/runs/52709279615): Brain pytest passed.
- The same run: OSIRIS Vitest passed and `tsc --noEmit` passed.
- Autonomous-developer and Autoearn jobs were skipped by path filters and are not validated by this run.
- No production build, deployment, merge, or unattended execution was performed.
- OSIRIS dependency installation still lacks a committed lockfile and uses `npm install --legacy-peer-deps`; reproducibility remains open.
