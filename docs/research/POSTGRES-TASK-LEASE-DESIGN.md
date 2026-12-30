# PostgreSQL task lease design

Status: design only; not wired into the runtime and not applied to any database.

## Why this is needed

The current orchestrator has an in-process singleflight map. PostgreSQL task writes use a monotonic task-version compare-and-set, which rejects stale writes but does not grant exclusive execution ownership. A second worker can still load a task while another worker is running a tool. Treating a persisted `running` step as abandoned is unsafe unless the worker's lease is known to have expired.

The repository currently has no checked-in assistant SQL schema or migration runner. The existing `assistant_tasks` and related tables are referenced by application code, but their authoritative DDL and deployment lifecycle were not found in the reviewed tree. Therefore this document deliberately does not add a runnable migration or change runtime behavior.

## Proposed lease record

One lease per task:

- `task_id`: primary key and foreign key to `assistant_tasks(task_id)`.
- `owner_token`: cryptographically random opaque token generated per worker claim; never logged or exposed to clients.
- `lease_expires_at`: database timestamp used for takeover decisions.
- `heartbeat_at`: last successful renewal timestamp.
- `created_at`, `updated_at`: operational audit timestamps.

The lease table must be created only after the actual task-table DDL, key type, migration conventions, and deployment ownership are confirmed. Do not assume the task ID SQL type based solely on application TypeScript types.

## Atomic protocol

Use database time (`clock_timestamp()` or `statement_timestamp()`), not worker wall clocks.

1. **Acquire:** insert a lease row, or atomically replace an expired lease. Return the row only if acquisition succeeds. A live lease owned by another token must not be stolen.
2. **Renew:** update `heartbeat_at` and `lease_expires_at` only where both `task_id` and `owner_token` match and the existing lease has not expired. A zero-row result means ownership is lost.
3. **Release:** delete only where `task_id` and `owner_token` match. A stale worker must never release a successor's lease.
4. **Fence writes:** task-state transitions should be conditional on the current lease token as well as task version. A lease check performed in a separate statement is not sufficient; the ownership predicate must be in the same SQL statement/transaction as the state mutation.
5. **Approval resume:** acquire the task lease before consuming the pending approval. If acquisition fails, leave the approval pending. Under the lease, atomically resolve the approval and bind the decision to the expected task ID, step ID, action/tool name, and a stable hash of the action input. Revalidate expiry and current task state immediately before execution.
6. **Lease loss:** abort cooperative tools and stop scheduling new steps. Do not assume an external side effect was cancelled if a tool ignores cancellation. Persist an explicit uncertain/reconciliation state under a valid fenced write, or leave recovery to an operator if ownership has already been lost.

## Worker timing

- Choose a short lease interval relative to the maximum tool timeout and renew well before expiry (for example, a 30-second lease with a 10-second heartbeat; values must be configurable and tested).
- Use a single heartbeat loop per claimed task, with no overlapping renewals.
- On renewal error or zero-row update, treat ownership as lost immediately.
- Never automatically replay a step persisted as `running` solely because its lease expired. The previous worker may have completed an external action immediately before crashing. Recovery must mark it uncertain and require idempotency-key reconciliation or human review.
- Use an explicit claim generation/fencing number if downstream systems can enforce fencing. An opaque lease token only fences PostgreSQL writes; it cannot prevent a stale worker from completing an already-issued external request.

## Required tests before implementation

1. Two workers race to acquire one queued task: exactly one succeeds.
2. A live lease cannot be taken over.
3. Expired lease can be taken over once; the old token cannot renew or release it.
4. Heartbeat extends the lease using database time.
5. Lease loss during planning prevents subsequent step scheduling.
6. Lease loss during a tool call prevents later steps and records uncertainty without claiming rollback.
7. Approval remains pending when lease acquisition fails.
8. Concurrent approval resume attempts produce one execution at most.
9. Task version and lease fencing are checked in the same persistence operation.
10. Process crash after external side effect but before completion persistence does not trigger automatic replay.
11. In-memory test store follows the same claim/renew/release contract.
12. Multiple independent orchestrator instances are used in concurrency tests; a single instance is insufficient.

## Preconditions / blockers

- Locate or establish the authoritative PostgreSQL schema and migration runner.
- Confirm task table key type, indexes, ownership constraints, and deletion policy.
- Confirm the deployed PostgreSQL version supports the selected SQL constructs.
- Define how schema migrations are reviewed and applied. Adding a migration file is not authorization to run it in production.
- Design the task state machine for uncertain external side effects before enabling lease takeover.
- Keep production deployment, migration execution, and unattended external actions disabled pending explicit authorization.
