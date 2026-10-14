# CLPZ Licensing Architecture

## Overview

CLPZ uses a **one-time purchase, per-device license** model. A customer pays $20 USD once via Dodo Payments checkout, receives a license code, and activates CLPZ on one computer. After activation, the application works permanently offline.

## Design Principles

1. **Server-authoritative payment verification** — licenses are issued only after cryptographically verified Dodo webhook events
2. **Device-bound activation** — each license binds to exactly one device public key
3. **Offline-first** — after activation, no network access is required
4. **Fail-closed** — any ambiguity results in denial, not grant
5. **No recurring checks** — the signed token does not expire
6. **Proportionate protection** — prevent casual copying, not determined reverse engineering

## System Components

```
┌─────────────────────────────────────────────────────────────┐
│                     CLPZ Desktop App                         │
│  ┌─────────────┐  ┌──────────────┐  ┌───────────────────┐  │
│  │ clpz.html   │  │ licensing_   │  │ Local Token Store │  │
│  │ (UI +       │◄─┤ client.py    │◄─┤ (DPAPI-protected  │  │
│  │  activation)│  │ (HTTP +      │  │  private key +    │  │
│  │             │  │  crypto)     │  │  signed token)    │  │
│  └─────────────┘  └──────┬───────┘  └───────────────────┘  │
│                          │                                   │
│                          │ HTTP (127.0.0.1)                  │
└──────────────────────────┼───────────────────────────────────┘
                           │
┌──────────────────────────┼───────────────────────────────────┐
│                   FastAPI Backend                            │
│  ┌─────────────┐  ┌──────┴───────┐  ┌───────────────────┐  │
│  │ /api/license│  │ licensing/   │  │ dodo.py           │  │
│  │ /activate   │◄─┤ (business    │◄─┤ (webhook handler  │  │
│  │ /status     │  │  logic)      │  │  + license issuer)│  │
│  │ /transfer   │  │              │  │                   │  │
│  └─────────────┘  └──────┬───────┘  └───────────────────┘  │
│                          │                                   │
│                   ┌──────┴───────┐                          │
│                   │  SQLite DB   │                          │
│                   │ (licenses,   │                          │
│                   │  activations)│                          │
│                   └──────────────┘                          │
└─────────────────────────────────────────────────────────────┘
                           │
                    Dodo Payments
                    (webhook events)
```

## Cryptographic Design

### Key Hierarchy

| Key | Location | Purpose |
|-----|----------|---------|
| **License Signing Key (Ed25519)** | Server only (env var) | Signs activation tokens |
| **License Verification Public Key** | Embedded in desktop app | Verifies tokens locally |
| **Device Key Pair (Ed25519)** | Per-machine, DPAPI-protected | Proves device identity |

### Token Format

```
Activation Token (JWT-like, compact JSON):
{
  "version": 1,
  "license_id": "lic_xxxxxxxx",
  "product": "clpz-desktop",
  "device_key": "base64url(device_public_key)",
  "issued_at": 1697000000,
  "nonce": "base64url(random_16_bytes)"
}
```

Signed with Ed25519. The signature is appended as a third component (JWS compact serialization).

### Why Ed25519?

- Compact signatures (64 bytes)
- Fast verification (suitable for offline checks)
- Well-reviewed, modern algorithm
- Available in Python via `cryptography` library
- No patent concerns

## License Lifecycle

```
┌──────────┐    payment     ┌──────────┐   activation   ┌──────────┐
│ UNPAID   │───────────────►│ PAID     │───────────────►│ ACTIVE   │
│          │  (Dodo webhook)│ (code    │  (code + device │ (token   │
│          │                │ issued)  │   key)          │ stored)  │
└──────────┘                └──────────┘                └──────────┘
                                │                            │
                                │ transfer request           │ offline
                                ▼                            ▼
                           ┌──────────┐                ┌──────────┐
                           │ TRANSFER │                │ PERMANENT│
                           │ PENDING  │                │ OFFLINE  │
                           └──────────┘                └──────────┘
```

### States

| State | Description | Transitions |
|-------|-------------|-------------|
| `unpaid` | No payment received | → `paid` (verified webhook) |
| `paid` | Payment verified, code issued, not yet activated | → `active` (first activation) |
| `active` | Bound to one device, token issued | → `transfer_pending` (admin transfer) |
| `transfer_pending` | Admin approved transfer, awaiting new device | → `active` (new device activates) |
| `revoked` | Refund/chargeback processed | Terminal (no re-activation) |

