"""Pydantic schemas for ledger reconciliation and trial balance audits."""

from __future__ import annotations

from pydantic import BaseModel


class CurrencyTotal(BaseModel):
    currency: str
    total_debits_minor: int
    total_credits_minor: int
    balanced: bool


class AuditDiscrepancy(BaseModel):
    category: str
    entity_id: str
    detail: str


class ReconciliationReport(BaseModel):
    status: str
    total_accounts: int
    total_transactions: int
    total_ledger_entries: int
    active_holds_count: int
    currency_totals: list[CurrencyTotal]
    discrepancies: list[AuditDiscrepancy]
    checked_at: str


class TrialBalanceRow(BaseModel):
    currency: str
    account_type: str
    account_count: int
    total_balance_minor: int
    formatted_total: str


class TrialBalanceResponse(BaseModel):
    rows: list[TrialBalanceRow]
    net_by_currency: dict[str, int]
    all_currencies_zero_sum: bool
    generated_at: str
