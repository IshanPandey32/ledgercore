"""REST endpoints for idempotent deposits, withdrawals, transfers, and lookups."""

from __future__ import annotations

from fastapi import APIRouter, Header, Request, Response, status

from app.schemas.transaction import (
    DepositRequest,
    TransactionResponse,
    TransferRequest,
    WithdrawalRequest,
)

router = APIRouter(prefix="/api/v1/transactions", tags=["transactions"])


@router.post("/deposits", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
def create_deposit(
    payload: DepositRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> TransactionResponse:
    result, replayed = request.app.state.ledger_service.deposit(payload, idempotency_key=idempotency_key)
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    return result


@router.post("/withdrawals", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
def create_withdrawal(
    payload: WithdrawalRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> TransactionResponse:
    result, replayed = request.app.state.ledger_service.withdraw(payload, idempotency_key=idempotency_key)
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    return result


@router.post("/transfers", response_model=TransactionResponse, status_code=status.HTTP_201_CREATED)
def create_transfer(
    payload: TransferRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> TransactionResponse:
    result, replayed = request.app.state.ledger_service.transfer(payload, idempotency_key=idempotency_key)
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    return result


@router.get("/{transaction_id}", response_model=TransactionResponse)
def get_transaction(transaction_id: str, request: Request) -> TransactionResponse:
    return request.app.state.ledger_service.get_transaction(transaction_id)
