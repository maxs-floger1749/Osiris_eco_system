# Migration status

Updated: 2026-12-29

The target repository currently contains **328 tracked files** across the imported modules and migration documentation.

## Imported source files

The following source files have been copied from the original repositories into this repository. Files were fetched from the source default branches and written as individual commits. Original Git histories, tags, and branches have not been transferred.

### OSIRIS

- Root project metadata and deployment docs: Dockerfile, Compose files, Next.js/TypeScript config, license and security docs.
- Main Next.js page, layout, global styles and middleware.
- Main UI components for maps, aircraft, cameras, alerts, news, markets, OSINT panels, navigation and visualization.
- Selected library modules for AI runtime, geospatial logic, OSINT helpers, SSRF guard, HTTP helpers, cache, sanctions, places and aircraft data.
- Selected API routes and tests for flights, earthquakes, news and public CCTV, including Texas and Netherlands feeds.
- Selected assistant core, runtime, security policy and PostgreSQL storage modules.
- OSIRIS documentation set and Intel service files.

### Autoearn

- Main app, CRM/sales modules, configuration and requirements.
- AI, autonomous, learning, main runner and scoring modules.
- Agent modules, core planning/learning/memory/safety modules.
- Unit tests for app and sales logic.

### All_source

- Docker Compose, backend FastAPI app, SQLAlchemy models/database layer, requirements, Alembic setup and initial migration.
- Frontend React/Vite app, styles, Nginx config and Docker build files.
- Developer and architecture docs, environment template and backend API tests.

### OSIRIS Autonomous Developer

- Python package modules, CLI, planner, policy, sandbox, store, worker and approval components.
- Approval/protected-path policies, master roadmap, launch/operations documentation, deployment environment template and unit tests.

### RSLN

- Main Python assistant/GUI modules, command strategies, data models, facade, file system and plugin manager.
- Assistant package, configuration templates and the Python utility library.

### OSIRIS-Ultimate

- Android Gradle project configuration, manifest, Kotlin application/service classes, HUD asset and unit test.

### TitanOS

- RSL v6 HTML, CSS, JavaScript and Node server/package metadata.

### Osirisa

- Training scripts, requirements, documentation and launcher.

### OSIRIS-BRIDGE

- README and protocol documentation only. Private inbox/outbox contents were not copied.

## Not yet migrated

- Full OSIRIS source tree: many UI components, API routes, libraries, generated datasets, static assets and workflow files remain untransferred.
- Remaining Autoearn, All_source, RSLN and platform source files not listed above.
- Full OSIRIS-Ultimate resources, native libraries and Android resource tree.
- Full TitanOS/Osirisa repository contents.
- Git history, tags, branches, release artifacts and LFS/binary objects.
- OSIRIS-CORE remains an external source only.

## Explicit exclusions and safety boundaries

- Do not download or unpack OSIRIS-CORE archives.
- Never access, enumerate, copy, stage, upload or modify `.osiris_data/` or anything beneath it.
- Do not copy private bridge inbox/outbox messages, secrets, credentials, personal/device data, private logs, runtime databases or generated local state.
- Do not run deployment scripts, autonomous workers, database migrations, or production actions as part of this migration.

## Validation status

The listed files were written to the target repository and selected files were fetched back for verification. No integrated dependency install, build, unit-test suite, Android build, database migration, or runtime integration test has been executed. The repository is an integration workspace, not a production-ready unified application. Imports and package paths may require adjustment before the projects can run together.
