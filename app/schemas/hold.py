"""Pydantic schemas for two-phase payment holds (authorize, capture, void)."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class HoldStatus(str, Enum):
    ACTIVE = "ACTIVE"
    CAPTURED = "CAPTURED"
    VOIDED = "VOIDED"


class HoldCreateRequest(BaseModel):
    from_account_id: str = Field(..., min_length=1)
    to_account_id: str = Field(..., min_length=1)
    amount_minor: int = Field(..., gt=0, description="Amount to reserve in minor units")
    reference: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=255)


class HoldCaptureRequest(BaseModel):
    amount_minor: int | None = Field(
        default=None,
        gt=0,
        description="Optional partial capture amount (<= held amount). Omit to capture full hold.",
    )
    description: str | None = Field(default=None, max_length=255)


class HoldResponse(BaseModel):
    id: str
    from_account_id: str
    to_account_id: str
    currency: str
    amount_minor: int
    captured_minor: int
    formatted_amount: str
    formatted_captured: str
    status: HoldStatus
    capture_transaction_id: str | None
    reference: str | None
    description: str | None
    created_at: str
    updated_at: str
