# OSIRIS Autonomous Developer

A roadmap-driven autonomous engineering service for OSIRIS. It is designed to run in an isolated cloud worker, inspect explicitly allowed repository content, implement bounded tasks, run approved checks, and publish evidence-backed pull requests.

## Current status

**Pre-launch engineering stage.** The repository now includes a fail-closed policy core, durable SQLite state and approval ledger, hash-linked audit verification, exact-file allowlisted GitHub reader, bounded Gemini text adapter and strict task planner, data-only patch proposal validator, monotonic lease fencing, a lease-bound worker that stages validated text updates in an ephemeral no-follow workspace, and an orchestrator cycle that really claims the next queued task and drives that worker. The staging worker never writes to the checkout or executes code, and a staged task always ends `blocked` so a human reviews it before publication. The system still lacks an OS/container security sandbox, approved test execution, GitHub branch/PR publishing, and a supervised background scheduler. Fencing tokens protect lease operations and the store guard; external write targets must enforce tokens atomically before they can be considered fenced. The planner still produces proposals manually and is not yet driven by source context. Keep the kill switch disabled for unattended operation until the remaining execution, approval, CI, and deployment gates are implemented and verified.

## Design principles

- The master roadmap is authoritative. The agent cannot silently rewrite it.
- Work happens in disposable, isolated workspaces and non-protected branches.
- AI output is untrusted input. Model-generated shell commands are never executed directly.
- Test commands come from a reviewed allowlist, not from model output.
- Material changes require human approval; merging and production actions are never autonomous.
- Every task records inputs, changed paths, test evidence, approvals, and outcome.
- Restart-safe state and a kill switch are required before unattended operation.

## Security boundaries

- Never access, enumerate, copy, stage, upload, or modify `.osiris_data` or any path beneath it in the OSIRIS repository.
- Do not download or unpack OSIRIS-CORE archives. Metadata-only inspection requires a separately approved bounded scope.
- Do not access personal device data, cameras, microphones, location, or physical devices.
- No production deployment, database migration, secret rotation, PR merge, or destructive operation without explicit human authorization.
- GitHub credentials must be least-privilege and supplied as runtime secrets; never commit them.
- Use ephemeral containers with CPU, memory, time, network, and filesystem limits.

## Development

Requires Python 3.11+.

```bash
python -m unittest discover -s tests -v
# or: python -m pytest -q
```

See [architecture](docs/architecture.md), [roadmap](roadmap/MASTER_ROADMAP.md), and [approval rules](policies/approval_rules.json).


## Run the operator container

The container image runs as a non-root user, runs unit tests during build, and
defaults to a read-only operator status command. It does not start autonomous
execution.

```bash
docker compose build
docker compose run --rm osiris-operator init
docker compose run --rm osiris-operator status
docker compose run --rm osiris-operator doctor
```

The `doctor` command currently exits with status 2 because unattended execution
is intentionally blocked by missing production controls. The named Docker
volume preserves SQLite state between runs. Keep the kill switch off and do not
mount protected OSIRIS data into this container. See
[operations](docs/operations.md) for deployment details and the current gates.
