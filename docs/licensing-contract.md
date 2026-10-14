# CLPZ Licensing API Contract

**Version:** 1.0
**Status:** Frozen — workers must implement exactly this contract
**Last updated:** 2026-10-14

---

## 1. Activation Token Format

### Structure

JWS Compact Serialization: `base64url(header).base64url(payload).base64url(signature)`

### Header

```json
{
  "alg": "EdDSA",
  "typ": "CLPZ-License",
  "kid": "clpz-license-v1"
}
```

### Payload

```json
{
  "version": 1,
  "license_id": "lic_XXXXXXXXXXXXXXXX",
  "product": "clpz-desktop",
  "device_key": "<base64url(Ed25519 public key, 32 bytes)>",
  "issued_at": 1697000000,
  "nonce": "<base64url(16 random bytes)>"
}
```

| Field | Type | Description |
|-------|------|-------------|
| `version` | integer | Token format version (always 1) |
| `license_id` | string | Unique license identifier |
| `product` | string | Product identifier (always "clpz-desktop") |
| `device_key` | string | Base64url-encoded Ed25519 public key of the bound device |
| `issued_at` | integer | Unix timestamp of activation |
| `nonce` | string | Random nonce (prevents token replay across licenses) |

### Signature

- Algorithm: Ed25519 (EdDSA over Curve25519)
- Signed content: `base64url(header) + "." + base64url(payload)`
- Signature: raw 64 bytes, base64url-encoded
- Private key: server-only, never leaves the backend
- Public key: embedded in desktop app for offline verification

### Token Properties

- **Non-expiring** — no `exp` claim; the token is valid forever for the purchased version
- **Device-bound** — the `device_key` claim binds the token to one device
- **Single-use per device** — a token for device A cannot be used on device B

---

## 2. API Endpoints

All endpoints are prefixed with `/api/license/`. All require a valid desktop session cookie.

### 2.1 Activate License

Activates a license code on the current device.

**Request**

```
POST /api/license/activate
Content-Type: application/json
```

```json
{
  "license_code": "CLPZ-ABCD-1234-EFGH",
  "device_public_key": "<base64url(Ed25519 public key)>"
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `license_code` | string | Yes | The license code issued after purchase |
| `device_public_key` | string | Yes | Base64url-encoded Ed25519 public key |

**Response — Success (200)**

```json
{
  "status": "active",
  "license_id": "lic_XXXXXXXXXXXXXXXX",
  "activation_token": "<JWS compact token>",
  "product": "clpz-desktop",
  "activated_at": 1697000000
}
```

**Response — Errors**

| HTTP | Code | Description |
|------|------|-------------|
| 400 | `INVALID_CODE` | Malformed license code |
| 404 | `CODE_NOT_FOUND` | License code does not exist |
| 409 | `ALREADY_ACTIVATED` | License already bound to a different device |
| 410 | `LICENSE_REVOKED` | License has been revoked (refund/chargeback) |
| 429 | `RATE_LIMITED` | Too many activation attempts |
| 503 | `SERVER_ERROR` | Internal server error |

Error response body:

```json
{
  "error": {
    "code": "ALREADY_ACTIVATED",
    "message": "This license is already activated on another computer. "
               "Contact support to transfer it."
  }
}
```

### 2.2 Check License Status

Returns the current license status for the desktop installation.

**Request**

```
GET /api/license/status
```

**Response — Activated (200)**

```json
{
  "status": "active",
  "license_id": "lic_XXXXXXXXXXXXXXXX",
  "product": "clpz-desktop",
  "activated_at": 1697000000,
  "offline_valid": true
}
```

**Response — Not Activated (200)**

```json
{
  "status": "inactive",
  "message": "CLPZ is not activated. Enter your license code to continue."
}
```

### 2.3 Deactivate License

Deactivates the current device, freeing the license for activation on another device.

**Request**

```
POST /api/license/deactivate
Content-Type: application/json
```

```json
{
  "license_code": "CLPZ-ABCD-1234-EFGH"
}
```

**Response — Success (200)**

```json
{
  "status": "deactivated",
  "message": "License deactivated. You can now activate on another computer."
}
```

### 2.4 Request Device Transfer

Requests a device transfer (requires admin approval or automated policy).

**Request**

```
POST /api/license/transfer
Content-Type: application/json
```

```json
{
  "license_code": "CLPZ-ABCD-1234-EFGH",
  "reason": "Hardware replacement"
}
```

**Response — Success (200)**

```json
{
  "status": "transfer_approved",
  "message": "Device transfer approved. You can now activate on the new computer."
}
```

**Response — Error (403)**

```json
{
  "error": {
    "code": "TRANSFER_DENIED",
    "message": "Device transfer request denied. Contact support."
  }
}
```

---

## 3. License Code Format

```
CLPZ-XXXX-XXXX-XXXX
```

- Prefix: `CLPZ-`
- 12 characters from alphabet: `ABCDEFGHJKLMNPQRSTUVWXYZ23456789` (no ambiguous chars)
- Total entropy: 12 chars × 5.17 bits ≈ 62 bits
- Generated with `secrets.choice()` (CSPRNG)
- Stored as uppercase, compared case-insensitively

---

## 4. Dodo Webhook Extension

The existing Dodo webhook handler (`backend/dodo.py`) is extended to issue license codes.

### New Event Handling

On `payment.succeeded` where `product_id` matches `CLPZ_LICENSE_PRODUCT_ID`:

1. Generate license code
2. Create license record in database
3. Store Dodo payment metadata on the license
4. Return license code in webhook processing result

### Webhook Response Extension

The `process_webhook()` return dict gains a new field:

```python
{
    "event": "payment.succeeded",
    "created": True,
    "payment_id": "pay_xxx",
    "user_id": "user_xxx",
    "credits": 0,
    "license_code": "CLPZ-ABCD-1234-EFGH",  # NEW
    "license_id": "lic_xxx"                    # NEW
}
```

### Idempotency

License issuance follows the same idempotency pattern as credit grants:
- The Dodo event ID is the idempotency key
- A replayed webhook does not issue a second license code
- If the same payment event is processed twice, the same license code is returned

---

## 5. Desktop Client Contract

### 5.1 Device Key Generation

```python
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

