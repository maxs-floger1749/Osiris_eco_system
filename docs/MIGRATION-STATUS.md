# Migration status

Updated: 2026-12-29

## Imported files

The following source files were copied from the original repositories into this repository. These are file copies on the current default branches; original commit history and repository metadata were not transferred.

| Source repository | Source path | Destination |
|---|---|---|
| `Autoearn` | `app.py` | `apps/autoearn/app.py` |
| `Autoearn` | `sales.py` | `apps/autoearn/sales.py` |
| `Autoearn` | `config.json` | `apps/autoearn/config.json` |
| `Autoearn` | `requirements.txt` | `apps/autoearn/requirements.txt` |
| `Autoearn` | `README.md` | `apps/autoearn/README.md` |
| `OSIRIS` | `README.md` | `apps/osiris/README.md` |
| `OSIRIS` | `package.json` | `apps/osiris/package.json` |
| `All_source` | `README.md` | `apps/all-source/README.md` |
| `OSIRIS-BRIDGE` | `README.md` | `platform/osiris-bridge/README.md` |
| `OSIRIS-AUTONOMOUS-DEVELOPER` | `README.md` | `platform/autonomous-developer/README.md` |

## Not yet migrated

- The remaining source trees of OSIRIS, All_source, OSIRIS-BRIDGE, OSIRIS-AUTONOMOUS-DEVELOPER, OSIRIS-Ultimate, TitanOS, RSLN and Osirisa.
- Tests, lockfiles, assets, deployment files and supporting modules not listed above.
- Full Git histories and branches.

## Explicit exclusions

- `OSIRIS-CORE` remains an external source only. Its archives are not downloaded or unpacked.
- Never access, enumerate, copy, stage, upload or modify `.osiris_data/` or anything beneath it.
- Do not copy secrets, credentials, personal/device data, private logs, or runtime databases such as `data/autoearn.db`.

## Validation status

The imported files were fetched from their source repositories and written to this repository. No build, unit-test suite, or runtime integration test has been executed in this migration step. Treat the combined repository as an integration workspace, not a production-ready unified application.
