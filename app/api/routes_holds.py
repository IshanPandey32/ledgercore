"""REST endpoints for two-phase payment holds (authorize, capture, void)."""

from __future__ import annotations

from fastapi import APIRouter, Body, Header, Request, Response, status

from app.schemas.hold import HoldCaptureRequest, HoldCreateRequest, HoldResponse

router = APIRouter(prefix="/api/v1/holds", tags=["holds"])


@router.post("", response_model=HoldResponse, status_code=status.HTTP_201_CREATED)
def create_hold(
    payload: HoldCreateRequest,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> HoldResponse:
    result, replayed = request.app.state.ledger_service.create_hold(payload, idempotency_key=idempotency_key)
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    return result


@router.get("/{hold_id}", response_model=HoldResponse)
def get_hold(hold_id: str, request: Request) -> HoldResponse:
    return request.app.state.ledger_service.get_hold(hold_id)


@router.post("/{hold_id}/capture", response_model=HoldResponse)
def capture_hold(
    hold_id: str,
    request: Request,
    response: Response,
    payload: HoldCaptureRequest = Body(default_factory=HoldCaptureRequest),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> HoldResponse:
    result, replayed = request.app.state.ledger_service.capture_hold(
        hold_id, payload, idempotency_key=idempotency_key
    )
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    return result


@router.post("/{hold_id}/void", response_model=HoldResponse)
def void_hold(
    hold_id: str,
    request: Request,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> HoldResponse:
    result, replayed = request.app.state.ledger_service.void_hold(hold_id, idempotency_key=idempotency_key)
    if replayed:
        response.headers["X-Idempotency-Replayed"] = "true"
    return result
