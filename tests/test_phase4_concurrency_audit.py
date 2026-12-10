"""Phase 4 automated tests: concurrency stress tests, double-spend defense, and reconciliation."""

from __future__ import annotations

import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.schemas.transaction import TransferRequest


class TestPhase4ConcurrencyAndAudit(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmpdir.name) / "stress_test.db"
        self.app = create_app(database_url=f"sqlite:///{self.db_path}")
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.tmpdir.cleanup()

    def test_root_redirects_to_docs(self) -> None:
        resp = self.client.get("/", follow_redirects=False)
        self.assertEqual(resp.status_code, 307)
        self.assertEqual(resp.headers["location"], "/docs")

    def test_double_spend_attack_under_30_concurrent_threads(self) -> None:
        """Alice has INR 1000.00; 30 threads simultaneously try to transfer INR 100.00 each."""
        alice = self.client.post("/api/v1/accounts", json={"owner_name": "Alice", "currency": "INR"}).json()["id"]
        bob = self.client.post("/api/v1/accounts", json={"owner_name": "Bob", "currency": "INR"}).json()["id"]
        self.client.post("/api/v1/transactions/deposits", json={"account_id": alice, "amount_minor": 100000})

        ledger = self.app.state.ledger_service

        def attempt_transfer(_i: int) -> str:
            try:
                ledger.transfer(TransferRequest(from_account_id=alice, to_account_id=bob, amount_minor=10000))
                return "OK"
            except Exception as exc:
                return getattr(exc, "error_code", type(exc).__name__)

        with ThreadPoolExecutor(max_workers=30) as pool:
            results = list(pool.map(attempt_transfer, range(30)))

        self.assertEqual(results.count("OK"), 10)
        self.assertEqual(results.count("insufficient_funds"), 20)

        alice_acc = self.client.get(f"/api/v1/accounts/{alice}").json()
        bob_acc = self.client.get(f"/api/v1/accounts/{bob}").json()
        self.assertEqual(alice_acc["balance_minor"], 0)
        self.assertEqual(bob_acc["balance_minor"], 100000)

        report = self.client.get("/api/v1/audit/reconcile").json()
        self.assertEqual(report["status"], "HEALTHY")
        self.assertEqual(report["discrepancies"], [])

    def test_bidirectional_transfers_40_threads_zero_deadlocks(self) -> None:
        """20 Alice->Bob and 20 Bob->Alice transfers fired simultaneously."""
        alice = self.client.post("/api/v1/accounts", json={"owner_name": "Alice", "currency": "INR"}).json()["id"]
        bob = self.client.post("/api/v1/accounts", json={"owner_name": "Bob", "currency": "INR"}).json()["id"]
        self.client.post("/api/v1/transactions/deposits", json={"account_id": alice, "amount_minor": 500000})
        self.client.post("/api/v1/transactions/deposits", json={"account_id": bob, "amount_minor": 500000})

        ledger = self.app.state.ledger_service

        def run_tx(i: int) -> str:
            src, dst = (alice, bob) if i % 2 == 0 else (bob, alice)
            ledger.transfer(TransferRequest(from_account_id=src, to_account_id=dst, amount_minor=1000))
            return "OK"

        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(run_tx, range(40)))

        self.assertEqual(results.count("OK"), 40)
        alice_bal = self.client.get(f"/api/v1/accounts/{alice}").json()["balance_minor"]
        bob_bal = self.client.get(f"/api/v1/accounts/{bob}").json()["balance_minor"]
        self.assertEqual(alice_bal, 500000)
        self.assertEqual(bob_bal, 500000)

        trial = self.client.get("/api/v1/audit/trial-balance").json()
        self.assertTrue(trial["all_currencies_zero_sum"])
        self.assertEqual(trial["net_by_currency"]["INR"], 0)

    def test_concurrent_idempotency_hammer_charges_only_once(self) -> None:
        """15 threads simultaneously send the exact same Idempotency-Key."""
        alice = self.client.post("/api/v1/accounts", json={"owner_name": "Alice", "currency": "INR"}).json()["id"]
        bob = self.client.post("/api/v1/accounts", json={"owner_name": "Bob", "currency": "INR"}).json()["id"]
        self.client.post("/api/v1/transactions/deposits", json={"account_id": alice, "amount_minor": 100000})

        ledger = self.app.state.ledger_service
        req = TransferRequest(from_account_id=alice, to_account_id=bob, amount_minor=20000)

        def fire(_i: int) -> str:
            tx, _replayed = ledger.transfer(req, idempotency_key="concurrent-idem-key-99")
            return tx.id

        with ThreadPoolExecutor(max_workers=15) as pool:
            tx_ids = list(pool.map(fire, range(15)))

        # Every thread must receive the exact same transaction ID
        self.assertEqual(len(set(tx_ids)), 1)
        self.assertEqual(self.client.get(f"/api/v1/accounts/{alice}").json()["balance_minor"], 80000)
        self.assertEqual(self.client.get(f"/api/v1/accounts/{bob}").json()["balance_minor"], 20000)

    def test_reconciliation_catches_one_paise_tampering(self) -> None:
        alice = self.client.post("/api/v1/accounts", json={"owner_name": "Alice", "currency": "INR"}).json()["id"]
        self.client.post("/api/v1/transactions/deposits", json={"account_id": alice, "amount_minor": 50000})

        # Simulate unauthorized/buggy direct DB edit (+1 paise drift)
        with self.app.state.db.transaction() as conn:
            conn.execute("UPDATE accounts SET balance_minor = balance_minor + 1 WHERE id = ?", (alice,))

        report = self.client.get("/api/v1/audit/reconcile").json()
        self.assertEqual(report["status"], "DRIFT_DETECTED")
        categories = [d["category"] for d in report["discrepancies"]]
        self.assertIn("balance_drift", categories)


if __name__ == "__main__":
    unittest.main()
