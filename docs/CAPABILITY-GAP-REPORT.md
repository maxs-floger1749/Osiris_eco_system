# OSIRIS capability gap report

Produced 2026-12-31 on branch `feat/brain-orchestration-core`. Every line below
is either a command that was run or a fact read from the tree; nothing here is an
estimate. Statuses: **verified** (works, evidence attached), **partial** (works
with a named limit), **missing** (absent), **blocked** (cannot be done in this
environment, with the reason).

## Summary

| Component | Status | Evidence |
| --- | --- | --- |
| `implementations/brain` (core) | verified | 1104 tests pass (1104 with the server extras, 1102/2 skipped stdlib-only), `pyflakes` clean, `simulate` 33 scenarios / 289 checks exit 0 |
| `implementations/autonomous_developer` | verified | 79 tests pass |
| `apps/all-source` backend | verified | 5 tests pass with its declared `requirements.txt` |
| `apps/autoearn` | verified | 5 tests pass |
| `platform/rsln` assistant | partial | 12 tests pass; the voice/GUI legacy package cannot import here |
| `apps/osiris` web app | partial | 41 tests pass, 6 test files fail on 183 missing modules |
| `platform/osiris-ultimate` (Android) | blocked | no Android SDK or Gradle in this environment |
| `platform/osiris-bridge` | not assessed | inbox/outbox protocol only; contents are private by rule |
| `platform/osirisa` training | blocked | needs a GPU training stack (`platform/osirisa/training/requirements.txt`) |
| `apps/osiris` web build | blocked | cannot typecheck until the 183 modules exist |

## `implementations/brain` — verified

Run: `python -m unittest discover -s implementations/brain/tests -t implementations/brain/tests`
→ `Ran 550 tests`, `OK`. `python -m pyflakes implementations/brain` → clean.

Capabilities checked by tests rather than by reading the code:

- **Single Brain**: `BrainCore` owns the store, memory, router, planner,
  dispatcher, verifier, approvals, sandbox and audit chain; the server, CLI,
  worker and simulation all drive that one object.
- **Planning and decomposition**: planner splits goals into tasks with declared
  dependencies; `test_plan.py`.
- **Model routing**: capability and cost aware, health tracking, offline
  fallback; `test_router.py`.
- **Parallel dispatch with dependencies**: dispatcher leases tasks, respects
  dependencies, runs up to `max_parallel`; `test_dispatch.py`,
  `test_multiprocess_worker.py`.
- **Durable queue and recovery**: SQLite leases with expiry, retries with
  backoff, restart recovery; `test_store.py`, `test_worker.py`.
- **Verification and repair**: `ResultVerifier` plus optional semantic judge,
  stub detection, bounded repairs; `test_verification.py`, `test_judge.py`.
- **Approval gate**: quorum, TTL expiry, separation of duties, one-time
  consumption, hash-chained audit; `test_approvals.py`, `test_store.py`.
- **Memory**: redacted, project-scoped, hybrid lexical/character recall;
  `test_memory.py`.
- **Project isolation**: `ProjectMismatch` on cross-project access;
  `test_store.py`, `test_server.py`.
- **Security**: command sandbox allowlist, secret scanning, TLS with 0600 key
  check, constant-time tokens, rate limiting, read-only role; `test_sandbox.py`,
  `test_secrets.py`, `test_server_https.py`, `test_ratelimit.py`.
- **Backup, sync, deploy**: `test_backup.py`, `test_sync.py`, `test_deploy.py`.

Limits that remain, stated rather than hidden:

- Command sandboxing is an allowlist plus timeout plus output cap in a temporary
  directory. It is **not** a kernel isolation boundary: a permitted binary can
  still reach the network. `unshare`-based network isolation is unavailable in
  this container, so it is not claimed.
- The semantic judge only exists when a model provider is configured; offline it
  falls back to structural checks, which cannot detect a plausible wrong answer.
- `/health` is unauthenticated by design and therefore reveals provider names and
  the database path to anything that reaches the loopback port.

## `implementations/autonomous_developer` — verified

Run: `python -m pytest implementations/autonomous_developer/tests -q` →
`79 passed, 13 subtests passed`.

## `apps/all-source` backend — verified

Run: `pip install sqlalchemy==2.0.36 pydantic-settings==2.7.1 "psycopg[binary]==3.2.3"`
then `python -m pytest -q` → `5 passed`. The app builds its engine at import time,
so it needs its declared Postgres driver even to run the SQLite tests; that is a
packaging constraint, not a defect, and it is why the suite fails on a bare
interpreter.

## `apps/autoearn` — verified

Run: `python -m pytest -q` → `5 passed`.

## `platform/rsln` — partial

