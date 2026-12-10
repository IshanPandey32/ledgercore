"""REST endpoints for ledger reconciliation and trial balance audits."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.schemas.audit import ReconciliationReport, TrialBalanceResponse

router = APIRouter(prefix="/api/v1/audit", tags=["audit"])


@router.get("/reconcile", response_model=ReconciliationReport)
def run_reconciliation(request: Request) -> ReconciliationReport:
    return request.app.state.audit_service.reconcile()


@router.get("/trial-balance", response_model=TrialBalanceResponse)
def get_trial_balance(request: Request) -> TrialBalanceResponse:
    return request.app.state.audit_service.trial_balance()
