# Migration plan

## Current state

The destination repository exists and is writable. This commit establishes documentation only. No source trees, binaries, Git histories, databases, secrets, or runtime data have been transferred.

The connected GitHub operations available in this session support individual file reads and writes, but do not provide a complete recursive clone-and-push workflow. A true full-source migration with history therefore requires a Git-capable environment.

## Phases

1. **Inventory** — inspect each source repository's tracked files, branches, licenses, dependencies, and size without opening excluded data.
2. **Prepare** — create a clean backup and a migration branch in the destination.
3. **Transfer** — use Git in a trusted local/CI environment to copy approved source trees. Preserve original repositories and record source commit SHAs.
4. **Sanitize** — exclude secrets, private data, runtime databases, build outputs, and prohibited paths.
5. **Validate** — install dependencies in isolated environments, run tests, inspect workflows, and check for path collisions and license conflicts.
6. **Integrate** — connect modules incrementally; do not merge incompatible applications into one runtime.
7. **Document** — record source URL, source commit, destination path, exclusions, validation results, and date for every imported module.

## Mandatory exclusions and boundaries

- `.osiris_data/` and all descendants: never read, enumerate, copy, stage, upload, or modify.
- OSIRIS-CORE archives: do not download or unpack. This repository remains an external linked dependency/reference in this migration.
- Credentials, tokens, private keys, personal data, private device telemetry/logs, and local databases: exclude.
- No production deployment, database migration, secret rotation, PR merge, or destructive operation without explicit human approval.

## Completion criteria

Migration is complete only when each approved module has a recorded source commit, destination path, file-level transfer result, security scan result, and relevant tests. Documentation-only commits do not satisfy this criterion.
