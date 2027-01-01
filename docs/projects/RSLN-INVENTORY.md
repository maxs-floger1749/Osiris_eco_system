# RSLN — read-only inventory

Recorded 2027-01-01 from the public GitHub API and from the files already
imported into `platform/rsln/`. No clone of the source repository, no write
access.

## Facts

| Field | Value |
| --- | --- |
| Repository | `https://github.com/maxs-floger1749/RSLN` |
| Default branch | `main` |
| Branches | `main`, `improvements/baseline-2026` |
| Open pull requests | 1 — "Baseline improvements: assistant imports and lazy model loading" (`improvements/baseline-2026`) |
| Open issues | 0 |
| Primary language | Python |
| Repository size | ~403 KB |
| Licence | **none declared** (no licence file, SPDX `null`) |
| Archived | no |
| Last push | 2026-12-11 |
| Top-level tree | `assistant/`, `assistant_core.py`, `assistant_gui.py`, `command_strategies.py`, `config/`, `data_models.py`, `facade.py`, `file_system.py`, `plugin_manager.py`, `utils/` |
| Test suite | none found |
| Imported here | `platform/rsln/` holds a partial selection of these files (assistant, GUI, command strategy, configuration, utilities) |

## Discrepancy that must be recorded, not smoothed over

The roadmap describes RSLN as "a cryptographic subsystem, currently a key-manager
prototype, with planned work around HKDF, AES-256-GCM, key epochs and Shamir
secret sharing". **The code in the repository is not that.** It is a Python
assistant: a command facade, a GUI, a plugin manager and ~30 utility modules
(weather, RSS, maths, translation, calendar, code helpers). There is no HKDF, no
GCM, no key epoch and no Shamir implementation in either the imported files or
the repository tree.

Two readings are possible and only the owner can settle them:

1. The crypto scope lives in a concept document or in unmerged work, and the
   repository is still the older assistant incarnation.
2. The crypto subsystem is a new project that has not been created yet.

Until that decision, the Brain exposes the *contract* ([RSLN-CONTRACT.md]) and a
client for it (`implementations/brain/vault.py`), which is useful under either
reading. The manifest therefore declares `"integration": "adapter"`; its
`vault.seal`/`vault.open` entries describe the contracted operations the Brain may
request, not a service that was found running anywhere.

## What is already integrated

- `platform/rsln/` remains where it was imported; nothing was deleted.
- `implementations/brain/vault.py` implements the client side of the vault
  contract: health, seal, open, hash and verify, with response validation, a
  contract-version check, a password-iteration floor and typed errors.
- `BrainCore.request_vault_action` / `vault_seal` / `vault_open` require an
  approved Approval Gate record bound to one purpose, consumed before the call,
  so a task cannot seal or open anything on its own initiative.
- The `rsln` manifest forbids `master_key`, `seed_phrase`, `private_key` and
  `key_material` in any task payload: the Brain requests operations, it never
  holds the keys.
- Reachable from all three surfaces: library (`VaultClient`), Brain
  (`request_vault_action`/`vault_seal`/`vault_open`), HTTP (`/vault/approvals`,
  `/vault/seal`, `/vault/open`, admin token only) and CLI (`vault --status`,
  `vault --request`, `vault --in`, `vault --envelope`).
- Tests: `implementations/brain/tests/test_vault.py` (27) runs the client against
  a real HTTP server implementing the contract, including wrong-key, bad-token,
  garbage-base64, weak-iteration, unapproved, re-used and purpose-mismatched
  approval cases, over HTTP and through the CLI.

## Still unknown

- Where the key material actually lives today, if anywhere.
- Whether the RSLN service will be a local process, a network service or a CLI.
  The client only needs an endpoint and a bearer token.
- Extras beyond seal/open: rotation, epochs, Shamir recovery and audit export are
  described in the roadmap as planned work, not implemented, and the client
  deliberately refuses a contract version it does not know.

[RSLN-CONTRACT.md]: RSLN-CONTRACT.md
