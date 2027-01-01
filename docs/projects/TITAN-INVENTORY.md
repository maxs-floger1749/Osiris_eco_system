# TITAN — read-only inventory

Recorded 2027-01-01 from the public GitHub API, no clone and no write access to
the source repository. This satisfies the roadmap item "Read-only inventory of
`maxs-floger1749/TitanOS`" for the facts available without the machine; anything
that needs the code on disk is listed under "Still unknown".

## Facts

| Field | Value |
| --- | --- |
| Repository | `https://github.com/maxs-floger1749/TitanOS` |
| Default branch | `main` |
| Branches | `main`, `improvements/baseline-2026` |
| Open pull requests | 1 — "Baseline improvements: remove false telemetry and DevTools panic" (`improvements/baseline-2026`) |
| Open issues | 0 |
| Primary language | JavaScript |
| Repository size | ~368 KB |
| Licence | **none declared** (no licence file, SPDX `null`) |
| Archived | no |
| Last push | 2026-12-11 |
| Top-level tree | single directory `rsl-v6/`, containing `css/`, `js/`, `index.html`, `package.json`, `server.js` |
| Test suite | none found |

## What this means for OSIRIS

- TITAN in its current state is a JavaScript web application with a Node entry
  point, not an OSINT platform. The OSINT/analytical scope in the roadmap comes
  from the concept document, not from the code.
- Without a licence the code is all rights reserved. It may be read and reasoned
  about, and it may be driven through a documented interface, but it may not be
  copied into this repository. The manifest therefore declares
  `"integration": "adapter"`, and the loader refuses `vendored` for a domain
  without a licence.
- The single open PR removes false telemetry and a DevTools panic — evidence that
  the baseline branch is the active line of work. Any Brain-driven change should
  target a feature branch, never `main`. The manifest policy refuses
  `branch: "main"` and `writes_to_main` for exactly this reason.
- There are no build or test commands to record, so the manifest leaves
  `build_commands` and `test_commands` empty rather than inventing `npm test`.
  A domain whose test command is unknown cannot produce verified evidence, so
  TITAN work is currently coordination-only.

## Still unknown (needs the owner or a local clone)

- Whether TITAN should keep its own storage, or call OSIRIS for memory and audit.
- Permitted OSINT sources, collection limits, retention and privacy constraints.
  Until these are written down, `titan` policy requires a `sources` field for
  `research` and `analysis` and forbids credentials in any payload.
- Whether a licence will be added. A permissive licence would unblock a reviewed
  vendor decision; until then adapter-only stands.
