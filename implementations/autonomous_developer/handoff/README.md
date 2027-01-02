# OSIRIS — AI Handoff Package

This directory is the transfer package for a new AI assistant. Read these files in order:

1. [MASTER_CONTEXT.md](MASTER_CONTEXT.md) — overall system, project boundaries, current status, rules, and continuation plan.
2. [OSIRIS.md](OSIRIS.md) — main OSIRIS product, features, architecture as documented in its README, and safe inspection limits.
3. [OSIRIS-CORE.md](OSIRIS-CORE.md) — known metadata and strict restrictions for the private core repository.
4. [OSIRIS-AUTONOMOUS-DEVELOPER.md](OSIRIS-AUTONOMOUS-DEVELOPER.md) — implementation inventory, launch gaps, and operational details.

## Important

- This package is a curated handoff, not a complete copy of any repository.
- It does not contain source code, secrets, credentials, personal data, private datasets, or repository archives.
- Information about OSIRIS-CORE is deliberately metadata-only.
- The new AI must verify current repository state before making changes. Do not assume this document is newer than the live repository.
- The main OSIRIS repository contains a protected `.osiris_data` path. Never inspect, enumerate, read, copy, stage, upload, modify, or delete it or anything beneath it.
- Do not download or unpack OSIRIS-CORE archives or inspect its large content without a separately approved, narrow scope.
- Do not enable unattended execution or weaken approvals to make a demo appear functional.

Repository containing this handoff: https://github.com/maxs-floger1749/OSIRIS-AUTONOMOUS-DEVELOPER/tree/main/handoff
