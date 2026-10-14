# CLPZ License Security Threat Model

## Scope

This document identifies threats to the CLPZ licensing system and the countermeasures implemented. The goal is to prevent **casual copying and unauthorized mass sharing**, not to make reverse engineering impossible.

---

## Threat Actors

| Actor | Sophistication | Motivation |
|-------|---------------|------------|
| Casual copier | Low | Share with friends |
| Reseller pirate | Medium | Sell cracked copies |
| Determined reverse engineer | High | Remove licensing entirely |
| Malicious customer | Low-Medium | Get free licenses, abuse transfers |

---

## Threats and Countermeasures

### T1: License Code Guessing / Enumeration

**Threat:** Attacker generates random license codes and tries to activate them.

**Countermeasures:**
- 62 bits of entropy (12 chars from 32-char alphabet)
- Rate limiting: 5 attempts per 5 minutes per IP
- Codes are unique in the database; duplicates rejected
- Failed attempts are logged

**Residual risk:** Negligible at 62 bits with rate limiting.

---

### T2: Token Forgery

**Threat:** Attacker creates a fake activation token without a valid signature.

**Countermeasures:**
- Ed25519 signatures (64 bytes) — computationally infeasible to forge
- Private signing key never leaves the server
- Public key embedded in desktop app for local verification
- Token structure is validated (required fields, types, values)

**Residual risk:** None if the private key remains secret.

---

### T3: Token Copying to Another Device

**Threat:** Attacker copies the signed token to a different computer.

**Countermeasures:**
- Token contains `device_key` claim bound to the activating device's public key
- Desktop verifies that the token's `device_key` matches the current device's public key
- Device private key is DPAPI-protected (tied to Windows user account)
- Copying files alone does not transfer the entitlement

**Residual risk:** Attacker with administrative access on both machines could extract DPAPI keys, but this requires elevated privileges on both machines.

---

### T4: Replay Attacks

**Threat:** Attacker intercepts and replays an activation request.

**Countermeasures:**
- Each token contains a unique `nonce` (16 random bytes)
- Activation is idempotent per (license_code, device_key) pair
- Replay of the same activation request returns the same result
- Webhook processing is idempotent per Dodo event ID

**Residual risk:** None for the activation flow.

---

### T5: Database Tampering

**Threat:** Attacker modifies the local SQLite database to fake a license.

**Countermeasures:**
- The SQLite database is local and does not contain signing keys
- The activation token is verified cryptographically, not just by database lookup
- Even with full database control, the attacker cannot forge a valid token

**Residual risk:** Attacker could delete the database, but this just triggers re-activation.

---

### T6: Man-in-the-Middle (Desktop ↔ Backend)

**Threat:** Attacker intercepts communication between the desktop and backend.

**Countermeasures:**
- Communication is over `127.0.0.1` (loopback only) — no network exposure
- Session cookie is required for all license endpoints
- HTTPS is not needed for loopback (traffic never leaves the machine)

**Residual risk:** None for network MITM. Local process injection is out of scope.

---

### T7: Payment Fraud / Fake Webhooks

**Threat:** Attacker sends fake Dodo webhook events to issue free licenses.

**Countermeasures:**
- Webhook signatures verified using Standard Webhooks scheme (HMAC-SHA256)
- Timestamp tolerance: 300 seconds (prevents replay of old webhooks)
- Signature verification is fail-closed (rejects on any mismatch)
- Existing webhook secret must be configured; without it, all webhooks are rejected in production

**Residual risk:** None if the webhook secret remains secret.

---

### T8: Duplicate License Issuance

**Threat:** Attacker triggers multiple webhook deliveries to get multiple license codes.

**Countermeasures:**
- Idempotency key is the Dodo event ID (enforced at the database level)
- Replayed webhooks return the same result without creating new licenses
- The `record_payment()` pattern (existing) is reused for licenses

**Residual risk:** None.

---

### T9: Device Transfer Abuse

**Threat:** Attacker repeatedly transfers a license to bypass the one-device limit.

**Countermeasures:**
- Transfers require the license code (which only the legitimate owner should have)
- Rate limited: 3 transfer requests per 10 minutes
- Transfer requests are logged
- Admin can review and deny suspicious transfers

**Residual risk:** A determined attacker with the license code could transfer frequently, but this requires possessing the code.

---

### T10: Refund/Chargeback After Activation

**Threat:** Customer purchases, activates, then requests a refund.

**Countermeasures:**
- Refund webhooks mark the license as `revoked` in the database
- The desktop checks license status on the next online validation
- Offline tokens continue to work until the next online check (documented trade-off)
- The license is not re-activatable after revocation

**Residual risk:** The offline copy continues to work until the next online check. This is an unavoidable trade-off for permanent offline access.

---

### T11: Source Code Leakage

**Threat:** Customer extracts the embedded public key or other secrets from the desktop app.

**Countermeasures:**
- Only the public key is embedded (safe to expose)
- No private keys, API secrets, or credentials are embedded
- The public key alone cannot forge tokens
- PyInstaller compilation raises the bar for casual inspection

**Residual risk:** A determined reverse engineer can extract the public key, but it is not secret.

---

### T12: Clock Manipulation

**Threat:** Attacker changes system time to exploit timestamp checks.

**Countermeasures:**
- Activation tokens do not expire (no `exp` claim)
- Webhook timestamp tolerance is checked server-side (attacker controls their own clock, not the server's)
- The `issued_at` claim is informational only

**Residual risk:** None.

---

## Data Protection

| Data | Storage | Protection |
|------|---------|------------|
| License signing private key | Server environment variable | Never committed, never transmitted |
| License verification public key | Embedded in desktop app | Not secret |
| Device private key | Local file (DPAPI-encrypted) | Tied to Windows user account |
| Device public key | Server database + token | Not secret |
| License codes | Server database | Unique, indexed |
| Payment data | Server database | Existing protections |

---

## Logging and Monitoring

- All activation attempts (success and failure) are logged with timestamp and IP
- Failed activation attempts trigger rate limiting
- License issuance is logged with payment reference
- Revocations are logged with reason
- No license codes or tokens are logged in plain text

---

## Out of Scope

The following are explicitly out of scope:

1. **Kernel-level anti-debugging** — too invasive, risks breaking legitimate use
2. **Online-only licensing** — contradicts the permanent offline requirement
3. **Hardware fingerprinting** — too fragile, breaks on legitimate hardware changes
4. **Covert tracking** — unethical and violates user trust
5. **Destructive anti-piracy** — risks destroying customer data

---

## Summary

The licensing system is designed to prevent **casual copying** (the most common threat) while maintaining a good user experience for legitimate customers. It is **not** designed to stop a determined reverse engineer with full access to both the client and server — no practical system can achieve that while maintaining offline operation.

The key security properties are:
- Payment verification is cryptographic and server-side
- License codes are unguessable and rate-limited
- Tokens are unforgeable and device-bound
- Offline operation is preserved after activation
- The system fails closed on any ambiguity
