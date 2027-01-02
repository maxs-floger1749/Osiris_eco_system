# Ontology: what OSIRIS took from Palantir, and what it did not

## What Palantir actually is

Palantir Technologies ships four platforms that share one data foundation:

| Platform | Purpose |
|---|---|
| Gotham | Intelligence and defence analysis: link analysis over entities and events |
| Foundry | Commercial data operations: connectors, datasets, transforms, ontology, applications |
| Apollo | Continuous delivery of the platform into any environment, including air-gapped ones |
| AIP | Generative-AI layer on top of Foundry/Gotham: models grounded in the ontology, tools, human review |

The differentiator is not storage. It is the **Ontology**, described by Palantir as
the digital twin of an organisation and split into a semantic half and a kinetic half:

- **semantic**: object types, objects, properties, link types, interfaces;
- **kinetic**: action types, functions, and dynamic security.

Data flows `sources -> connectors -> datasets -> transforms -> ontology -> applications`,
and applications change the world only through **actions**, each of which is a
permissioned, validated transaction that can write back to a source system.
AIP exposes functions and actions to models as tools, runs every tool call under the
caller's access rights, and can stage an AI-proposed action for a human to approve.
Access control is fine-grained: per object, per property, and by **marking**.

## What OSIRIS implemented

`implementations/brain/ontology.py`, on the existing store, with no new dependencies:

| Palantir concept | OSIRIS equivalent | Where |
|---|---|---|
| Object type | `define_object_type` with a declared property schema | `ontology.py` |
| Object | `upsert_object`, keyed by `type:business_key` | `ontology.py` |
| Property | typed value (`string`, `number`, `boolean`, `datetime`), optional `required`, optional `marking` | `ontology.py` |
| Link type | `define_link_type` with checked endpoint types | `ontology.py` |
| Link | `link_objects`, deterministic id, idempotent | `ontology.py` |
| Action | `define_action` + `apply_action`; schema-validated patch | `ontology.py` |
| Human review of a proposed action | the action is **staged** into the existing Approval Gate; applied only after a decision, bound to the exact patch, single-use | `ontology.py` + `store.py` |
| Marking-based security | per-object and per-property markings, deny by default, withheld objects counted, `redacted` list | `ontology.py` |
| Purpose-based access | consent purpose `ontology_write` required for every mutation | `companion.py` + `orchestrator.py` |
| Function | `define_function` + `compute`: a declarative expression tree over the object's properties and over aggregates of its links, validated at define time, evaluated without `eval()`, I/O or side effects | `ontology.py` |
| Lineage | `register_source` / `lineage` per object and per source | `ontology.py` |
| Audit | one hash-chained event per change, names and ids only, never values | `store.py` |

## Functions: declared, not executed

A Palantir function is authored code run by the platform. OSIRIS cannot run untrusted
code inside the Brain, so a function here is a **data structure** that a small, fixed
evaluator understands:

| Operation | Meaning |
|---|---|
| `prop` | a property of the object, refused if the type has no such property |
| `const` | a number, string, boolean or null |
| `link_count` | how many objects the named link reaches |
| `link_sum` / `link_avg` / `link_min` / `link_max` | an aggregate of one property over those objects |
| `add` / `sub` / `mul` / `div` | arithmetic; `null` in, `null` out; division by zero is an error, not a crash |
| `cmp` | `eq`, `ne`, `gt`, `ge`, `lt`, `le` |
| `and` / `or` / `not` / `if` / `coalesce` | boolean logic and defaults |

Three properties matter more than the vocabulary:

- **Validation happens when the function is defined.** A typo in a property name, a link
  that does not start at the target type, an unknown operation, or an extra field such as
  `"eval"` is refused with a message naming the problem. Nothing is stored that the
  evaluator could not answer.
- **No code path exists to execute anything.** There is no `eval`, no import, no shell,
  no network. The evaluator is a fixed `if`-chain over the operation names, so the worst
  a hostile definition can do is fail validation.
- **Markings survive arithmetic.** If a function reads a property the project may not
  see, the answer is `withheld` with the marking named, not `null` and not a value. A
  computed property cannot be used to launder a secret through multiplication, and the
  object view lists the withheld function names instead of quietly omitting them.

Bounds: depth 12, 200 nodes, 50 functions per project. Defining and deleting are audited
events. Computed values are attached to a single object (`computed`, `computed_withheld`,
`computed_errors`), not to listings, so listing a thousand objects does not run a
thousand expressions.

## What OSIRIS deliberately did not implement

- **Interfaces and the OSDK.** Abstract types and a generated SDK are large products.
  Faking them would be worse than naming them as remaining work.
- **The data plane.** Connectors, Iceberg datasets, Spark transforms and writeback to
  external systems are Foundry's heavy half. OSIRIS already has its own ingestion paths
  (research, sync, imports) and does not need a second one.
- **Model-backed properties.** A property computed by a deployed model is useful, but it
  needs a model runtime that OSIRIS does not have offline; the router and the benchmark
  cover model choice instead.
- **Palantir itself.** It is proprietary and not available here. No Palantir code,
  data or configuration was copied; only the publicly documented concepts were
  re-implemented, which is why this note exists.

## How an agent uses it

```bash
brain ontology --project plant --define-type Asset \
    --prop name:string:required --prop pressure:number --prop owner:string:marking=pii
brain ontology --project plant --define-action update_pressure --target Asset
brain ontology --project plant --put --type Asset --key pump-1 \
    --set name="Pump 1" --set pressure=4.2 --source scada
brain ontology --project plant --define-function over_pressure --target Asset \
    --expression '{"op":"cmp","cmp":"gt","args":[{"op":"prop","name":"pressure"},{"op":"const","value":4.0}]}'
brain ontology --project plant --compute over_pressure --object Asset:pump-1
brain ontology --project plant --apply update_pressure --object Asset:pump-1 \
    --set pressure=5.1 --requested-by agent      # staged, nothing changed yet
brain approve plant ont-… --by operator          # human decides
brain ontology --project plant --apply update_pressure --object Asset:pump-1 \
    --set pressure=5.1 --approval ont-…          # applied atomically
```

Reading is governed by markings: an object you are not cleared for is not returned,
a marked property is omitted and named in `redacted`, and the listing tells you how many
objects were withheld instead of silently showing fewer rows.

## Sources

- Palantir, "Foundry platform summary for LLMs": ontology as data, logic, action and
  security; applications and writeback.
- Palantir ontology explainers (flur.ee, 2026; Sentra, 2026): semantic and kinetic halves,
  actions as permissioned transactions, AIP tools and staged review, marking-based controls.
- Palantir annual report framing (Gotham, Foundry, Apollo, AIP) as summarised by the same
  explainers.
