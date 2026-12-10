"""FastAPI application factory for LedgerCore."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app import __version__
from app.api.routes_accounts import router as accounts_router
from app.api.routes_audit import router as audit_router
from app.api.routes_health import router as health_router
from app.api.routes_holds import router as holds_router
from app.api.routes_transactions import router as transactions_router
from app.core.config import get_settings
from app.core.database import Database
from app.core.exceptions import LedgerError
from app.core.logging import configure_logging
from app.core.rate_limit import SlidingWindowRateLimiter
from app.core.security import verify_api_key
from app.services.account_service import AccountService
from app.services.audit_service import AuditService
from app.services.ledger_service import LedgerService


def create_app(
    database_url: str | None = None,
    *,
    api_key: str | None = None,
    rate_limit_requests: int | None = None,
    rate_limit_window_seconds: int | None = None,
) -> FastAPI:
    settings = get_settings(
        database_url=database_url,
        api_key=api_key,
        rate_limit_requests=rate_limit_requests,
        rate_limit_window_seconds=rate_limit_window_seconds,
    )
    configure_logging(settings.log_level)

    db = Database(settings.database_url)
    db.init_schema()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        app.state.db.close()

    app = FastAPI(
        title=f"{settings.app_name} — Double-Entry Financial Ledger API",
        version=__version__,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.db = db
    app.state.rate_limiter = SlidingWindowRateLimiter(
        max_requests=settings.rate_limit_requests,
        window_seconds=settings.rate_limit_window_seconds,
    )
    app.state.account_service = AccountService(db)
    app.state.ledger_service = LedgerService(db)
    app.state.audit_service = AuditService(db)

    @app.middleware("http")
    async def security_and_rate_limit_middleware(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            client_ip = request.client.host if request.client else "unknown"
            allowed, retry_after = app.state.rate_limiter.allow(client_ip)
            if not allowed:
                return JSONResponse(
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                    content={
                        "error": "rate_limit_exceeded",
                        "message": f"Too many requests. Retry after {retry_after}s.",
                    },
                )
            if settings.api_key:
                provided = request.headers.get("X-API-Key")
                if not verify_api_key(provided, settings.api_key):
                    return JSONResponse(
                        status_code=401,
                        content={"error": "unauthorized", "message": "Invalid or missing X-API-Key header."},
                    )
        return await call_next(request)

    @app.get("/", include_in_schema=False)
    def root_redirect() -> RedirectResponse:
        return RedirectResponse(url="/docs")

    @app.exception_handler(LedgerError)
    async def ledger_error_handler(_request: Request, exc: LedgerError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": exc.error_code, "message": exc.message},
        )

    app.include_router(health_router)
    app.include_router(accounts_router)
    app.include_router(transactions_router)
    app.include_router(holds_router)
    app.include_router(audit_router)
    return app


app = create_app()
