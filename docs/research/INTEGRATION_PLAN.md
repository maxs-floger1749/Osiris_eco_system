# INTEGRATION_PLAN (generated 2026-12-30 17:06 UTC)

1. **Server Brain consolidation (`core/brain/server.py`)**: enforce `TokenAuthPolicy`, expose `/proposals`, `/proposals/{id}/approve`, `/proposals/{id}/run`, and persist via SQLite/Postgres.
2. **Provider-neutral LLM & web adapters**: plug real Gemini / OpenAI-compatible / local Ollama workers into `MultiModelDispatcher` behind timeouts and `GuardedWebFetcher`.
3. **Self-improvement loop with rollback**: chain `SelfHealRunner` -> `MultiModelDispatcher` -> `SandboxPatchRunner` -> `StagedExecutionManager` (human approval required before applying/running).
4. **Android APK & multi-OS thin client**: connect `platform/osiris-ultimate` and `core/brain/client_sync.py` to the authenticated server endpoint with voice + text fallback.
5. **Domain adapters**: connect `apps/autoearn` and `apps/all-source` through `contracts/v1` envelopes before opening PR to `main`.
