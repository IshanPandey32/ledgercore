"""Phase 1 automated tests: health check, account CRUD, validation, and DB invariants."""

from __future__ import annotations

import sqlite3
import unittest

from fastapi.testclient import TestClient

from app.main import create_app


class TestPhase1Accounts(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app(database_url=":memory:")
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()

    def test_health_endpoint(self) -> None:
        resp = self.client.get("/health")
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "ok")
        self.assertEqual(body["database"], "ok")
        self.assertEqual(body["backend"], "sqlite")

    def test_create_and_fetch_account(self) -> None:
        resp = self.client.post(
            "/api/v1/accounts",
            json={
                "owner_name": "  Ishan Pandey  ",
                "account_type": "ASSET",
                "currency": "inr",
                "metadata": {"tier": "primary"},
            },
        )
        self.assertEqual(resp.status_code, 201)
        created = resp.json()
        self.assertTrue(created["id"].startswith("acc_"))
        self.assertEqual(created["owner_name"], "Ishan Pandey")
        self.assertEqual(created["currency"], "INR")
        self.assertEqual(created["balance_minor"], 0)
        self.assertEqual(created["available_minor"], 0)
        self.assertEqual(created["formatted_balance"], "INR 0.00")
        self.assertEqual(created["status"], "ACTIVE")
        self.assertEqual(created["metadata"], {"tier": "primary"})

        fetched = self.client.get(f"/api/v1/accounts/{created['id']}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["id"], created["id"])

    def test_validation_rejects_bad_currency_and_blank_owner(self) -> None:
        bad_currency = self.client.post(
            "/api/v1/accounts",
            json={"owner_name": "Alice", "currency": "12A"},
        )
        self.assertEqual(bad_currency.status_code, 422)

        blank_owner = self.client.post(
            "/api/v1/accounts",
            json={"owner_name": "   ", "currency": "USD"},
        )
        self.assertEqual(blank_owner.status_code, 422)

    def test_get_missing_account_returns_404(self) -> None:
        resp = self.client.get("/api/v1/accounts/acc_doesnotexist")
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()["error"], "account_not_found")

    def test_list_accounts_with_filters_and_pagination(self) -> None:
        self.client.post("/api/v1/accounts", json={"owner_name": "Alice", "currency": "INR", "account_type": "ASSET"})
        self.client.post("/api/v1/accounts", json={"owner_name": "Bob", "currency": "USD", "account_type": "ASSET"})
        self.client.post("/api/v1/accounts", json={"owner_name": "System Vault", "currency": "INR", "account_type": "SYSTEM"})

        inr_only = self.client.get("/api/v1/accounts", params={"currency": "INR"}).json()
        self.assertEqual(inr_only["total"], 2)
        self.assertEqual(len(inr_only["items"]), 2)

        system_only = self.client.get("/api/v1/accounts", params={"account_type": "SYSTEM"}).json()
        self.assertEqual(system_only["total"], 1)
        self.assertEqual(system_only["items"][0]["owner_name"], "System Vault")

        paged = self.client.get("/api/v1/accounts", params={"limit": 1, "offset": 1}).json()
        self.assertEqual(paged["total"], 3)
        self.assertEqual(len(paged["items"]), 1)

    def test_account_status_lifecycle(self) -> None:
        acc_id = self.client.post("/api/v1/accounts", json={"owner_name": "Priya"}).json()["id"]

        frozen = self.client.patch(f"/api/v1/accounts/{acc_id}/status", json={"status": "FROZEN"})
        self.assertEqual(frozen.status_code, 200)
        self.assertEqual(frozen.json()["status"], "FROZEN")

        active = self.client.patch(f"/api/v1/accounts/{acc_id}/status", json={"status": "ACTIVE"})
        self.assertEqual(active.status_code, 200)
        self.assertEqual(active.json()["status"], "ACTIVE")

        closed = self.client.patch(f"/api/v1/accounts/{acc_id}/status", json={"status": "CLOSED"})
        self.assertEqual(closed.status_code, 200)
        self.assertEqual(closed.json()["status"], "CLOSED")

        reopen = self.client.patch(f"/api/v1/accounts/{acc_id}/status", json={"status": "ACTIVE"})
        self.assertEqual(reopen.status_code, 409)
        self.assertEqual(reopen.json()["error"], "invalid_account_state")

    def test_database_enforces_positive_ledger_entry_amounts(self) -> None:
        acc_id = self.client.post("/api/v1/accounts", json={"owner_name": "Audit Test"}).json()["id"]
        with self.app.state.db.connection() as conn:
            conn.execute(
                """
                INSERT INTO transactions (id, reference, tx_type, status, currency, description, created_at)
                VALUES ('tx_1', 'ref', 'DEPOSIT', 'POSTED', 'INR', 'test', '2026-12-10T00:00:00Z')
                """
            )
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute(
                    """
                    INSERT INTO ledger_entries (id, transaction_id, account_id, direction, amount_minor, created_at)
                    VALUES ('le_1', 'tx_1', ?, 'CREDIT', 0, '2026-12-10T00:00:00Z')
                    """,
                    (acc_id,),
                )


if __name__ == "__main__":
    unittest.main()
