"""Application configuration loaded from environment variables and optional .env file."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_dotenv(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Settings:
    app_name: str = "LedgerCore"
    app_env: str = "development"
    log_level: str = "INFO"
    database_url: str = "sqlite:///data/ledgercore.db"
    default_currency: str = "INR"
    api_key: str = ""
    rate_limit_requests: int = 120
    rate_limit_window_seconds: int = 60


def get_settings(
    database_url: str | None = None,
    api_key: str | None = None,
    rate_limit_requests: int | None = None,
    rate_limit_window_seconds: int | None = None,
) -> Settings:
    _load_dotenv(Path(".env"))
    return Settings(
        app_name=os.getenv("APP_NAME", "LedgerCore"),
        app_env=os.getenv("APP_ENV", "development"),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        database_url=database_url or os.getenv("DATABASE_URL", "sqlite:///data/ledgercore.db"),
        default_currency=os.getenv("DEFAULT_CURRENCY", "INR").upper(),
        api_key=os.getenv("API_KEY", "") if api_key is None else api_key,
        rate_limit_requests=int(os.getenv("RATE_LIMIT_REQUESTS", "120"))
        if rate_limit_requests is None
        else rate_limit_requests,
        rate_limit_window_seconds=int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))
        if rate_limit_window_seconds is None
        else rate_limit_window_seconds,
    )
