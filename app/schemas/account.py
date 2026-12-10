"""Pydantic request and response schemas for accounts."""

from __future__ import annotations

import re
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class AccountType(str, Enum):
    ASSET = "ASSET"
    LIABILITY = "LIABILITY"
    REVENUE = "REVENUE"
    EXPENSE = "EXPENSE"
    SYSTEM = "SYSTEM"


class AccountStatus(str, Enum):
    ACTIVE = "ACTIVE"
    FROZEN = "FROZEN"
    CLOSED = "CLOSED"


class AccountCreate(BaseModel):
    owner_name: str = Field(..., min_length=1, max_length=120, examples=["Ishan Pandey"])
    account_type: AccountType = Field(default=AccountType.ASSET)
    currency: str = Field(default="INR", min_length=3, max_length=3, examples=["INR", "USD"])
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("owner_name")
    @classmethod
    def strip_owner_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("owner_name must not be blank.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if not re.fullmatch(r"[A-Z]{3}", cleaned):
            raise ValueError("currency must be a 3-letter ISO-4217 code (e.g. INR, USD, EUR).")
        return cleaned


class AccountStatusUpdate(BaseModel):
    status: AccountStatus


class AccountResponse(BaseModel):
    id: str
    owner_name: str
    account_type: AccountType
    currency: str
    balance_minor: int
    available_minor: int
    formatted_balance: str
    status: AccountStatus
    metadata: dict[str, Any]
    created_at: str
    updated_at: str


class AccountListResponse(BaseModel):
    items: list[AccountResponse]
    total: int
    limit: int
    offset: int
