"""Ledger reconciliation and trial balance verification engine."""

from __future__ import annotations

from datetime import datetime, timezone

from app.core.database import Database
from app.schemas.audit import (
    AuditDiscrepancy,
    CurrencyTotal,
    ReconciliationReport,
    TrialBalanceResponse,
    TrialBalanceRow,
)
from app.services.account_service import format_minor_units


class AuditService:
    """Verifies mathematical integrity of accounts, holds, and immutable ledger entries."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def reconcile(self) -> ReconciliationReport:
        now = datetime.now(timezone.utc).isoformat()
        discrepancies: list[AuditDiscrepancy] = []

        with self.db.connection() as conn:
            total_accounts = conn.execute("SELECT COUNT(*) AS c FROM accounts").fetchone()["c"]
            total_transactions = conn.execute("SELECT COUNT(*) AS c FROM transactions").fetchone()["c"]
            total_entries = conn.execute("SELECT COUNT(*) AS c FROM ledger_entries").fetchone()["c"]
            active_holds_count = conn.execute(
                "SELECT COUNT(*) AS c FROM holds WHERE status = 'ACTIVE'"
            ).fetchone()["c"]

            # 1. Per-currency global debit == credit check
            currency_rows = conn.execute(
                """
                SELECT
                    t.currency,
                    SUM(CASE WHEN le.direction = 'DEBIT' THEN le.amount_minor ELSE 0 END) AS debits,
                    SUM(CASE WHEN le.direction = 'CREDIT' THEN le.amount_minor ELSE 0 END) AS credits
                FROM ledger_entries le
                JOIN transactions t ON t.id = le.transaction_id
                GROUP BY t.currency
                ORDER BY t.currency ASC
                """
            ).fetchall()

            currency_totals: list[CurrencyTotal] = []
            for row in currency_rows:
                balanced = row["debits"] == row["credits"]
                currency_totals.append(
                    CurrencyTotal(
                        currency=row["currency"],
                        total_debits_minor=row["debits"],
                        total_credits_minor=row["credits"],
                        balanced=balanced,
                    )
                )
                if not balanced:
                    discrepancies.append(
                        AuditDiscrepancy(
                            category="currency_imbalance",
                            entity_id=row["currency"],
                            detail=f"Debits ({row['debits']}) != Credits ({row['credits']})",
                        )
                    )

            # 2. Per-transaction zero-sum check
            unbalanced_txs = conn.execute(
                """
                SELECT
                    transaction_id,
                    SUM(CASE WHEN direction = 'DEBIT' THEN amount_minor ELSE 0 END) AS debits,
                    SUM(CASE WHEN direction = 'CREDIT' THEN amount_minor ELSE 0 END) AS credits
                FROM ledger_entries
                GROUP BY transaction_id
                HAVING debits != credits
                """
            ).fetchall()
            for tx in unbalanced_txs:
                discrepancies.append(
                    AuditDiscrepancy(
                        category="unbalanced_transaction",
                        entity_id=tx["transaction_id"],
                        detail=f"Transaction debits ({tx['debits']}) != credits ({tx['credits']})",
                    )
                )

            # 3. Recompute every account's balance & available balance from raw ledger + active holds
            account_checks = conn.execute(
                """
                SELECT
                    a.id,
                    a.balance_minor AS cached_balance,
                    a.available_minor AS cached_available,
                    COALESCE((
                        SELECT SUM(CASE WHEN le.direction = 'CREDIT' THEN le.amount_minor ELSE -le.amount_minor END)
                        FROM ledger_entries le
                        WHERE le.account_id = a.id
                    ), 0) AS computed_balance,
                    COALESCE((
                        SELECT SUM(h.amount_minor)
                        FROM holds h
                        WHERE h.from_account_id = a.id AND h.status = 'ACTIVE'
                    ), 0) AS active_holds_minor
                FROM accounts a
                ORDER BY a.id ASC
                """
            ).fetchall()

            for acc in account_checks:
                if acc["cached_balance"] != acc["computed_balance"]:
                    discrepancies.append(
                        AuditDiscrepancy(
                            category="balance_drift",
                            entity_id=acc["id"],
                            detail=(
                                f"Cached balance ({acc['cached_balance']}) != "
                                f"ledger sum ({acc['computed_balance']})"
                            ),
                        )
                    )
                expected_available = acc["computed_balance"] - acc["active_holds_minor"]
                if acc["cached_available"] != expected_available:
                    discrepancies.append(
                        AuditDiscrepancy(
                            category="available_balance_drift",
                            entity_id=acc["id"],
                            detail=(
                                f"Cached available ({acc['cached_available']}) != "
                                f"expected ({expected_available}, active holds={acc['active_holds_minor']})"
                            ),
                        )
                    )

        return ReconciliationReport(
            status="HEALTHY" if not discrepancies else "DRIFT_DETECTED",
            total_accounts=total_accounts,
            total_transactions=total_transactions,
            total_ledger_entries=total_entries,
            active_holds_count=active_holds_count,
            currency_totals=currency_totals,
            discrepancies=discrepancies,
            checked_at=now,
        )

    def trial_balance(self) -> TrialBalanceResponse:
        now = datetime.now(timezone.utc).isoformat()
        with self.db.connection() as conn:
            grouped = conn.execute(
                """
                SELECT
                    currency,
                    account_type,
                    COUNT(*) AS cnt,
                    SUM(balance_minor) AS total_minor
                FROM accounts
                GROUP BY currency, account_type
                ORDER BY currency ASC, account_type ASC
                """
            ).fetchall()

        rows: list[TrialBalanceRow] = []
        net_by_currency: dict[str, int] = {}
        for r in grouped:
            curr = r["currency"]
            total_minor = r["total_minor"] or 0
            net_by_currency[curr] = net_by_currency.get(curr, 0) + total_minor
            rows.append(
                TrialBalanceRow(
                    currency=curr,
                    account_type=r["account_type"],
                    account_count=r["cnt"],
                    total_balance_minor=total_minor,
                    formatted_total=format_minor_units(total_minor, curr),
                )
            )

        return TrialBalanceResponse(
            rows=rows,
            net_by_currency=net_by_currency,
            all_currencies_zero_sum=all(v == 0 for v in net_by_currency.values()),
            generated_at=now,
        )
