# Implementations — OSIRIS code built in this repository

This folder holds every OSIRIS implementation written in this repository, as
opposed to source trees imported from other projects (see
[../docs/SOURCE-MAP.md](../docs/SOURCE-MAP.md)). Everything here is original
code with tests; nothing is a wrapper around an imported archive.

```
implementations/
├── brain/                    unified orchestration core
│   ├── store.py              projects, task queue, dependencies, leases, approvals, audit
│   ├── memory.py             project memory: notes, decisions, artifacts, export, deletion
│   ├── router.py             provider-neutral model routing with health cool-down
│   ├── plan.py               goal → validated task plan (model or deterministic)
│   ├── agents.py             specialised agents + registry
│   ├── verification.py       deterministic result verification
│   ├── dispatch.py           parallel execution under leases
│   ├── orchestrator.py       BrainCore: the single entry point
│   ├── guard.py              policy, redaction, constant-time auth
│   ├── config.py             fail-closed configuration
│   ├── server.py             token-authenticated FastAPI boundary
│   └── tests/                70 tests, no network
└── autonomous_developer/     repository worker (own installable package)
    ├── src/osiris_autonomous_developer/
    │   ├── store.py          durable task state, leases, fencing tokens, audit
    │   ├── policy.py         approval policy and protected paths
    │   ├── patch_validation.py, sandbox.py, worker.py
    │   ├── github_scope.py   exact-file allowlisted GitHub reader
    │   ├── planner.py, ai_engine.py
    │   ├── orchestrator.py   scheduling cycle: claim → stage → block for review
    │   └── cli.py            osiris-autonomous-developer command
    ├── tests/                79 tests, no network
    └── roadmap/, policies/, docs/, deploy/
```

## Run the Brain

```bash
pip install -r implementations/brain/requirements.txt pytest httpx
python -m pytest implementations/brain/tests -q
python -m unittest discover -s implementations/brain/tests -t implementations/brain/tests -q

export OSIRIS_BRAIN_TOKEN=change-me
python -m uvicorn implementations.brain.server:app --host 127.0.0.1 --port 8090
```

Python usage:

```python
from implementations.brain import BrainCore

brain = BrainCore(db_path="data/osiris_brain.db")
print(brain.submit_and_run("demo", "Подготовить план релиза"))
```

## Run the autonomous developer

```bash
cd implementations/autonomous_developer
pip install -e .
python -m pytest -q
osiris-autonomous-developer --db /tmp/state.sqlite3 init
osiris-autonomous-developer --db /tmp/state.sqlite3 add-task T-1 "Задача"
osiris-autonomous-developer --db /tmp/state.sqlite3 kill-switch on   # required
osiris-autonomous-developer --db /tmp/state.sqlite3 cycle            # claims and blocks for review
```

## Compatibility

The historical import path `core.brain` is kept as a thin alias in
`core/brain/__init__.py` so existing commands such as
`uvicorn core.brain.server:app` keep working. New code must import
`implementations.brain`.

## Status and limits

Working and tested: planning, queue with dependencies, parallel dispatch,
retries, recovery, verification, approvals, project memory, HTTP API, staging
worker. Not implemented: OS/container sandbox for code execution, multi-host
worker pool, PR publication, streaming transport, semantic verification.
Details: [../docs/architecture/BRAIN.md](../docs/architecture/BRAIN.md) and
[autonomous_developer/README.md](autonomous_developer/README.md).
