"""REST endpoints for ledger account management and statements."""

from __future__ import annotations

from fastapi import APIRouter, Query, Request, status

from app.schemas.account import (
    AccountCreate,
    AccountListResponse,
    AccountResponse,
    AccountStatus,
    AccountStatusUpdate,
    AccountType,
)
from app.schemas.transaction import AccountStatementResponse

router = APIRouter(prefix="/api/v1/accounts", tags=["accounts"])


@router.post("", response_model=AccountResponse, status_code=status.HTTP_201_CREATED)
def create_account(payload: AccountCreate, request: Request) -> AccountResponse:
    return request.app.state.account_service.create_account(payload)


@router.get("", response_model=AccountListResponse)
def list_accounts(
    request: Request,
    owner_name: str | None = Query(default=None),
    account_type: AccountType | None = Query(default=None),
    currency: str | None = Query(default=None, min_length=3, max_length=3),
    status_filter: AccountStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> AccountListResponse:
    return request.app.state.account_service.list_accounts(
        owner_name=owner_name,
        account_type=account_type,
        currency=currency,
        status=status_filter,
        limit=limit,
        offset=offset,
    )


@router.get("/{account_id}", response_model=AccountResponse)
def get_account(account_id: str, request: Request) -> AccountResponse:
    return request.app.state.account_service.get_account(account_id)


@router.patch("/{account_id}/status", response_model=AccountResponse)
def update_account_status(
    account_id: str,
    payload: AccountStatusUpdate,
    request: Request,
) -> AccountResponse:
    return request.app.state.account_service.update_status(account_id, payload.status)


@router.get("/{account_id}/statement", response_model=AccountStatementResponse)
def get_account_statement(
    account_id: str,
    request: Request,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> AccountStatementResponse:
    return request.app.state.ledger_service.get_account_statement(account_id, limit=limit, offset=offset)