private_key = Ed25519PrivateKey.generate()
public_key = private_key.public_key()

# Serialize
private_bytes = private_key.private_bytes(
    encoding=serialization.Encoding.Raw,
    format=serialization.PrivateFormat.Raw,
    encryption_algorithm=serialization.NoEncryption()
)
public_bytes = public_key.public_bytes(
    encoding=serialization.Encoding.Raw,
    format=serialization.PublicFormat.Raw
)
```

### 5.2 DPAPI Protection (Windows)

```python
import ctypes
from ctypes import wintypes

# CryptProtectData / CryptUnprotectData
# Stores private key encrypted with user's Windows credentials
```

### 5.3 Local Token Verification

```python
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import base64, json

def verify_token(token: str, embedded_public_key: str) -> dict:
    """
    Verify an activation token locally.
    Returns the payload dict if valid, raises exception if invalid.
    """
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid token format")
    
    header_b64, payload_b64, signature_b64 = parts
    
    # Decode and verify header
    header = json.loads(base64.urlsafe_b64decode(header_b64 + "=="))
    if header.get("alg") != "EdDSA" or header.get("typ") != "CLPZ-License":
        raise ValueError("Invalid token header")
    
    # Verify signature
    public_key = Ed25519PublicKey.from_public_bytes(
        base64.urlsafe_b64decode(embedded_public_key + "==")
    )
    signing_input = f"{header_b64}.{payload_b64}".encode()
    signature = base64.urlsafe_b64decode(signature_b64 + "==")
    public_key.verify(signature, signing_input)
    
    # Decode payload
    payload = json.loads(base64.urlsafe_b64decode(payload_b64 + "=="))
    
    # Validate required fields
    for field in ("version", "license_id", "product", "device_key", "issued_at", "nonce"):
        if field not in payload:
            raise ValueError(f"Missing field: {field}")
    
    if payload["version"] != 1:
        raise ValueError("Unsupported token version")
    if payload["product"] != "clpz-desktop":
        raise ValueError("Wrong product")
    
    return payload
```

### 5.4 Activation Flow (Desktop)

```
1. User opens CLPZ
2. Desktop checks for stored token
3. If token exists:
   a. Verify signature locally
   b. Check device_key matches current device
   c. If valid → load main interface (OFFLINE OK)
   d. If invalid → show activation screen
4. If no token:
   a. Show activation screen
   b. User enters license code
   c. Desktop generates device key pair (first run)
   d. POST /api/license/activate
   e. On success: store token + private key (DPAPI)
   f. Load main interface
```

---

## 6. Error Codes

| Code | HTTP | Meaning | User-Facing Message |
|------|------|---------|---------------------|
| `INVALID_CODE` | 400 | Malformed license code | "Invalid license code format. Check and try again." |
| `CODE_NOT_FOUND` | 404 | Code doesn't exist | "License code not found. Check and try again." |
| `ALREADY_ACTIVATED` | 409 | Bound to another device | "This license is already activated on another computer. Contact support to transfer it." |
| `LICENSE_REVOKED` | 410 | Revoked (refund) | "This license has been revoked. Contact support." |
| `RATE_LIMITED` | 429 | Too many attempts | "Too many attempts. Please wait and try again." |
| `SERVER_ERROR` | 503 | Server error | "Activation service unavailable. Please try again later." |
| `TRANSFER_DENIED` | 403 | Transfer not allowed | "Device transfer denied. Contact support." |
| `TOKEN_INVALID` | — | Local verification failed | "License verification failed. Please reactivate." |
| `TOKEN_DEVICE_MISMATCH` | — | Wrong device | "License is bound to a different computer." |

---

## 7. Rate Limiting

| Endpoint | Limit | Window |
|----------|-------|--------|
| `/api/license/activate` | 5 attempts | 5 minutes per IP |
| `/api/license/status` | 30 requests | 1 minute per IP |
| `/api/license/deactivate` | 3 attempts | 10 minutes per IP |
| `/api/license/transfer` | 3 attempts | 10 minutes per IP |

---

## 8. Versioning

- API version is embedded in the token (`version: 1`)
- Breaking changes require a new token version and new endpoint prefix
- The `kid` header field identifies the signing key version
