# Ecosystem project domains

OSIRIS coordinates several separately owned projects. This directory holds the
inventories, contracts and per-domain notes; the machine-readable form of each
project is the manifest `projects/<domain>/osiris.project.json`.

| Domain | Repository | Licence | Integration | Notes |
| --- | --- | --- | --- | --- |
| `osiris` | `maxs-floger1749/Osiris_eco_system` | none declared | external | this repository, host of the Brain |
| `titan` | `maxs-floger1749/TitanOS` | none declared | adapter | [inventory](TITAN-INVENTORY.md) |
| `rsln` | `maxs-floger1749/RSLN` | none declared | adapter | [inventory](RSLN-INVENTORY.md), [vault contract](RSLN-CONTRACT.md) |

## Why a manifest instead of a merge

The roadmap decision of 2027-01-01 keeps each project in its own repository with
its own protected `main`. The Brain does not need to own the source of TITAN or
RSLN to coordinate work in them; it needs to know, for every task, which
repository, branch, path and permission profile apply. The manifest carries
exactly that, and `implementations/brain/ecosystem.py` enforces it.

## Manifest shape (`osiris.project.json`)

```json
{
  "contract_version": 1,
  "name": "TITAN",
  "domain": "titan",
  "repository": "https://github.com/maxs-floger1749/TitanOS",
  "default_branch": "main",
  "owner": "maxs-floger1749",
  "license": "",
  "integration": "adapter",
  "permission_profile": "branch_write",
  "allowed_paths": ["rsl-v6/**"],
  "build_commands": [],
  "test_commands": [],
  "capabilities": ["osint.collect", "osint.report"],
  "policy": {
    "allowed_paths": ["rsl-v6/**"],
    "source_bound_kinds": ["research", "analysis"],
    "required_payload_fields": ["sources"],
    "forbidden_payload_fields": ["credentials", "password", "api_key"],
    "notes": "OSINT work must carry the source list it used."
  },
  "notes": "free text for humans"
}
```

`integration` is one of `adapter` (interface only), `dependency` (installed
package), `vendored` (source copied here) or `external` (the host repository).
`permission_profile` is `read_only`, `branch_write` or `full`.

### Rules the loader enforces

| Rule | Reason |
| --- | --- |
| `vendored` and `dependency` need a declared SPDX licence | an unlicensed repository is all rights reserved; copying it is not allowed |
| `vendored` needs a licence in the copyable set | reciprocal licences need a reviewed decision, not a default |
| `full` needs `approved_by_owner: true` | the owner, not the agent, decides that level of access |
| `read_only` cannot also allow-list task kinds | the profile already refuses mutating work; two switches that disagree are a bug |
| allowed paths must be relative and stay inside the repository | scope is a boundary, not a suggestion |
| `contract_version` must match the Brain | an old client must fail loudly, not silently misread |

### Policy rules applied to every task

- the task kind must be allowed (`allowed_kinds` / `denied_kinds`);
- a `read_only` domain refuses `command` and `coding`;
- `branch` equal to the domain's default branch is refused, and so is
  `writes_to_main` — agents work on feature branches;
- `forbidden_payload_fields` never cross the boundary (for RSLN: master keys,
  seeds, private keys, key material);
- source-bound kinds must carry the fields they claim to be based on (for TITAN:
  `sources`);
- paths outside `allowed_paths` are refused.

A denial at submission time refuses the whole goal before any task is queued. A
task inserted outside the API is still caught by the dispatcher guard, which
blocks it permanently — a policy cannot be retried away, and its dependents are
blocked with it.

## Operating it

```bash
# register every manifest under projects/
python -m implementations.brain ecosystem --register projects
python -m implementations.brain ecosystem --list
python -m implementations.brain ecosystem --show titan
python -m implementations.brain ecosystem --report
python -m implementations.brain ecosystem --check rsln --kind analysis \
  --payload '{"master_key": "x"}'          # -> allowed: false

# submit a goal inside a domain (tasks carry the domain, policy is checked first)
python -m implementations.brain goal demo "Review the queue" --domain titan
```

### Bounded workspaces: doing the work, not just allowing it

A manifest says what a domain permits. A workspace is where a task actually does
something, and it is the last gate before bytes touch another project's tree.

