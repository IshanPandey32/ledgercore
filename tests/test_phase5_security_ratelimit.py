"""Phase 5 automated tests: API key auth and per-IP sliding-window rate limiting."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.main import create_app


class TestPhase5SecurityAndRateLimit(unittest.TestCase):
    def test_api_key_protects_api_routes_while_health_stays_public(self) -> None:
        app = create_app(database_url=":memory:", api_key="super-secret-ledger-key")
        with TestClient(app) as client:
            self.assertEqual(client.get("/health").status_code, 200)

            missing = client.get("/api/v1/accounts")
            self.assertEqual(missing.status_code, 401)
            self.assertEqual(missing.json()["error"], "unauthorized")

            wrong = client.get("/api/v1/accounts", headers={"X-API-Key": "wrong-key"})
            self.assertEqual(wrong.status_code, 401)

            valid = client.get("/api/v1/accounts", headers={"X-API-Key": "super-secret-ledger-key"})
            self.assertEqual(valid.status_code, 200)

    def test_rate_limiter_enforces_quota(self) -> None:
        app = create_app(database_url=":memory:", rate_limit_requests=3, rate_limit_window_seconds=60)
        with TestClient(app) as client:
            for _ in range(3):
                self.assertEqual(client.get("/api/v1/accounts").status_code, 200)

            blocked = client.get("/api/v1/accounts")
            self.assertEqual(blocked.status_code, 429)
            self.assertEqual(blocked.json()["error"], "rate_limit_exceeded")
            self.assertIn("Retry-After", blocked.headers)


if __name__ == "__main__":
    unittest.main()
