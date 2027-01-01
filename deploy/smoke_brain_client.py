from __future__ import annotations

import json
import os
import sys

from core.brain.gateway_client import BrainGatewayClient


def main() -> int:
    base_url = os.getenv("OSIRIS_BRAIN_URL", "http://127.0.0.1:8090")
    token = os.getenv("OSIRIS_BRAIN_TOKEN", "")
    client = BrainGatewayClient(base_url=base_url, token=token, timeout_sec=10.0)
    resp = client.health()
    print(json.dumps({"ok": resp.ok, "status": resp.status, "data": resp.data, "error": resp.error}, ensure_ascii=False))
    return 0 if resp.ok else 1


if __name__ == "__main__":
    sys.exit(main())
