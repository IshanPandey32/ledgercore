"""Phase 3 automated tests: idempotency replay/conflict and two-phase payment holds."""

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from app.main import create_app


class TestPhase3IdempotencyAndHolds(unittest.TestCase):
    def setUp(self) -> None:
        self.app = create_app(database_url=":memory:")
        self.client = TestClient(self.app)
        self.alice = self.client.post(
            "/api/v1/accounts", json={"owner_name": "Alice", "currency": "INR"}
        ).json()["id"]
        self.merchant = self.client.post(
            "/api/v1/accounts", json={"owner_name": "CabCo Merchant", "currency": "INR"}
        ).json()["id"]
        self.client.post(
            "/api/v1/transactions/deposits",
            json={"account_id": self.alice, "amount_minor": 100000},  # INR 1000.00
        )

    def tearDown(self) -> None:
        self.client.close()

    def test_idempotent_transfer_prevents_double_charge(self) -> None:
        payload = {"from_account_id": self.alice, "to_account_id": self.merchant, "amount_minor": 25000}
        headers = {"Idempotency-Key": "idem-transfer-001"}

        first = self.client.post("/api/v1/transactions/transfers", json=payload, headers=headers)
        self.assertEqual(first.status_code, 201)
        self.assertNotIn("X-Idempotency-Replayed", first.headers)

        second = self.client.post("/api/v1/transactions/transfers", json=payload, headers=headers)
        self.assertEqual(second.status_code, 201)
        self.assertEqual(second.headers.get("X-Idempotency-Replayed"), "true")
        self.assertEqual(first.json()["id"], second.json()["id"])

        # Alice must only be debited once (100000 - 25000 = 75000)
        alice = self.client.get(f"/api/v1/accounts/{self.alice}").json()
        self.assertEqual(alice["balance_minor"], 75000)

    def test_idempotency_key_conflict_on_different_payload(self) -> None:
        headers = {"Idempotency-Key": "idem-conflict-001"}
        self.client.post(
            "/api/v1/transactions/transfers",
            json={"from_account_id": self.alice, "to_account_id": self.merchant, "amount_minor": 10000},
            headers=headers,
        )
        conflict = self.client.post(
            "/api/v1/transactions/transfers",
            json={"from_account_id": self.alice, "to_account_id": self.merchant, "amount_minor": 99999},
            headers=headers,
        )
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()["error"], "idempotency_conflict")

    def test_hold_and_partial_capture_releases_remainder(self) -> None:
        # Authorize INR 500.00 hold
        hold_resp = self.client.post(
            "/api/v1/holds",
            json={
                "from_account_id": self.alice,
                "to_account_id": self.merchant,
                "amount_minor": 50000,
                "reference": "RIDE-77",
            },
            headers={"Idempotency-Key": "idem-hold-77"},
        )
        self.assertEqual(hold_resp.status_code, 201)
        hold_id = hold_resp.json()["id"]

        # Balance still 1000.00, available dropped to 500.00
        alice = self.client.get(f"/api/v1/accounts/{self.alice}").json()
        self.assertEqual(alice["balance_minor"], 100000)
        self.assertEqual(alice["available_minor"], 50000)

        # Cannot transfer 600.00 because 500.00 is held
        blocked = self.client.post(
            "/api/v1/transactions/transfers",
            json={"from_account_id": self.alice, "to_account_id": self.merchant, "amount_minor": 60000},
        )
        self.assertEqual(blocked.status_code, 409)
        self.assertEqual(blocked.json()["error"], "insufficient_funds")

        # Partial capture of INR 320.00 -> releases INR 180.00 back to available
        cap_resp = self.client.post(
            f"/api/v1/holds/{hold_id}/capture",
            json={"amount_minor": 32000, "description": "Final cab fare"},
            headers={"Idempotency-Key": "idem-cap-77"},
        )
        self.assertEqual(cap_resp.status_code, 200)
        cap = cap_resp.json()
        self.assertEqual(cap["status"], "CAPTURED")
        self.assertEqual(cap["captured_minor"], 32000)
        self.assertIsNotNone(cap["capture_transaction_id"])

        # Replaying capture with same idempotency key returns same result without error
        cap_replay = self.client.post(
            f"/api/v1/holds/{hold_id}/capture",
            json={"amount_minor": 32000, "description": "Final cab fare"},
            headers={"Idempotency-Key": "idem-cap-77"},
        )
        self.assertEqual(cap_replay.status_code, 200)
        self.assertEqual(cap_replay.headers.get("X-Idempotency-Replayed"), "true")

        # Alice: balance = 680.00, available = 680.00; Merchant: 320.00
        alice_after = self.client.get(f"/api/v1/accounts/{self.alice}").json()
        merchant_after = self.client.get(f"/api/v1/accounts/{self.merchant}").json()
        self.assertEqual(alice_after["balance_minor"], 68000)
        self.assertEqual(alice_after["available_minor"], 68000)
        self.assertEqual(merchant_after["balance_minor"], 32000)

    def test_hold_void_restores_available_funds_and_blocks_reuse(self) -> None:
        hold_id = self.client.post(
            "/api/v1/holds",
            json={"from_account_id": self.alice, "to_account_id": self.merchant, "amount_minor": 40000},
        ).json()["id"]

        void_resp = self.client.post(f"/api/v1/holds/{hold_id}/void")
        self.assertEqual(void_resp.status_code, 200)
        self.assertEqual(void_resp.json()["status"], "VOIDED")

        alice = self.client.get(f"/api/v1/accounts/{self.alice}").json()
        self.assertEqual(alice["balance_minor"], 100000)
        self.assertEqual(alice["available_minor"], 100000)

        # Cannot capture a voided hold
        cap_after_void = self.client.post(f"/api/v1/holds/{hold_id}/capture", json={})
        self.assertEqual(cap_after_void.status_code, 409)
        self.assertEqual(cap_after_void.json()["error"], "invalid_hold_state")


if __name__ == "__main__":
    unittest.main()
