from __future__ import annotations

import hmac
import os
from dataclasses import dataclass


class AuthError(PermissionError):
    """Raised when API token is missing or invalid."""


@dataclass(frozen=True)
class TokenAuthPolicy:
    env_var: str = "OSIRIS_BRAIN_TOKEN"
    allow_dev_loopback: bool = False

    def resolve_token(self) -> str:
        return os.getenv(self.env_var, "").strip()

    def verify_bearer(self, authorization_header: str | None) -> bool:
        expected = self.resolve_token()
        if not expected:
            return bool(self.allow_dev_loopback)
        if not authorization_header:
            return False
        parts = authorization_header.strip().split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return False
        provided = parts[1].strip()
        return hmac.compare_digest(provided, expected)

    def require_bearer(self, authorization_header: str | None) -> None:
        if not self.verify_bearer(authorization_header):
            raise AuthError("Unauthorized: valid Bearer token required")
