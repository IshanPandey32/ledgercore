"""Phase 2 automated tests: double-entry deposits, withdrawals, transfers, and invariants."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.main import create_app


class TestPhase2Ledger(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app(database_url=":memory:")
        self.client = TestClient(self.app)
        self.alice = self.client.post(
            "/api/v1/accounts", json={"owner_name": "Alice", "currency": "INR"}
        ).json()["id"]
        self.bob = self.client.post(
            "/api/v1/accounts", json={"owner_name": "Bob", "currency": "INR"}
        ).json()["id"]
        self.usd_acc = self.client.post(
            "/api/v1/accounts", json={"owner_name": "Charlie", "currency": "USD"}
        ).json()["id"]

    def tearDown(self) -> None:
        self.client.close()

    def test_deposit_creates_balanced_double_entry_and_updates_balance(self) -> None:
        resp = self.client.post(
            "/api/v1/transactions/deposits",
            json={"account_id": self.alice, "amount_minor": 50050, "reference": "DEP-001"},
        )
        self.assertEqual(resp.status_code, 201)
        tx = resp.json()
        self.assertEqual(tx["tx_type"], "DEPOSIT")
        self.assertEqual(tx["formatted_amount"], "INR 500.50")
        self.assertEqual(len(tx["entries"]), 2)
        directions = {e["direction"]: e["amount_minor"] for e in tx["entries"]}
        self.assertEqual(directions, {"DEBIT": 50050, "CREDIT": 50050})

        alice = self.client.get(f"/api/v1/accounts/{self.alice}").json()
        self.assertEqual(alice["balance_minor"], 50050)
        self.assertEqual(alice["formatted_balance"], "INR 500.50")

        fetched_tx = self.client.get(f"/api/v1/transactions/{tx['id']}").json()
        self.assertEqual(fetched_tx["id"], tx["id"])

    def test_withdrawal_and_overdraft_protection(self) -> None:
        self.client.post("/api/v1/transactions/deposits", json={"account_id": self.alice, "amount_minor": 10000})

        ok = self.client.post("/api/v1/transactions/withdrawals", json={"account_id": self.alice, "amount_minor": 4000})
        self.assertEqual(ok.status_code, 201)

        overdraft = self.client.post(
            "/api/v1/transactions/withdrawals", json={"account_id": self.alice, "amount_minor": 7000}
        )
        self.assertEqual(overdraft.status_code, 409)
        self.assertEqual(overdraft.json()["error"], "insufficient_funds")

        alice = self.client.get(f"/api/v1/accounts/{self.alice}").json()
        self.assertEqual(alice["balance_minor"], 6000)

    def test_transfer_moves_funds_atomically_and_blocks_closing_nonzero_account(self) -> None:
        self.client.post("/api/v1/transactions/deposits", json={"account_id": self.alice, "amount_minor": 25000})

        tx = self.client.post(
            "/api/v1/transactions/transfers",
            json={
                "from_account_id": self.alice,
                "to_account_id": self.bob,
                "amount_minor": 12500,
                "reference": "INV-42",
                "description": "Split dinner",
            },
        )
        self.assertEqual(tx.status_code, 201)
        self.assertEqual(tx.json()["formatted_amount"], "INR 125.00")

        alice = self.client.get(f"/api/v1/accounts/{self.alice}").json()
        bob = self.client.get(f"/api/v1/accounts/{self.bob}").json()
        self.assertEqual(alice["balance_minor"], 12500)
        self.assertEqual(bob["balance_minor"], 12500)

        # Cannot close Bob's account while balance is non-zero
        close_resp = self.client.patch(f"/api/v1/accounts/{self.bob}/status", json={"status": "CLOSED"})
        self.assertEqual(close_resp.status_code, 409)
        self.assertEqual(close_resp.json()["error"], "invalid_account_state")

    def test_transfer_rejects_self_currency_mismatch_and_frozen_account(self) -> None:
        self.client.post("/api/v1/transactions/deposits", json={"account_id": self.alice, "amount_minor": 10000})

        # Self transfer
        self_tx = self.client.post(
            "/api/v1/transactions/transfers",
            json={"from_account_id": self.alice, "to_account_id": self.alice, "amount_minor": 100},
        )
        self.assertEqual(self_tx.status_code, 400)
        self.assertEqual(self_tx.json()["error"], "invalid_transfer")

        # Currency mismatch (INR -> USD)
        mismatch = self.client.post(
            "/api/v1/transactions/transfers",
            json={"from_account_id": self.alice, "to_account_id": self.usd_acc, "amount_minor": 100},
        )
        self.assertEqual(mismatch.status_code, 400)
        self.assertEqual(mismatch.json()["error"], "currency_mismatch")

        # Frozen destination
        self.client.patch(f"/api/v1/accounts/{self.bob}/status", json={"status": "FROZEN"})
        frozen_tx = self.client.post(
            "/api/v1/transactions/transfers",
            json={"from_account_id": self.alice, "to_account_id": self.bob, "amount_minor": 100},
        )
        self.assertEqual(frozen_tx.status_code, 409)
        self.assertEqual(frozen_tx.json()["error"], "invalid_account_state")

    def test_account_statement_and_global_zero_sum_invariant(self) -> None:
        self.client.post("/api/v1/transactions/deposits", json={"account_id": self.alice, "amount_minor": 30000})
        self.client.post(
            "/api/v1/transactions/transfers",
            json={"from_account_id": self.alice, "to_account_id": self.bob, "amount_minor": 10000},
        )
        self.client.post("/api/v1/transactions/withdrawals", json={"account_id": self.bob, "amount_minor": 2500})

        stmt = self.client.get(f"/api/v1/accounts/{self.alice}/statement").json()
        self.assertEqual(stmt["total"], 2)
        self.assertEqual(stmt["balance_minor"], 20000)
        self.assertEqual(stmt["formatted_balance"], "INR 200.00")

        # Global double-entry invariant: SUM(DEBIT) == SUM(CREDIT) across entire database
        with self.app.state.db.connection() as conn:
            row = conn.execute(
                """
                SELECT
                    SUM(CASE WHEN direction = 'DEBIT' THEN amount_minor ELSE 0 END) AS total_debits,
                    SUM(CASE WHEN direction = 'CREDIT' THEN amount_minor ELSE 0 END) AS total_credits
                FROM ledger_entries
                """
            ).fetchone()
            self.assertEqual(row["total_debits"], row["total_credits"])
            self.assertEqual(row["total_debits"], 42500)


if __name__ == "__main__":
    unittest.main()