## Database Schema (New Tables)

```sql
CREATE TABLE licenses (
    id TEXT PRIMARY KEY,              -- lic_<random>
    product_id TEXT NOT NULL,         -- matches Dodo product
    status TEXT NOT NULL DEFAULT 'unpaid',
    payment_provider TEXT,            -- 'dodo'
    payment_external_id TEXT,         -- Dodo payment/subscription id
    payment_amount_cents INTEGER,
    payment_currency TEXT,
    license_code TEXT UNIQUE,         -- human-readable activation code
    device_public_key TEXT,           -- bound device (NULL until activated)
    issued_at REAL,
    activated_at REAL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE TABLE license_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    license_id TEXT NOT NULL REFERENCES licenses(id),
    event_type TEXT NOT NULL,         -- 'issued', 'activated', 'transferred', 'revoked'
    device_public_key TEXT,
    details TEXT,                     -- JSON
    created_at REAL NOT NULL
);

CREATE TABLE license_signing_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    public_key TEXT NOT NULL,         -- Ed25519 public key (base64)
    private_key TEXT NOT NULL,        -- Ed25519 private key (encrypted at rest)
    created_at REAL NOT NULL,
    active INTEGER DEFAULT 1
);
```

## API Endpoints

All endpoints are under `/api/license/` and require the desktop session cookie (existing auth).

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/api/license/activate` | Activate with code + device key |
| `GET` | `/api/license/status` | Check license status |
| `POST` | `/api/license/transfer` | Request device transfer (admin) |
| `POST` | `/api/license/deactivate` | Deactivate current device |

## Environment Variables

| Variable | Purpose | Required |
|----------|---------|----------|
| `CLPZ_LICENSE_SIGNING_KEY` | Ed25519 private key (base64) for token signing | Yes (production) |
| `CLPZ_LICENSE_PUBLIC_KEY` | Ed25519 public key (base64) for local verification | Yes (desktop) |
| `CLPZ_LICENSE_PRODUCT_ID` | Dodo product ID for CLPZ Desktop | Yes |
| `CLPZ_LICENSE_PRICE_CENTS` | Price in cents (default 2000) | No |
| `CLPZ_LICENSE_CODE_PREFIX` | Prefix for license codes (default "CLPZ-") | No |

## Desktop Integration Points

### Activation Flow

1. User opens CLPZ → sees activation screen (if not activated)
2. User enters license code → `POST /api/license/activate`
3. Desktop generates device key pair (first run only)
4. Server verifies code, binds device, returns signed token
5. Desktop stores token + private key (DPAPI-protected)
6. CLPZ main interface loads

### Offline Validation

1. On startup, desktop reads stored token
2. Verifies Ed25519 signature using embedded public key
3. Checks device key matches current device's public key
4. If valid → proceed to main interface (no network needed)
5. If invalid → show activation screen

### DPAPI Protection (Windows)

The device private key is encrypted using Windows DPAPI (`CryptProtectData`) before being stored on disk. This ties the key to the Windows user account, preventing simple file copying.

## Dodo Payments Integration

The existing `backend/dodo.py` webhook handler is extended:

1. On `payment.succeeded` for the CLPZ Desktop product:
   - Generate unique license code
   - Store in `licenses` table with status `paid`
   - Include license code in webhook response metadata
2. The license code is delivered to the customer via:
   - Dodo checkout metadata (if supported)
   - Email confirmation (via existing email_service)
   - Customer's Dodo receipt

## Security Boundaries

| Boundary | Protection |
|----------|------------|
| Desktop ↔ Backend | localhost-only, session cookie |
| Backend ↔ Dodo | Webhook signature verification (Standard Webhooks) |
| Token forgery | Ed25519 signature, server-only private key |
| Token copying | Device key binding (token only valid on bound device) |
| Code guessing | 128-bit random codes, rate-limited activation |
| Database theft | Private signing key encrypted at rest |

## Limitations & Trade-offs

1. **Permanent offline tokens cannot be instantly revoked** — a refund/chargeback after activation does not immediately disable the offline copy. The license is marked `revoked` in the database, and the next online check will catch it.
2. **DPAPI is Windows-only** — on other platforms, the private key is stored with OS-level file permissions.
3. **Determined reverse engineering can bypass local checks** — the goal is preventing casual copying, not making piracy impossible.
4. **Device transfer requires server access** — a fully offline device cannot self-transfer; it needs one online check.
