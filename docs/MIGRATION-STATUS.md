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
| RSLN | `platform/rsln/` | Partial selected-file import; canonical source remains `maxs-floger1749/RSLN`; continue development in the source repository and reconcile through reviewed contracts/PRs |
| OSIRIS-AUTONOMOUS-DEVELOPER | `platform/autonomous-developer/` | Partial selected-file import |
| OSIRIS-BRIDGE | `platform/osiris-bridge/` | Documentation/protocol files imported; private inbox/outbox excluded |
| Osirisa | `platform/osirisa/` | Selected files imported; empty training data excluded |
| OSIRIS-CORE | External reference only | Not imported; archive download/unpack prohibited by existing source restriction |

TITAN is now in the wider OSIRIS Ecosystem roadmap as a separately maintained project domain. Its original source repository `maxs-floger1749/TitanOS` remains authoritative and must not be modified as part of monorepo migration. No full TITAN source import or runtime integration has been verified.\n\n| TITAN | `maxs-floger1749/TitanOS` | Separate source repository; not yet imported or integrated; future coordination through documented contracts and reviewed PRs |\n\n## Explicit exclusions and safety boundaries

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
