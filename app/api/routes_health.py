"""Health check endpoint verifying live database connectivity."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Request

from app import __version__

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(request: Request) -> dict[str, str]:
    db = request.app.state.db
    db_ok = db.ping()
    return {
        "status": "ok" if db_ok else "degraded",
        "service": request.app.state.settings.app_name,
        "version": __version__,
        "database": "ok" if db_ok else "error",
        "backend": db.backend,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