```bash
# a checkout of the domain on osiris/<domain>/<task>, a patch, the declared tests
python -m implementations.brain workspace --domain titan --task t1 \
  --source /path/to/TitanOS --patch change.diff --message "fix the thing"
```

What it guarantees:

- the checkout is a throwaway clone; nothing is edited in place, and it is
  deleted unless `--keep` (the sandbox logs stay in the workspace root);
- the branch is generated, never supplied: `osiris/<domain>/<task>`, both parts
  validated against `^[a-z0-9][a-z0-9._-]{0,63}$`, and preparing fails if that
  equals the manifest's default branch or if the profile is `read_only`;
- a patch that touches a path outside the manifest's `allowed_paths` is applied,
  detected and reverted, then refused; patches over 4 MiB or 500 files are
  refused before they are applied;
- the manifest's `test_commands` run inside the checkout through the sandbox,
  with the allowlist built from the declared executables only, no shell, a
  scrubbed environment and the usual resource limits;
- the evidence names the domain, the branch, the base and head commits, every
  changed path, and a hash of each command's output; it is stored as a
  `domain_evidence` memory artifact and a `domain_evidence` audit event.

A remote clone needs `OSIRIS_WORKSPACE_ALLOW_REMOTE=1` and an `https://`
repository. Nothing pushes: a workspace cannot reach a remote, so delivery (a
branch push, a PR) stays a human decision.

The same work can be queued like any other task, from the CLI
(`workspace ... --queue [--run]`) or by inserting kind `domain_change` with a
payload of `domain`, `patch`, `message` and `source`. It then goes through the
normal lease, retry and verification path, and the task result carries the
branch, both commits and the test verdict. A plan cannot request that kind — a
model cannot produce a patch — and a `read_only` domain refuses it.

Delivery is its own gated step. `deliver --domain D --task T --patch FILE --title T`
(or `POST /delivery/request` then `POST /delivery/run`) asks a human to approve one
push and one pull request. The approval binds the patch, the feature branch
`osiris/<domain>/<task>`, the base branch (the manifest default branch), the title,
the body and the push remote, so a granted approval cannot be redirected. When it
runs, the change must pass its declared tests first; only then is the branch pushed
and the pull request opened. The push is narrow by construction: one refspec, no
force, no tags, verified afterwards with `git ls-remote`, and the token is read from
`OSIRIS_WORKSPACE_PUSH_TOKEN` (falling back to the GitHub connector token) into a
throwaway askpass helper instead of argv. Nothing in the Brain merges: the merge is
the human's decision.

Over HTTP a run is a two-step, gated operation, because it edits another
project's tree:

```bash
POST /workspace/request   # the exact domain, task, source, patch and message
POST /workspace/run       # {"approval_id": ...}; executes that scope once
```

The approval records the parameters, so an approved request cannot be
redirected to a different patch, domain or task; it is single use; and an
approval that skips the declared tests is refused. A patch submitted for
approval is capped at 256 KiB — a gated run is not the place for a megabyte
diff, so larger changes go through the trusted CLI.

HTTP (token required, read-only tokens may only `GET`):

| Route | Purpose |
| --- | --- |
| `GET /ecosystem/domains` | registered domains plus the integration report |
| `GET /ecosystem/domains/{domain}` | one manifest |
| `POST /ecosystem/domains` | register or replace a manifest |
| `POST /ecosystem/check` | ask whether a task is allowed in a domain |
| `POST /workspace/request`, `POST /workspace/run` | one approved, single-use bounded workspace run |
| `POST /vault/approvals`, `POST /vault/seal`, `POST /vault/open` | the RSLN vault, behind an approval per operation (see [RSLN-CONTRACT.md](RSLN-CONTRACT.md)) |

## What is not done

- The workspace closes the local half of the executor, not the delivery half:
  nothing pushes a branch or opens a PR, and PR/CI evidence collection is still
  open (roadmap: "Brain-led multi-repository development").
- Neither TITAN nor RSLN declares a licence, so both are adapter-only. Any
  source migration needs an owner decision and a reviewed licence.
- Cross-repository dependency tracking in one task graph is not implemented;
  domains are currently a per-task attribute, not a second dimension of the
  dependency graph.
