# REUSE_CANDIDATES (generated 2026-12-30 17:06 UTC)

## Internal modules to reuse
- `apps/osiris/src/assistant/core/orchestrator.ts` & `tool-registry.ts`: task lifecycle and tool registration interfaces.
- `apps/osiris/src/assistant/storage/pg-store.ts`: PostgreSQL persistence schema for multi-device server mode.
- `apps/autoearn/core/memory.py`: decision-vs-outcome tracking (`expected_value` vs `actual_value`).
- `platform/autonomous-developer/src/osiris_autonomous_developer/`: approval rules and protected-path policies.
- `platform/osiris-ultimate/`: Android/Kotlin foreground service and voice entry points.

## External open-source candidates (study / adapt interfaces, verify license before copying code)
- `langchain-ai/langgraph` (MIT): stateful graph execution, checkpoints, human-in-the-loop interrupts.
- `mem0ai/mem0` (Apache-2.0): structured memory extraction, deduplication, and retrieval filters.
- `BerriAI/litellm` (MIT): unified provider schema, fallbacks, timeouts, and spend/quota tracking.
