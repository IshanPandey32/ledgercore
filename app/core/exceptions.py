"""Typed domain exceptions mapped to consistent HTTP error responses."""

from __future__ import annotations


class LedgerError(Exception):
    status_code: int = 400
    error_code: str = "ledger_error"

    def __init__(self, message: str, *, status_code: int | None = None, error_code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code
        if error_code is not None:
            self.error_code = error_code


class AccountNotFoundError(LedgerError):
    status_code = 404
    error_code = "account_not_found"


class TransactionNotFoundError(LedgerError):
    status_code = 404
    error_code = "transaction_not_found"


class HoldNotFoundError(LedgerError):
    status_code = 404
    error_code = "hold_not_found"


class InvalidAccountStateError(LedgerError):
    status_code = 409
    error_code = "invalid_account_state"


class InvalidHoldStateError(LedgerError):
    status_code = 409
    error_code = "invalid_hold_state"


class InsufficientFundsError(LedgerError):
    status_code = 409
    error_code = "insufficient_funds"


class IdempotencyConflictError(LedgerError):
    status_code = 409
    error_code = "idempotency_conflict"


class CurrencyMismatchError(LedgerError):
    status_code = 400
    error_code = "currency_mismatch"


class InvalidTransferError(LedgerError):
    status_code = 400
    error_code = "invalid_transfer"
