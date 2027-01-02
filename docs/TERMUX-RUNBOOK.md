# OSIRIS Brain — runbook for Termux

This is the owner's operational guide. Every command below was run in the container before
it was written down. Commands are exact; identifiers stay in English.

Everything here needs Python 3.11+ and git. No model provider, no network and no API key are
required for the checks in section 2 — the Brain is stdlib-first on purpose.

## 1. Install once

```bash
pkg update && pkg upgrade -y
pkg install -y python git
git clone https://github.com/maxs-floger1749/Osiris_eco_system.git
cd Osiris_eco_system
git checkout feat/brain-orchestration-core
python -m pip install pyflakes               # optional, only for the lint check
python -m pip install fastapi uvicorn httpx  # optional, only for the HTTP API
```

The HTTP API is optional. Without fastapi the same code runs from the CLI, and 72 API tests
report as skipped instead of failing.

## 2. Prove the checkout works (no network)

```bash
python -m unittest discover -s implementations/brain/tests -t implementations/brain/tests -q
python -m pyflakes implementations/brain
python -m implementations.brain --offline simulate
```

Expected: `Ran 1104 tests ... OK`, no pyflakes output, and a simulation report with 33
scenarios, `ok: true` and 289 checks, exit code 0. The simulation builds real git
repositories in a temporary directory, queues work, kills and restarts a worker, pushes
branches to bare remotes, opens pull requests against a fake transport, and verifies the
hash-chained audit log.

Run one scenario while debugging:

```bash
python -m implementations.brain --offline simulate --scenario cross_project_delivery
```

## 3. Daily use

```bash
python -m implementations.brain init osiris --name "OSIRIS"
python -m implementations.brain goal osiris "Собрать отчёт по проекту"
python -m implementations.brain run osiris --max-tasks 5 --seconds 120
python -m implementations.brain status osiris

# keep working in cycles until you stop it (Ctrl-C or a stop file)
python -m implementations.brain work osiris --interval 5 --cycles 10

# a task graph across projects: dependencies may cross projects as "beta:t2"
python -m implementations.brain graph --file nodes.json --run
python -m implementations.brain graph --status

# a change to OSIRIS itself: propose, simulate, approve, accept (never auto-applied)
python -m implementations.brain proposal --project osiris --propose \
    --title "..." --rationale "..." --file implementations/brain/report.py \
    --requested-by agent-1
python -m implementations.brain proposal --project osiris --id prop-... --simulate scn-...
python -m implementations.brain proposal --project osiris --summary

# an owner-authored scenario: write it, run it, replay it later
python -m implementations.brain scenario --project osiris --example > arm.json
python -m implementations.brain scenario --project osiris --file arm.json
python -m implementations.brain scenario --project osiris --replay scn-...

# a simulation model run (persisted; replay it later to check the model did not move)
python -m implementations.brain sim --project osiris --adapters
python -m implementations.brain sim --project osiris --adapter budget \
    --param tasks=10 --param tokens_per_task=2000 --param price_per_1k_tokens=0.5
python -m implementations.brain sim --project osiris --replay run-...

# source-grounded research: a quote is checked against the stored source
python -m implementations.brain source --project osiris --url https://example.org/arm \
    --file arm.txt --title "Arm spec"
python -m implementations.brain research --project osiris --question "What does the arm reach?"
python -m implementations.brain finding --project osiris --brief rb-... \
    --statement "The arm reaches 40 cm." --kind sourced --quote "reach 40 cm" --cite src-...
python -m implementations.brain research --project osiris --brief rb-... --report

# durable per-project context and the shared decision log
python -m implementations.brain context --project osiris --set "stack=python, sqlite" --show
python -m implementations.brain decisions osiris --standing
```

`run --seconds` is a wall-clock limit: the run stops with `stop_reason=time_limit` before it
leases more work, so nothing is left half-claimed.

## 4. GitHub, push and pull requests

The Brain never merges. It pushes one branch, opens one pull request, reads the CI result of
that commit, and stops. The merge is your decision.

```bash
export GITHUB_TOKEN=...      # never put the token on a command line
python -m implementations.brain github --project osiris --grant --repos owner/name --write
python -m implementations.brain workspace --domain osiris --task t1 --source /path/to/checkout --patch change.diff
python -m implementations.brain deliver --approval <approval_id>
python -m implementations.brain ci --project osiris --repo owner/name --ref <commit>
python -m implementations.brain overlaps
```

Rules the code enforces, not the documentation: a task may not write to the default branch, a
patch outside the domain's allowed paths is reverted, a delivery whose declared tests did not
pass is refused, an approval is consumed once, and the connector has no merge operation at all.

## 5. HTTP API (optional)

```bash
export OSIRIS_BRAIN_TOKEN=...   # the server refuses to start without a token
python -m implementations.brain server --host 127.0.0.1 --port 8000
curl -H "Authorization: Bearer $OSIRIS_BRAIN_TOKEN" http://127.0.0.1:8000/healthz
curl -X POST -H "Authorization: Bearer $OSIRIS_BRAIN_TOKEN" -H "Content-Type: application/json" \
     -d '{"project_id":"osiris","max_seconds":60}' http://127.0.0.1:8000/run
```

## 6. What only you can decide

These roadmap items are blocked on a decision or an account, not on code. None of them is
implemented, and pretending otherwise is the one thing this project must not do.

| Decision | What is needed from you | Unblocks |
| --- | --- | --- |
| External accounts | Which accounts OSIRIS may use, and a token with the smallest scope that works | browser-assisted research, marketplace work, wearable data |
| Voice identity and licence | An original voice with a licence that permits synthesis, and the provider or local model | the voice workstream |
| Marketplace participation | Whether OSIRIS may ever bid, on which platforms, under their rules | Autoearn opportunity and delivery work |
| OSIRIS-CORE restriction | Keep it external, or authorise an approved integration contract | the OSIRIS-CORE adapter |
| TITAN scope | Confirm TITAN is a separate OSINT project domain; name the permitted sources and limits | the TITAN workstream |
| RSLN integration | Approve a reviewed adapter against the RSLN repository | RSLN integration |
| Component adoption | Approve the candidate stack (upstream URL, version, licence, obligations) before any vendoring | the discovery and evaluation workstream |
| Privacy and retention | Retention periods and an export/deletion policy for private modules | Fitness Intelligence, observability |
| Hardware | A budget and a place to build the arm and the base | all robotics items (16) |
| Deployment | When and where a real deployment may happen | production deployment |

## 7. What to send back

When something fails on the phone, send the exact command, the exit code and the last 40
lines of output. That is enough to fix it without guessing. For a passing run, the three
summary lines from section 2 are enough.

## 8. Known limits, stated plainly

- The Brain is not "fully safe". It has bounded workspaces, an approval gate, a hash-chained
  audit log and no merge power; it is not a sandbox against a malicious patch or a hostile model.
- A cancelled task cannot interrupt an agent mid-call. The result is discarded when it returns.
- Overlap detection compares changed paths. It warns; it does not merge or resolve conflicts.
- CI evidence is `None` while checks are still running. That is deliberate: "unknown" is not "green".
- The robotics, voice and marketplace workstreams are not started and cannot be finished from
  a phone alone.
