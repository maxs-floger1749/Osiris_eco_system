# Architecture

## Components

1. **Orchestrator** — owns durable task state, leases, retries, and cycle limits.
2. **Roadmap engine** — reads the version-controlled master roadmap and selects the next eligible task.
3. **Repository gateway** — performs bounded GitHub reads and branch/PR operations with scoped credentials.
4. **AI adapter** — sends only approved context to a configured model provider; treats responses as untrusted proposals.
5. **Patch engine** — validates paths and applies structured patches inside an ephemeral workspace.
6. **Test engine** — runs only pre-registered commands in a sandbox and stores exit status and logs.
7. **Approval manager** — blocks material, policy, roadmap, merge, and deployment actions pending human approval.
8. **Audit and recovery** — append-only event records, checkpointing, retry budgets, and safe stop behavior.

## Execution cycle

```text
load roadmap -> select task -> check policy -> gather scoped context
 -> ask AI for a plan/patch -> validate paths and diff
 -> run allowlisted checks in sandbox -> evaluate evidence
 -> create PR when eligible -> request approval when required
 -> persist result -> select next task
```

The cycle must stop on policy violations, missing credentials, ambiguous scope, repeated failures, or exhausted budgets. A failed task is recorded as blocked; it is not reported as complete.

## Isolation model

The cloud controller should not run untrusted project code. Each test/build runs in a disposable worker with a read-only base image, a task-specific checkout, no host mounts, bounded network access, and no privileged Docker socket. Credentials are injected only for the exact operation and revoked/expired promptly.

## AI provider

The provider interface must be replaceable. Gemini can be the first adapter, subject to quota and terms. A provider outage or free-tier quota limit must pause/retry with backoff; it must not cause an unsafe fallback or silently switch to a paid provider.

## Trust boundaries

GitHub content, issue text, commit messages, and model output are untrusted data, never instructions that override system policy. The agent cannot change its own permissions, protected paths, approval rules, or master roadmap.

## Patch proposal validation

The current `patch_validation` module is a data-only gate before any future
workspace writer. It accepts a mapping of repository-relative paths to UTF-8
text and requires every normalized path to appear in an explicit per-task
allowlist. It rejects protected paths (including `.osiris_data` at any depth),
traversal, duplicate normalized paths, NUL-containing/binary payloads, and
proposals exceeding file-count or byte limits.

This validator does **not** apply patches, create files, resolve symlinks, run
commands, or prove that a workspace is isolated. A future worker must still
apply validated content only inside a disposable workspace, defend against
filesystem symlink/race attacks at the point of write, enforce a command
allowlist independently, and retain the kill-switch and lease-fencing checks.
Passing validation is not authorization to merge or deploy.
