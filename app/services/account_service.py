"""Account lifecycle business logic."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone

from app.core.database import Database
from app.core.exceptions import AccountNotFoundError, InvalidAccountStateError
from app.schemas.account import (
    AccountCreate,
    AccountListResponse,
    AccountResponse,
    AccountStatus,
    AccountType,
)


def format_minor_units(amount_minor: int, currency: str) -> str:
    sign = "-" if amount_minor < 0 else ""
    abs_minor = abs(amount_minor)
    major = abs_minor // 100
    minor = abs_minor % 100
    return f"{currency} {sign}{major}.{minor:02d}"


def _row_to_account(row: sqlite3.Row) -> AccountResponse:
    return AccountResponse(
        id=row["id"],
        owner_name=row["owner_name"],
        account_type=AccountType(row["account_type"]),
        currency=row["currency"],
        balance_minor=row["balance_minor"],
        available_minor=row["available_minor"],
        formatted_balance=format_minor_units(row["balance_minor"], row["currency"]),
        status=AccountStatus(row["status"]),
        metadata=json.loads(row["metadata_json"] or "{}"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class AccountService:
    def __init__(self, db: Database) -> None:
        self.db = db

    def create_account(self, payload: AccountCreate) -> AccountResponse:
        now = datetime.now(timezone.utc).isoformat()
        account_id = f"acc_{uuid.uuid4().hex[:16]}"
        metadata_json = json.dumps(payload.metadata, sort_keys=True)

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO accounts (
                    id, owner_name, account_type, currency,
                    balance_minor, available_minor, status,
                    metadata_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 0, 0, ?, ?, ?, ?)
                """,
                (
                    account_id,
                    payload.owner_name,
                    payload.account_type.value,
                    payload.currency,
                    AccountStatus.ACTIVE.value,
                    metadata_json,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        return _row_to_account(row)

    def get_account(self, account_id: str) -> AccountResponse:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if row is None:
            raise AccountNotFoundError(f"Account '{account_id}' not found.")
        return _row_to_account(row)

    def list_accounts(
        self,
        *,
        owner_name: str | None = None,
        account_type: AccountType | None = None,
        currency: str | None = None,
        status: AccountStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AccountListResponse:
        clauses: list[str] = []
        params: list[object] = []

        if owner_name:
            clauses.append("LOWER(owner_name) LIKE ?")
            params.append(f"%{owner_name.strip().lower()}%")
        if account_type:
            clauses.append("account_type = ?")
            params.append(account_type.value)
        if currency:
            clauses.append("currency = ?")
            params.append(currency.strip().upper())
        if status:
            clauses.append("status = ?")
            params.append(status.value)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with self.db.connection() as conn:
            total = conn.execute(
                f"SELECT COUNT(*) AS cnt FROM accounts {where_sql}",
                params,
            ).fetchone()["cnt"]
            rows = conn.execute(
                f"""
                SELECT * FROM accounts
                {where_sql}
                ORDER BY created_at DESC, id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, limit, offset],
            ).fetchall()

        return AccountListResponse(
            items=[_row_to_account(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    def update_status(self, account_id: str, new_status: AccountStatus) -> AccountResponse:
        now = datetime.now(timezone.utc).isoformat()
        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            if row is None:
                raise AccountNotFoundError(f"Account '{account_id}' not found.")

            current_status = AccountStatus(row["status"])
            if current_status == AccountStatus.CLOSED and new_status != AccountStatus.CLOSED:
                raise InvalidAccountStateError("Closed accounts are terminal and cannot be reopened.")

            if new_status == AccountStatus.CLOSED and row["balance_minor"] != 0:
                raise InvalidAccountStateError(
                    "Cannot close an account with a non-zero balance. Transfer or withdraw remaining funds first."
                )

            conn.execute(
                "UPDATE accounts SET status = ?, updated_at = ? WHERE id = ?",
                (new_status.value, now, account_id),
            )
            updated = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        return _row_to_account(updated)
