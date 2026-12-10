"""Atomic idempotency helper preventing duplicate charges on network retries."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable, TypeVar

from pydantic import BaseModel

from app.core.database import Database
from app.core.exceptions import IdempotencyConflictError

T = TypeVar("T", bound=BaseModel)


def compute_request_hash(endpoint: str, payload: dict[str, Any]) -> str:
    canonical = json.dumps({"endpoint": endpoint, "payload": payload}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def run_idempotent(
    db: Database,
    *,
    idempotency_key: str | None,
    endpoint: str,
    payload: dict[str, Any],
    response_model: type[T],
    status_code: int,
    action: Callable[[sqlite3.Connection], T],
) -> tuple[T, bool]:
    """Execute action atomically with idempotency key persistence.

    Returns (result_model, replayed_flag).
    """
    cleaned_key = idempotency_key.strip() if idempotency_key else None
    req_hash = compute_request_hash(endpoint, payload) if cleaned_key else None

    with db.transaction() as conn:
        if cleaned_key:
            existing = conn.execute(
                "SELECT endpoint, request_hash, response_body FROM idempotency_keys WHERE key = ?",
                (cleaned_key,),
            ).fetchone()
            if existing is not None:
                if existing["request_hash"] != req_hash or existing["endpoint"] != endpoint:
                    raise IdempotencyConflictError(
                        f"Idempotency-Key '{cleaned_key}' was already used with a different request payload."
                    )
                cached = response_model.model_validate_json(existing["response_body"])
                return cached, True

        result = action(conn)

        if cleaned_key and req_hash:
            now = datetime.now(timezone.utc).isoformat()
            conn.execute(
                """
                INSERT INTO idempotency_keys (key, endpoint, request_hash, response_status, response_body, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (cleaned_key, endpoint, req_hash, status_code, result.model_dump_json(), now),
            )

        return result, False
