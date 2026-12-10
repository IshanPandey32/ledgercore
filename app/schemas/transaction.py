"""Pydantic schemas for double-entry transactions and account statements."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class TransactionType(str, Enum):
    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    TRANSFER = "TRANSFER"
    HOLD = "HOLD"
    CAPTURE = "CAPTURE"
    VOID = "VOID"
    REFUND = "REFUND"


class TransactionStatus(str, Enum):
    PENDING = "PENDING"
    POSTED = "POSTED"
    VOIDED = "VOIDED"
    FAILED = "FAILED"


class EntryDirection(str, Enum):
    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


class DepositRequest(BaseModel):
    account_id: str = Field(..., min_length=1)
    amount_minor: int = Field(..., gt=0, description="Positive integer amount in minor units (e.g. paise/cents)")
    reference: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=255)


class WithdrawalRequest(BaseModel):
    account_id: str = Field(..., min_length=1)
    amount_minor: int = Field(..., gt=0, description="Positive integer amount in minor units (e.g. paise/cents)")
    reference: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=255)


class TransferRequest(BaseModel):
    from_account_id: str = Field(..., min_length=1)
    to_account_id: str = Field(..., min_length=1)
    amount_minor: int = Field(..., gt=0, description="Positive integer amount in minor units (e.g. paise/cents)")
    reference: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=255)


class LedgerEntryResponse(BaseModel):
    id: str
    transaction_id: str
    account_id: str
    direction: EntryDirection
    amount_minor: int
    formatted_amount: str
    created_at: str


class TransactionResponse(BaseModel):
    id: str
    tx_type: TransactionType
    status: TransactionStatus
    currency: str
    amount_minor: int
    formatted_amount: str
    reference: str | None
    description: str | None
    entries: list[LedgerEntryResponse]
    created_at: str


class StatementEntryResponse(BaseModel):
    entry_id: str
    transaction_id: str
    tx_type: TransactionType
    direction: EntryDirection
    amount_minor: int
    formatted_amount: str
    reference: str | None
    description: str | None
    created_at: str


class AccountStatementResponse(BaseModel):
    account_id: str
    owner_name: str
    currency: str
    balance_minor: int
    available_minor: int
    formatted_balance: str
    entries: list[StatementEntryResponse]
    total: int
    limit: int
    offset: int
