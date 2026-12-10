"""Constant-time API key authentication dependency."""

from __future__ import annotations

import hmac


def verify_api_key(provided_key: str | None, expected_key: str) -> bool:
    if not expected_key:
        return True
    if not provided_key:
        return False
    return hmac.compare_digest(provided_key.encode("utf-8"), expected_key.encode("utf-8"))
