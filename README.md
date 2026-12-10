<div align="center">

<img src="docs/assets/ledgercore-banner.png" alt="LedgerCore — Double-Entry Financial Ledger API" width="100%" />

<br />

**A production-grade double-entry financial ledger API built from first principles with FastAPI, integer minor units, ACID transactions, atomic idempotency keys, two-phase payment holds, concurrency stress tests, and automated reconciliation audits.**

<br />

[![LedgerCore CI](https://github.com/IshanPandey32/ledgercore/actions/workflows/ci.yml/badge.svg)](https://github.com/IshanPandey32/ledgercore/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Tests](https://img.shields.io/badge/Tests-23%2F23%20Passing-10B981?logo=pytest&logoColor=white)](#testing--concurrency-proof)
[![Docker Ready](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)](Dockerfile)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

<p>
  <a href="#architecture">Architecture</a> •
  <a href="#two-phase-payment-holds">Payment Holds</a> •
  <a href="#api-reference">API Reference</a> •
  <a href="#testing--concurrency-proof">Concurrency Proof</a> •
  <a href="#quickstart">Quickstart</a>
</p>

</div>

---

## Why LedgerCore?

Naive wallet APIs run `UPDATE users SET balance = balance - 100` — which breaks under retries, concurrent transfers, floating-point rounding, and audit inquiries. **LedgerCore** implements real fintech ledger primitives:

- **Strict Double-Entry Accounting**: Every deposit, withdrawal, transfer, and hold capture writes balanced immutable `DEBIT` and `CREDIT` rows ($\sum 	ext{debits} = \sum 	ext{credits}$) using per-currency `SYSTEM` clearing accounts.
- **Integer Minor Units Only**: All balances and entries are stored as integer minor units (`₹500.50` → `50050` paise) with database-level `CHECK (amount_minor > 0)` constraints—zero floating-point drift.
- **Atomic Idempotency Keys**: Pass `Idempotency-Key` on any write endpoint. Keys and SHA-256 request fingerprints commit in the **exact same ACID transaction** as ledger entries—safe retries return `X-Idempotency-Replayed: true`, while payload mismatches return `409 idempotency_conflict`.
- **Two-Phase Payment Holds (`Hold → Capture / Void`)**: Reserve funds by lowering `available_minor` while keeping `balance_minor` intact, then settle via **full or partial capture** (automatically releasing any uncaptured remainder) or **void**.
- **Reconciliation & Trial Balance Audits**: `/api/v1/audit/reconcile` recomputes every account from raw `ledger_entries` + active `holds` and flags even a **1-paise** discrepancy (`DRIFT_DETECTED`).
- **Production Hardening**: Constant-time `X-API-Key` auth (`hmac.compare_digest`), per-IP sliding-window rate limiting (`429 + Retry-After`), structured JSON logs, Docker, Render blueprint, and GitHub Actions CI.

---

## Architecture

<div align="center">
  <img src="docs/assets/architecture.svg" alt="LedgerCore Architecture Diagram" width="100%" />
</div>

---

## Two-Phase Payment Holds

```mermaid
sequenceDiagram
    autonumber
    participant Client as Checkout / Ride App
    participant API as LedgerCore API
    participant DB as ACID Ledger (WAL)

    Client->>API: POST /api/v1/holds (INR 500.00, Idempotency-Key)
    API->>DB: BEGIN IMMEDIATE -> available_minor -= 50000, INSERT hold (ACTIVE)
    DB-->>Client: 201 Created (balance: 1000.00, available: 500.00)

    Note over Client,API: Ride finishes — actual fare is INR 320.00

    Client->>API: POST /api/v1/holds/{id}/capture (amount_minor: 32000)
    API->>DB: Post DEBIT Alice 32000 + CREDIT Merchant 32000
    API->>DB: Release INR 180.00 remainder back to Alice.available_minor
    DB-->>Client: 200 OK (status: CAPTURED, Alice balance & available: 680.00)
```

---

## API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Live database connectivity & version check |
| `POST` | `/api/v1/accounts` | Create an account (`ASSET`, `LIABILITY`, `REVENUE`, `EXPENSE`, `SYSTEM`) |
| `GET` | `/api/v1/accounts` | List accounts with currency, type, status filters & pagination |
| `GET` | `/api/v1/accounts/{id}` | Fetch account balances (`balance_minor`, `available_minor`, formatted) |
| `PATCH` | `/api/v1/accounts/{id}/status` | Freeze, reactivate, or close (requires zero balance) an account |
| `GET` | `/api/v1/accounts/{id}/statement` | Paginated immutable debit/credit statement |
| `POST` | `/api/v1/transactions/deposits` | Atomic double-entry deposit *(supports `Idempotency-Key`)* |
| `POST` | `/api/v1/transactions/withdrawals` | Atomic withdrawal with overdraft protection *(supports `Idempotency-Key`)* |
| `POST` | `/api/v1/transactions/transfers` | Deadlock-free account-to-account transfer *(supports `Idempotency-Key`)* |
| `GET` | `/api/v1/transactions/{id}` | Fetch transaction + balanced ledger entries |
| `POST` | `/api/v1/holds` | Place a payment authorization hold *(supports `Idempotency-Key`)* |
| `POST` | `/api/v1/holds/{id}/capture` | Full or partial capture with automatic remainder release |
| `POST` | `/api/v1/holds/{id}/void` | Release held funds back to `available_minor` |
| `GET` | `/api/v1/audit/reconcile` | Full ledger reconciliation verifying zero drift across all accounts & holds |
| `GET` | `/api/v1/audit/trial-balance` | Currency & account-type trial balance (net sum = `0`) |

---

## Testing & Concurrency Proof

Run all **23 automated tests** (including multi-threaded concurrency stress tests):

```bash
python -m unittest discover -s tests -v
```

What the concurrency suite proves against a real WAL-backed database:
- **30-Thread Double-Spend Attack**: Alice holds ₹1,000.00; 30 concurrent threads attempt ₹100.00 transfers simultaneously → **exact 10 succeed, 20 fail (`409 insufficient_funds`)**, zero drift.
- **40-Thread Bidirectional Deadlock Test**: 20 `Alice → Bob` and 20 `Bob → Alice` transfers fired simultaneously → **zero deadlocks**, exact conservation of funds.
- **15-Thread Idempotency Hammer**: 15 concurrent threads send the same `Idempotency-Key` → debited **exactly once**, all 15 receive the identical transaction ID.
- **1-Paise Tampering Detection**: Direct SQL balance mutation (`+1` paise) is immediately caught by `GET /api/v1/audit/reconcile` (`DRIFT_DETECTED`).

---

## Quickstart

```bash
git clone https://github.com/IshanPandey32/ledgercore.git
cd ledgercore
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate
pip install -r requirements.txt
python -m unittest discover -s tests -v
uvicorn app.main:app --host 127.0.0.1 --port 8002
```

Open `http://127.0.0.1:8002` (redirects automatically to interactive Swagger UI at `/docs`).

---

## Contributors

| Contributor | Role |
| :--- | :--- |
| [**Ishan Pandey**](https://github.com/IshanPandey32) | Creator, Architecture, Implementation & Deployment |
| [**Google Gemini**](https://gemini.google.com/) | AI Co-Architect & Pair Programmer |

---

## License

Released under the [MIT License](LICENSE). Built by [Ishan Pandey](https://github.com/IshanPandey32).
