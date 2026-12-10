"""Double-entry accounting engine with ACID transactions, idempotency, and holds."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone

from app.core.database import Database
from app.core.exceptions import (
    AccountNotFoundError,
    CurrencyMismatchError,
    HoldNotFoundError,
    InsufficientFundsError,
    InvalidAccountStateError,
    InvalidHoldStateError,
    InvalidTransferError,
    TransactionNotFoundError,
)
from app.schemas.account import AccountStatus, AccountType
from app.schemas.hold import HoldCaptureRequest, HoldCreateRequest, HoldResponse, HoldStatus
from app.schemas.transaction import (
    AccountStatementResponse,
    DepositRequest,
    EntryDirection,
    LedgerEntryResponse,
    StatementEntryResponse,
    TransactionResponse,
    TransactionStatus,
    TransactionType,
    TransferRequest,
    WithdrawalRequest,
)
from app.services.account_service import format_minor_units
from app.services.idempotency import run_idempotent


def _row_to_hold(row: sqlite3.Row) -> HoldResponse:
    currency = row["currency"]
    return HoldResponse(
        id=row["id"],
        from_account_id=row["from_account_id"],
        to_account_id=row["to_account_id"],
        currency=currency,
        amount_minor=row["amount_minor"],
        captured_minor=row["captured_minor"],
        formatted_amount=format_minor_units(row["amount_minor"], currency),
        formatted_captured=format_minor_units(row["captured_minor"], currency),
        status=HoldStatus(row["status"]),
        capture_transaction_id=row["capture_transaction_id"],
        reference=row["reference"],
        description=row["description"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


class LedgerService:
    """Executes balanced double-entry postings, holds, and captures atomically."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def _get_or_create_system_clearing_account(self, conn: sqlite3.Connection, currency: str, now: str) -> sqlite3.Row:
        sys_id = f"sys_clearing_{currency}"
        row = conn.execute("SELECT * FROM accounts WHERE id = ?", (sys_id,)).fetchone()
        if row is not None:
            return row
        conn.execute(
            """
            INSERT INTO accounts (
                id, owner_name, account_type, currency,
                balance_minor, available_minor, status,
                metadata_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 0, 0, ?, '{}', ?, ?)
            """,
            (
                sys_id,
                f"System Clearing ({currency})",
                AccountType.SYSTEM.value,
                currency,
                AccountStatus.ACTIVE.value,
                now,
                now,
            ),
        )
        return conn.execute("SELECT * FROM accounts WHERE id = ?", (sys_id,)).fetchone()

    def _fetch_accounts_in_deterministic_order(
        self, conn: sqlite3.Connection, account_ids: list[str]
    ) -> dict[str, sqlite3.Row]:
        """Lock/read accounts in ascending ID order to prevent deadlocks under concurrency."""
        accounts: dict[str, sqlite3.Row] = {}
        for acc_id in sorted(set(account_ids)):
            row = conn.execute("SELECT * FROM accounts WHERE id = ?", (acc_id,)).fetchone()
            if row is None:
                raise AccountNotFoundError(f"Account '{acc_id}' not found.")
            accounts[acc_id] = row
        return accounts

    def _post_balanced_transaction(
        self,
        conn: sqlite3.Connection,
        *,
        tx_type: TransactionType,
        currency: str,
        debit_account: sqlite3.Row,
        credit_account: sqlite3.Row,
        amount_minor: int,
        reference: str | None,
        description: str | None,
        now: str,
        debit_available_delta: int | None = None,
        skip_available_check: bool = False,
    ) -> TransactionResponse:
        if not skip_available_check and debit_account["account_type"] != AccountType.SYSTEM.value:
            if debit_account["available_minor"] < amount_minor:
                raise InsufficientFundsError(
                    f"Insufficient funds in account '{debit_account['id']}': "
                    f"available {format_minor_units(debit_account['available_minor'], currency)}, "
                    f"requested {format_minor_units(amount_minor, currency)}."
                )

        tx_id = f"tx_{uuid.uuid4().hex[:16]}"
        debit_entry_id = f"le_{uuid.uuid4().hex[:16]}"
        credit_entry_id = f"le_{uuid.uuid4().hex[:16]}"

        conn.execute(
            """
            INSERT INTO transactions (id, reference, tx_type, status, currency, description, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (tx_id, reference, tx_type.value, TransactionStatus.POSTED.value, currency, description, now),
        )

        conn.execute(
            """
            INSERT INTO ledger_entries (id, transaction_id, account_id, direction, amount_minor, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (debit_entry_id, tx_id, debit_account["id"], EntryDirection.DEBIT.value, amount_minor, now),
        )
        conn.execute(
            """
            INSERT INTO ledger_entries (id, transaction_id, account_id, direction, amount_minor, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (credit_entry_id, tx_id, credit_account["id"], EntryDirection.CREDIT.value, amount_minor, now),
        )

        avail_delta = -amount_minor if debit_available_delta is None else debit_available_delta
        conn.execute(
            """
            UPDATE accounts
            SET balance_minor = balance_minor - ?,
                available_minor = available_minor + ?,
                updated_at = ?
            WHERE id = ?
            """,
            (amount_minor, avail_delta, now, debit_account["id"]),
        )
        conn.execute(
            """
            UPDATE accounts
            SET balance_minor = balance_minor + ?,
                available_minor = available_minor + ?,
                updated_at = ?
            WHERE id = ?
            """,
            (amount_minor, amount_minor, now, credit_account["id"]),
        )

        formatted = format_minor_units(amount_minor, currency)
        entries = [
            LedgerEntryResponse(
                id=debit_entry_id,
                transaction_id=tx_id,
                account_id=debit_account["id"],
                direction=EntryDirection.DEBIT,
                amount_minor=amount_minor,
                formatted_amount=formatted,
                created_at=now,
            ),
            LedgerEntryResponse(
                id=credit_entry_id,
                transaction_id=tx_id,
                account_id=credit_account["id"],
                direction=EntryDirection.CREDIT,
                amount_minor=amount_minor,
                formatted_amount=formatted,
                created_at=now,
            ),
        ]
        return TransactionResponse(
            id=tx_id,
            tx_type=tx_type,
            status=TransactionStatus.POSTED,
            currency=currency,
            amount_minor=amount_minor,
            formatted_amount=formatted,
            reference=reference,
            description=description,
            entries=entries,
            created_at=now,
        )

    def deposit(
        self, payload: DepositRequest, *, idempotency_key: str | None = None
    ) -> tuple[TransactionResponse, bool]:
        def _exec(conn: sqlite3.Connection) -> TransactionResponse:
            now = datetime.now(timezone.utc).isoformat()
            target = conn.execute("SELECT * FROM accounts WHERE id = ?", (payload.account_id,)).fetchone()
            if target is None:
                raise AccountNotFoundError(f"Account '{payload.account_id}' not found.")
            if target["status"] != AccountStatus.ACTIVE.value:
                raise InvalidAccountStateError(
                    f"Cannot deposit into account '{target['id']}' with status '{target['status']}'."
                )
            clearing = self._get_or_create_system_clearing_account(conn, target["currency"], now)
            return self._post_balanced_transaction(
                conn,
                tx_type=TransactionType.DEPOSIT,
                currency=target["currency"],
                debit_account=clearing,
                credit_account=target,
                amount_minor=payload.amount_minor,
                reference=payload.reference,
                description=payload.description or "External deposit",
                now=now,
            )

        return run_idempotent(
            self.db,
            idempotency_key=idempotency_key,
            endpoint="POST /api/v1/transactions/deposits",
            payload=payload.model_dump(),
            response_model=TransactionResponse,
            status_code=201,
            action=_exec,
        )

    def withdraw(
        self, payload: WithdrawalRequest, *, idempotency_key: str | None = None
    ) -> tuple[TransactionResponse, bool]:
        def _exec(conn: sqlite3.Connection) -> TransactionResponse:
            now = datetime.now(timezone.utc).isoformat()
            source = conn.execute("SELECT * FROM accounts WHERE id = ?", (payload.account_id,)).fetchone()
            if source is None:
                raise AccountNotFoundError(f"Account '{payload.account_id}' not found.")
            if source["status"] != AccountStatus.ACTIVE.value:
                raise InvalidAccountStateError(
                    f"Cannot withdraw from account '{source['id']}' with status '{source['status']}'."
                )
            clearing = self._get_or_create_system_clearing_account(conn, source["currency"], now)
            return self._post_balanced_transaction(
                conn,
                tx_type=TransactionType.WITHDRAWAL,
                currency=source["currency"],
                debit_account=source,
                credit_account=clearing,
                amount_minor=payload.amount_minor,
                reference=payload.reference,
                description=payload.description or "External withdrawal",
                now=now,
            )

        return run_idempotent(
            self.db,
            idempotency_key=idempotency_key,
            endpoint="POST /api/v1/transactions/withdrawals",
            payload=payload.model_dump(),
            response_model=TransactionResponse,
            status_code=201,
            action=_exec,
        )

    def transfer(
        self, payload: TransferRequest, *, idempotency_key: str | None = None
    ) -> tuple[TransactionResponse, bool]:
        if payload.from_account_id == payload.to_account_id:
            raise InvalidTransferError("from_account_id and to_account_id must be different accounts.")

        def _exec(conn: sqlite3.Connection) -> TransactionResponse:
            now = datetime.now(timezone.utc).isoformat()
            accounts = self._fetch_accounts_in_deterministic_order(
                conn, [payload.from_account_id, payload.to_account_id]
            )
            source = accounts[payload.from_account_id]
            dest = accounts[payload.to_account_id]

            if source["status"] != AccountStatus.ACTIVE.value:
                raise InvalidAccountStateError(
                    f"Source account '{source['id']}' is '{source['status']}' and cannot send funds."
                )
            if dest["status"] != AccountStatus.ACTIVE.value:
                raise InvalidAccountStateError(
                    f"Destination account '{dest['id']}' is '{dest['status']}' and cannot receive funds."
                )
            if source["currency"] != dest["currency"]:
                raise CurrencyMismatchError(
                    f"Currency mismatch: source is {source['currency']} but destination is {dest['currency']}."
                )

            return self._post_balanced_transaction(
                conn,
                tx_type=TransactionType.TRANSFER,
                currency=source["currency"],
                debit_account=source,
                credit_account=dest,
                amount_minor=payload.amount_minor,
                reference=payload.reference,
                description=payload.description or "Account transfer",
                now=now,
            )

        return run_idempotent(
            self.db,
            idempotency_key=idempotency_key,
            endpoint="POST /api/v1/transactions/transfers",
            payload=payload.model_dump(),
            response_model=TransactionResponse,
            status_code=201,
            action=_exec,
        )

    def create_hold(
        self, payload: HoldCreateRequest, *, idempotency_key: str | None = None
    ) -> tuple[HoldResponse, bool]:
        if payload.from_account_id == payload.to_account_id:
            raise InvalidTransferError("from_account_id and to_account_id must be different accounts.")

        def _exec(conn: sqlite3.Connection) -> HoldResponse:
            now = datetime.now(timezone.utc).isoformat()
            accounts = self._fetch_accounts_in_deterministic_order(
                conn, [payload.from_account_id, payload.to_account_id]
            )
            source = accounts[payload.from_account_id]
            dest = accounts[payload.to_account_id]

            if source["status"] != AccountStatus.ACTIVE.value:
                raise InvalidAccountStateError(
                    f"Source account '{source['id']}' is '{source['status']}' and cannot place holds."
                )
            if dest["status"] != AccountStatus.ACTIVE.value:
                raise InvalidAccountStateError(
                    f"Destination account '{dest['id']}' is '{dest['status']}' and cannot receive holds."
                )
            if source["currency"] != dest["currency"]:
                raise CurrencyMismatchError(
                    f"Currency mismatch: source is {source['currency']} but destination is {dest['currency']}."
                )
            if source["available_minor"] < payload.amount_minor:
                raise InsufficientFundsError(
                    f"Insufficient available funds to hold {format_minor_units(payload.amount_minor, source['currency'])}."
                )

            hold_id = f"hold_{uuid.uuid4().hex[:16]}"
            conn.execute(
                """
                UPDATE accounts
                SET available_minor = available_minor - ?, updated_at = ?
                WHERE id = ?
                """,
                (payload.amount_minor, now, source["id"]),
            )
            conn.execute(
                """
                INSERT INTO holds (
                    id, from_account_id, to_account_id, currency,
                    amount_minor, captured_minor, status, capture_transaction_id,
                    reference, description, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, NULL, ?, ?, ?, ?)
                """,
                (
                    hold_id,
                    source["id"],
                    dest["id"],
                    source["currency"],
                    payload.amount_minor,
                    HoldStatus.ACTIVE.value,
                    payload.reference,
                    payload.description or "Payment authorization hold",
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM holds WHERE id = ?", (hold_id,)).fetchone()
            return _row_to_hold(row)

        return run_idempotent(
            self.db,
            idempotency_key=idempotency_key,
            endpoint="POST /api/v1/holds",
            payload=payload.model_dump(),
            response_model=HoldResponse,
            status_code=201,
            action=_exec,
        )

    def capture_hold(
        self,
        hold_id: str,
        payload: HoldCaptureRequest,
        *,
        idempotency_key: str | None = None,
    ) -> tuple[HoldResponse, bool]:
        def _exec(conn: sqlite3.Connection) -> HoldResponse:
            now = datetime.now(timezone.utc).isoformat()
            hold = conn.execute("SELECT * FROM holds WHERE id = ?", (hold_id,)).fetchone()
            if hold is None:
                raise HoldNotFoundError(f"Hold '{hold_id}' not found.")
            if hold["status"] != HoldStatus.ACTIVE.value:
                raise InvalidHoldStateError(f"Hold '{hold_id}' is '{hold['status']}' and cannot be captured.")

            capture_amount = hold["amount_minor"] if payload.amount_minor is None else payload.amount_minor
            if capture_amount > hold["amount_minor"]:
                raise InvalidHoldStateError(
                    f"Capture amount ({capture_amount}) exceeds held amount ({hold['amount_minor']})."
                )

            accounts = self._fetch_accounts_in_deterministic_order(
                conn, [hold["from_account_id"], hold["to_account_id"]]
            )
            source = accounts[hold["from_account_id"]]
            dest = accounts[hold["to_account_id"]]

            # Release any uncaptured remainder back into source.available_minor
            remainder = hold["amount_minor"] - capture_amount
            tx = self._post_balanced_transaction(
                conn,
                tx_type=TransactionType.CAPTURE,
                currency=hold["currency"],
                debit_account=source,
                credit_account=dest,
                amount_minor=capture_amount,
                reference=hold["reference"],
                description=payload.description or f"Capture of hold {hold_id}",
                now=now,
                debit_available_delta=remainder,  # Funds were already reserved on hold creation
                skip_available_check=True,
            )

            conn.execute(
                """
                UPDATE holds
                SET captured_minor = ?, status = ?, capture_transaction_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (capture_amount, HoldStatus.CAPTURED.value, tx.id, now, hold_id),
            )
            updated = conn.execute("SELECT * FROM holds WHERE id = ?", (hold_id,)).fetchone()
            return _row_to_hold(updated)

        return run_idempotent(
            self.db,
            idempotency_key=idempotency_key,
            endpoint=f"POST /api/v1/holds/{hold_id}/capture",
            payload=payload.model_dump(),
            response_model=HoldResponse,
            status_code=200,
            action=_exec,
        )

    def void_hold(
        self, hold_id: str, *, idempotency_key: str | None = None
    ) -> tuple[HoldResponse, bool]:
        def _exec(conn: sqlite3.Connection) -> HoldResponse:
            now = datetime.now(timezone.utc).isoformat()
            hold = conn.execute("SELECT * FROM holds WHERE id = ?", (hold_id,)).fetchone()
            if hold is None:
                raise HoldNotFoundError(f"Hold '{hold_id}' not found.")
            if hold["status"] != HoldStatus.ACTIVE.value:
                raise InvalidHoldStateError(f"Hold '{hold_id}' is '{hold['status']}' and cannot be voided.")

            conn.execute(
                """
                UPDATE accounts
                SET available_minor = available_minor + ?, updated_at = ?
                WHERE id = ?
                """,
                (hold["amount_minor"], now, hold["from_account_id"]),
            )
            conn.execute(
                "UPDATE holds SET status = ?, updated_at = ? WHERE id = ?",
                (HoldStatus.VOIDED.value, now, hold_id),
            )
            updated = conn.execute("SELECT * FROM holds WHERE id = ?", (hold_id,)).fetchone()
            return _row_to_hold(updated)

        return run_idempotent(
            self.db,
            idempotency_key=idempotency_key,
            endpoint=f"POST /api/v1/holds/{hold_id}/void",
            payload={"hold_id": hold_id},
            response_model=HoldResponse,
            status_code=200,
            action=_exec,
        )

    def get_hold(self, hold_id: str) -> HoldResponse:
        with self.db.connection() as conn:
            row = conn.execute("SELECT * FROM holds WHERE id = ?", (hold_id,)).fetchone()
        if row is None:
            raise HoldNotFoundError(f"Hold '{hold_id}' not found.")
        return _row_to_hold(row)

    def get_transaction(self, transaction_id: str) -> TransactionResponse:
        with self.db.connection() as conn:
            tx = conn.execute("SELECT * FROM transactions WHERE id = ?", (transaction_id,)).fetchone()
            if tx is None:
                raise TransactionNotFoundError(f"Transaction '{transaction_id}' not found.")
            rows = conn.execute(
                "SELECT * FROM ledger_entries WHERE transaction_id = ? ORDER BY direction DESC, id ASC",
                (transaction_id,),
            ).fetchall()

        currency = tx["currency"]
        amount_minor = sum(r["amount_minor"] for r in rows if r["direction"] == EntryDirection.CREDIT.value)
        entries = [
            LedgerEntryResponse(
                id=r["id"],
                transaction_id=r["transaction_id"],
                account_id=r["account_id"],
                direction=EntryDirection(r["direction"]),
                amount_minor=r["amount_minor"],
                formatted_amount=format_minor_units(r["amount_minor"], currency),
                created_at=r["created_at"],
            )
            for r in rows
        ]
        return TransactionResponse(
            id=tx["id"],
            tx_type=TransactionType(tx["tx_type"]),
            status=TransactionStatus(tx["status"]),
            currency=currency,
            amount_minor=amount_minor,
            formatted_amount=format_minor_units(amount_minor, currency),
            reference=tx["reference"],
            description=tx["description"],
            entries=entries,
            created_at=tx["created_at"],
        )

    def get_account_statement(self, account_id: str, *, limit: int = 50, offset: int = 0) -> AccountStatementResponse:
        with self.db.connection() as conn:
            acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            if acc is None:
                raise AccountNotFoundError(f"Account '{account_id}' not found.")

            total = conn.execute(
                "SELECT COUNT(*) AS cnt FROM ledger_entries WHERE account_id = ?",
                (account_id,),
            ).fetchone()["cnt"]

            rows = conn.execute(
                """
                SELECT
                    le.id AS entry_id,
                    le.transaction_id,
                    t.tx_type,
                    le.direction,
                    le.amount_minor,
                    t.reference,
                    t.description,
                    le.created_at
                FROM ledger_entries le
                JOIN transactions t ON t.id = le.transaction_id
                WHERE le.account_id = ?
                ORDER BY le.created_at DESC, le.id ASC
                LIMIT ? OFFSET ?
                """,
                (account_id, limit, offset),
            ).fetchall()

        currency = acc["currency"]
        entries = [
            StatementEntryResponse(
                entry_id=r["entry_id"],
                transaction_id=r["transaction_id"],
                tx_type=TransactionType(r["tx_type"]),
                direction=EntryDirection(r["direction"]),
                amount_minor=r["amount_minor"],
                formatted_amount=format_minor_units(r["amount_minor"], currency),
                reference=r["reference"],
                description=r["description"],
                created_at=r["created_at"],
            )
            for r in rows
        ]
        return AccountStatementResponse(
            account_id=acc["id"],
            owner_name=acc["owner_name"],
            currency=currency,
            balance_minor=acc["balance_minor"],
            available_minor=acc["available_minor"],
            formatted_balance=format_minor_units(acc["balance_minor"], currency),
            entries=entries,
            total=total,
            limit=limit,
            offset=offset,
        )