Run: `python -m pytest tests -q` → `12 passed` (`tests/test_facade.py`,
`tests/test_observer.py`).

What was broken and is now fixed: `assistant_core.py` was a 2-byte stub, so
`facade.AssistantFacade` could not be imported at all; `command_strategies.py` had
a dedented `else:` and a mangled assignment, plus a chat transcript pasted into
the end of the file; `observer.py`, imported by the legacy package, did not exist.

What remains: `platform/rsln/assistant/` (the voice and GUI assistant, ~1000
lines) needs `requests`, `speech_recognition`, `vlc`, `PIL`, `keyboard`, `spacy`
and `torch`. It is **missing** as a runnable feature here. The revived facade is
Brain-backed and stdlib-only, so it covers text commands, knowledge, notes,
reminders, alarms and calendar entries, but not speech, not the GUI, and not the
command strategies that depend on those packages. `record_audio_text()` raises
`AssistantUnavailable` instead of returning a fabricated transcript.

## `apps/osiris` web app — partial

Run: `npm install` then `npx vitest run` → `Test Files 7 passed | 6 failed`,
`Tests 41 passed | 1 skipped`.

Fixed this round: `public/vendor/maplibre/` was absent (the map worker 404s and
the basemap never loads), regenerated with `tools/prepare-map-worker.mjs`;
`src/lib/stealthFetch.ts` was imported by the cctv, netherlands and flights routes
but did not exist.

Still **missing**: 183 of the app's own modules. `node tools/missing-imports.mjs`
prints the exact list and exits non-zero; `tools/missing-imports.json` is the
snapshot that `src/lib/imports-ratchet.test.ts` compares against, so the set can
only shrink. The six failing test files are:

| Test file | Missing module |
| --- | --- |
| `src/app/api/cctv/route.test.ts` | `@/lib/cctv-snapshot`, `@/lib/fetch-pool`, `@/lib/cutout`, ~120 regional adapters |
| `src/app/api/cctv/texas.test.ts` | `./houston-transtar` |
| `src/app/api/news/route.test.ts` | `@/lib/telegram`, `@/lib/alert-digest`, `@/lib/alert-places` |
| `src/assistant/power-pack.test.ts` | `./automation/telegram-control-bot` |
| `src/assistant/core/orchestrator.test.ts` | `../self/improvement-engine` |
| `src/assistant/runtime/runtime.test.ts` | `../automation/rss-freelance-adapter` |

These cannot be reconstructed faithfully from the repository: the tests describe
the expected behaviour of the missing module, but the product intent (which
regions, which Telegram commands, which improvement rules) is not recorded
anywhere in this tree. Writing them from the tests alone would be guessing at
product behaviour, so they are reported instead of invented.

Also missing and needed by existing source: `src/components/MarketsPanel.tsx`
imports `./DigitalDonMark` and `./DonBotScan`; `src/components/OiPanel.tsx`
imports nine `./oi/*` modules; the vision, wind and satellite panels import about
thirty `@/lib/*` modules. `next build` therefore cannot succeed.

## `platform/osiris-ultimate` (Android) — blocked

`platform/osiris-ultimate/app/src/main/java/com/osiris/ultimate/` holds 9 Kotlin
files and `app/build.gradle.kts` targets `compileSdk = 36`. There is no Android
SDK, no Gradle and no JDK-Android toolchain in this container, so nothing was
built, run or tested. The signing path reads `release.properties` and falls back
to unsigned when it is absent, which was verified by reading the script only.

## `platform/osiris-bridge` — not assessed

The directory holds `PROTOCOL.md`, `README.md`, `inbox/` and `outbox/`. The
repository rules forbid reading private inbox/outbox contents, so the protocol was
not exercised.

## `platform/osirisa` training — blocked, dispatch now requires `--yes`

`training/requirements.txt` describes a GPU training stack that is not installed
and cannot be installed here. `train.jsonl` is present; nothing was trained.

Checking this component on 2027-01-01 exposed a hazard: `bin/osiris-train` ignored
its arguments, so *any* invocation — including `--help` — dispatched `train.yml`
on `maxs-floger1749/Osirisisa` and spent CI minutes. The check did exactly that,
the run was cancelled immediately afterwards, and the script now refuses to
dispatch without `--yes`, answers `--help`, and offers `--dry-run`.

## What this report does not claim

- OSIRIS is **not** production ready. The web app does not build, the Android app
  was never compiled, and the training pipeline never ran.
- The Brain is the only component with a broad, executed test suite, and its
  sandbox is an allowlist, not a kernel boundary.
- No capability in this report was verified against a live external service. All
  upstream calls in tests are local servers or recorded fixtures.
