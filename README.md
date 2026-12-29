# OSIRIS Ecosystem

Unified workspace for the OSIRIS and Autoearn project family.

> **Migration status:** repository scaffold created; source-code migration is not yet complete.

## Source projects

| Module | Original repository | Status |
|---|---|---|
| OSIRIS dashboard | https://github.com/maxs-floger1749/OSIRIS | Pending source transfer |
| OSIRIS Ultimate | https://github.com/maxs-floger1749/OSIRIS-Ultimate | Pending source transfer |
| OSIRIS Bridge | https://github.com/maxs-floger1749/OSIRIS-BRIDGE | Pending source transfer; sensitive local data excluded |
| Autonomous Developer | https://github.com/maxs-floger1749/OSIRIS-AUTONOMOUS-DEVELOPER | Pending source transfer; safety boundaries retained |
| Autoearn | https://github.com/maxs-floger1749/Autoearn | Pending source transfer |
| All-Source / ЕИП | https://github.com/maxs-floger1749/All_source | Pending source transfer |
| RSLN | https://github.com/maxs-floger1749/RSLN | Pending source transfer |
| TitanOS | https://github.com/maxs-floger1749/TitanOS | Pending source transfer |
| Osirisa | https://github.com/maxs-floger1749/Osirisa | Pending source transfer |
| OSIRIS Core | https://github.com/maxs-floger1749/OSIRIS-CORE | External source only; contents not copied |

## Planned layout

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
  SOURCE-MAP.md
  MIGRATION-PLAN.md
```

The layout is a target structure, not a claim that source files have already been moved.

## Safety and data handling

- Never copy, enumerate, stage, upload, or modify `.osiris_data/` or anything beneath it.
- Do not download or unpack OSIRIS-CORE archives. Keep it linked as an external source unless a separately approved, documented scope permits another approach.
- Do not migrate credentials, personal data, private device telemetry, private logs, camera/microphone/location data, or local databases.
- Keep secrets and generated/runtime data out of Git.
- Do not deploy, run migrations, rotate secrets, merge PRs, or perform destructive actions without explicit human approval.
- Review dependencies, licenses, and security posture before integrating modules.

See [Migration plan](docs/MIGRATION-PLAN.md) and [Source map](docs/SOURCE-MAP.md).
