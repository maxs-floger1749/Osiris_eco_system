# OSIRIS Ecosystem

Unified integration workspace for the OSIRIS and Autoearn project family.

> **Migration status:** partial source import is underway. Selected application code, tests, configuration and documentation have been copied; this is not yet a complete or runnable monorepo.

## Imported modules

| Module | Original repository | Imported content |
|---|---|---|
| OSIRIS dashboard | https://github.com/maxs-floger1749/OSIRIS | Main UI, selected components/libraries/API routes, assistant core, Intel service and docs |
| OSIRIS Ultimate | https://github.com/maxs-floger1749/OSIRIS-Ultimate | Gradle setup, Android manifest, Kotlin service/activity classes, HUD asset and test |
| OSIRIS Bridge | https://github.com/maxs-floger1749/OSIRIS-BRIDGE | README and protocol docs only; inbox/outbox excluded |
| Autonomous Developer | https://github.com/maxs-floger1749/OSIRIS-AUTONOMOUS-DEVELOPER | Python package, policy, planning, worker, tests, roadmap and operations docs |
| Autoearn | https://github.com/maxs-floger1749/Autoearn | Main app, CRM, AI/core/agent modules, config and tests |
| All-Source / ЕИП | https://github.com/maxs-floger1749/All_source | FastAPI backend, React/Vite frontend, Docker, Alembic and docs |
| RSLN | https://github.com/maxs-floger1749/RSLN | Assistant modules, GUI, command strategies and utility library |
| TitanOS | https://github.com/maxs-floger1749/TitanOS | RSL v6 HTML/CSS/JS and Node server |
| Osirisa | https://github.com/maxs-floger1749/Osirisa | Training scripts, requirements, docs and launcher |
| OSIRIS Core | https://github.com/maxs-floger1749/OSIRIS-CORE | External source only; contents not copied |

## Repository layout

```text
apps/
  osiris/
  autoearn/
  all-source/
platform/
  osiris-bridge/
  autonomous-developer/
  titan-os/
  rsln/
  osirisa/
  osiris-ultimate/
docs/
  MIGRATION-PLAN.md
  MIGRATION-STATUS.md
  SOURCE-MAP.md
```

Each project remains in its own directory. No attempt has been made to merge frameworks, dependency graphs, databases or runtime processes yet.

## Safety and data handling

- Never access, enumerate, copy, stage, upload, or modify `.osiris_data/` or anything beneath it.
- Do not download or unpack OSIRIS-CORE archives.
- Private OSIRIS-BRIDGE inbox/outbox messages are excluded.
- Credentials, personal/device data, private logs, runtime databases and generated local state must stay out of Git.
- Do not run deployment scripts, autonomous workers, database migrations, or production actions as part of this source import.
- The All-Source authentication/authorization hardening is incomplete; do not expose it publicly or load confidential data until secured.
- The Autonomous Developer unattended kill switch must remain disabled until its documented sandbox, approval, CI and deployment gates are implemented and verified.

## Validation

Imported files were written to this repository; selected files have been fetched back to confirm they exist. No integrated install, build, test suite, Android build, database migration or runtime integration test has been run. Dependencies and package paths may need adjustment.

See [Migration status](docs/MIGRATION-STATUS.md), [Migration plan](docs/MIGRATION-PLAN.md), and [Source map](docs/SOURCE-MAP.md).
