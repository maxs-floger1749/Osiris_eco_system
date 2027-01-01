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

HTTP (token required, read-only tokens may only `GET`):

| Route | Purpose |
| --- | --- |
| `GET /ecosystem/domains` | registered domains plus the integration report |
| `GET /ecosystem/domains/{domain}` | one manifest |
| `POST /ecosystem/domains` | register or replace a manifest |
| `POST /ecosystem/check` | ask whether a task is allowed in a domain |
| `POST /vault/approvals`, `POST /vault/seal`, `POST /vault/open` | the RSLN vault, behind an approval per operation (see [RSLN-CONTRACT.md](RSLN-CONTRACT.md)) |

## What is not done

- No automation calls a remote repository yet. The registry and the policy are
  enforced, the dispatch is not; wiring a provider-neutral executor that clones
  a domain, runs its `test_commands` on a feature branch and collects PR/CI
  evidence is still open (roadmap: "Brain-led multi-repository development").
- Neither TITAN nor RSLN declares a licence, so both are adapter-only. Any
  source migration needs an owner decision and a reviewed licence.
- Cross-repository dependency tracking in one task graph is not implemented;
  domains are currently a per-task attribute, not a second dimension of the
  dependency graph.
