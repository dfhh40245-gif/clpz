"""CLPZ licensing core — business logic for license issuance, activation,
device binding, and signed activation tokens.

Implements the contract in docs/licensing-contract.md:
- Ed25519-signed, non-expiring activation tokens
- Device binding via Ed25519 key pairs
- License codes with 62 bits of entropy
- Idempotent license issuance from verified Dodo payment webhooks
"""
from __future__ import annotations

import base64
import json
import logging
import secrets
import time
import uuid
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives import serialization

import config
import database as db

log = logging.getLogger(__name__)

PRODUCT_ID = "clpz-desktop"
TOKEN_VERSION = 1
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_PREFIX = "CLPZ-"
CODE_LENGTH = 12
KEY_ID = "clpz-license-v1"

CODE_CHUNKS = 4
CODE_CHUNK_SIZE = 3


class LicenseError(Exception):
    """Base for licensing errors with UI-safe messages."""

    def __init__(self, code: str, message: str, *, status_code: int = 400):
        self.error_code = code
        self.user_message = message
        self.status_code = status_code
        super().__init__(message)


class InvalidCode(LicenseError):
    def __init__(self, message="Invalid license code format. Check and try again."):
        super().__init__("INVALID_CODE", message, status_code=400)


class CodeNotFound(LicenseError):
    def __init__(self, message="License code not found. Check and try again."):
        super().__init__("CODE_NOT_FOUND", message, status_code=404)


class AlreadyActivated(LicenseError):
    def __init__(self, message="This license is already activated on another computer. Contact support to transfer it."):
        super().__init__("ALREADY_ACTIVATED", message, status_code=409)


class LicenseRevoked(LicenseError):
    def __init__(self, message="This license has been revoked. Contact support."):
        super().__init__("LICENSE_REVOKED", message, status_code=410)


class RateLimited(LicenseError):
    def __init__(self, message="Too many attempts. Please wait and try again."):
        super().__init__("RATE_LIMITED", message, status_code=429)


class ServerError(LicenseError):
    def __init__(self, message="Activation service unavailable. Please try again later."):
        super().__init__("SERVER_ERROR", message, status_code=503)


class TransferDenied(LicenseError):
    def __init__(self, message="Device transfer denied. Contact support."):
        super().__init__("TRANSFER_DENIED", message, status_code=403)


def _signing_key() -> Ed25519PrivateKey:
    """Get the Ed25519 signing key from environment or generate a dev key."""
    key_b64 = config.LICENSE_SIGNING_KEY
    if key_b64:
        try:
            key_bytes = base64.b64decode(key_b64)
            return Ed25519PrivateKey.from_private_bytes(key_bytes)
        except Exception:
            log.error("CLPZ_LICENSE_SIGNING_KEY is configured but invalid — generating ephemeral key")
    if not config.DEBUG:
        raise ServerError("Licensing is not configured.")
    ephemeral = Ed25519PrivateKey.generate()
    log.warning("licensing: using ephemeral dev signing key — NOT FOR PRODUCTION")
    return ephemeral


def _public_key_b64() -> str:
    """Get the Ed25519 public key (base64) for embedding in the desktop app."""
    key_b64 = config.LICENSE_PUBLIC_KEY
    if key_b64:
        try:
            key_bytes = base64.b64decode(key_b64)
            pub = Ed25519PublicKey.from_public_bytes(key_bytes)
            raw = pub.public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw,
            )
            return base64.b64encode(raw).decode("ascii")
        except Exception:
            log.error("CLPZ_PUBLIC_KEY is configured but invalid")
    if not config.DEBUG:
        raise ServerError("Licensing is not configured.")
    ephemeral = _signing_key()
    raw = ephemeral.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(raw).decode("ascii")


def generate_license_code() -> str:
    """Generate a cryptographically secure license code.

    Format: CLPZ-XXXX-XXXX-XXXX (12 chars from unambiguous alphabet).
    """
    chars = [secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH)]
    code = CODE_PREFIX + "-".join(
        "".join(chars[i:i + CODE_CHUNK_SIZE])
        for i in range(0, CODE_LENGTH, CODE_CHUNK_SIZE)
    )
    return code


def _normalize_code(code: str) -> str:
    """Normalize a license code for comparison (uppercase, strip spaces/dashes)."""
    return code.strip().upper().replace(" ", "").replace("-", "")


def _validate_code_format(code: str) -> bool:
    """Check that a license code has the correct format."""
    normalized = _normalize_code(code)
    prefix = CODE_PREFIX.replace("-", "")
    if not normalized.startswith(prefix):
        return False
    chars = normalized[len(prefix):]
    if len(chars) != CODE_LENGTH:
        return False
    return all(c in CODE_ALPHABET for c in chars)


def create_license(*, payment_provider: str = "dodo",
                   payment_external_id: str = "",
                   payment_amount_cents: int = 0,
                   payment_currency: str = "usd",
                   product_id: str = PRODUCT_ID) -> dict:
    """Create a new license record and return it with the license code.

    Called after a verified payment webhook. Idempotent per payment_external_id.
    """
    existing = db.get_license_by_payment(payment_provider, payment_external_id)
    if existing:
        return existing

    license_id = "lic_" + uuid.uuid4().hex[:16]
    code = generate_license_code()

    try:
        db.create_license_record(
            license_id=license_id,
            product_id=product_id,
            payment_provider=payment_provider,
            payment_external_id=payment_external_id,
            payment_amount_cents=payment_amount_cents,
            payment_currency=payment_currency,
            license_code=code,
        )
    except Exception as exc:
        if "UNIQUE" in str(exc).upper():
            return create_license(
                payment_provider=payment_provider,
                payment_external_id=payment_external_id,
                payment_amount_cents=payment_amount_cents,
                payment_currency=payment_currency,
                product_id=product_id,
            )
        raise ServerError() from exc

    db.log_license_event(license_id, "issued", details={"provider": payment_provider})
    log.info("licensing: issued license %s (provider=%s, payment=%s)",
             license_id, payment_provider, payment_external_id)

    return db.get_license(license_id)


def get_license_by_code(code: str) -> dict | None:
    """Look up a license by its code (case-insensitive, dash-insensitive)."""
    normalized = _normalize_code(code)
    return db.get_license_by_code(normalized)


def activate_license(license_code: str, device_public_key_b64: str,
                     *, now: float | None = None) -> dict:
    """Activate a license on a device.

    Verifies the license code, checks it is not already bound to a different
    device, and issues a signed activation token.
    """
    if not _validate_code_format(license_code):
        raise InvalidCode()

    license_record = get_license_by_code(license_code)
    if not license_record:
        raise CodeNotFound()

    status = license_record["status"]
    if status == "revoked":
        raise LicenseRevoked()
    if status == "active":
        existing_key = license_record.get("device_public_key")
        if existing_key and existing_key != device_public_key_b64:
            raise AlreadyActivated()

    device_key_bytes = base64.b64decode(device_public_key_b64)
    if len(device_key_bytes) != 32:
        raise InvalidCode("Invalid device key.")

    token = _issue_token(license_record["id"], device_public_key_b64, now=now)

    db.bind_license_device(license_record["id"], device_public_key_b64, now=now)
    db.log_license_event(
        license_record["id"], "activated",
        device_public_key=device_public_key_b64,
    )

    log.info("licensing: activated license %s", license_record["id"])

    return {
        "status": "active",
        "license_id": license_record["id"],
        "activation_token": token,
        "product": PRODUCT_ID,
        "activated_at": license_record.get("activated_at") or int(now or time.time()),
    }


def _issue_token(license_id: str, device_public_key_b64: str, *,
                 now: float | None = None) -> str:
    """Create a signed activation token (JWS compact serialization)."""
    ts = int(now or time.time())

    header = {"alg": "EdDSA", "typ": "CLPZ-License", "kid": KEY_ID}
    payload = {
        "version": TOKEN_VERSION,
        "license_id": license_id,
        "product": PRODUCT_ID,
        "device_key": device_public_key_b64,
        "issued_at": ts,
        "nonce": base64.b64encode(secrets.token_bytes(16)).decode("ascii"),
    }

    header_b64 = base64.urlsafe_b64encode(json.dumps(header, separators=(",", ":")).encode()).rstrip(b"=").decode()
    payload_b64 = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).rstrip(b"=").decode()

    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    private_key = _signing_key()
    signature = private_key.sign(signing_input)
    signature_b64 = base64.urlsafe_b64encode(signature).rstrip(b"=").decode()

    return f"{header_b64}.{payload_b64}.{signature_b64}"


def verify_token(token: str, expected_device_key_b64: str | None = None) -> dict:
    """Verify an activation token and return its payload.

    Raises LicenseError if the token is invalid or the device key does not match.
    """
    parts = token.split(".")
    if len(parts) != 3:
        raise InvalidCode("Invalid token format.")

    header_b64, payload_b64, signature_b64 = parts

    try:
        header = json.loads(base64.urlsafe_b64decode(header_b64 + "=="))
    except Exception as exc:
        raise InvalidCode("Invalid token header.") from exc

    if header.get("alg") != "EdDSA" or header.get("typ") != "CLPZ-License":
        raise InvalidCode("Invalid token type.")

    try:
        public_key = _signing_key().public_key()
        signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
        signature = base64.urlsafe_b64decode(signature_b64 + "==")
        public_key.verify(signature, signing_input)
    except Exception as exc:
        raise InvalidCode("Token signature verification failed.") from exc

    try:
        payload = json.loads(base64.urlsafe_b64decode(payload_b64 + "=="))
    except Exception as exc:
        raise InvalidCode("Invalid token payload.") from exc

    for field in ("version", "license_id", "product", "device_key", "issued_at", "nonce"):
        if field not in payload:
            raise InvalidCode(f"Token missing field: {field}")

    if payload["version"] != TOKEN_VERSION:
        raise InvalidCode("Unsupported token version.")
    if payload["product"] != PRODUCT_ID:
        raise InvalidCode("Wrong product.")

    if expected_device_key_b64 is not None:
        if payload["device_key"] != expected_device_key_b64:
            raise InvalidCode("Token is bound to a different device.")

    return payload


def get_license_status(license_id: str) -> dict:
    """Get the current status of a license."""
    record = db.get_license(license_id)
    if not record:
        raise CodeNotFound()

    return {
        "status": record["status"],
        "license_id": record["id"],
        "product": PRODUCT_ID,
        "activated_at": record.get("activated_at"),
        "offline_valid": record["status"] == "active",
    }


def deactivate_license(license_code: str) -> dict:
    """Deactivate a license from the current device."""
    license_record = get_license_by_code(license_code)
    if not license_record:
        raise CodeNotFound()
    if license_record["status"] != "active":
        raise LicenseError("NOT_ACTIVATED", "License is not currently active.", status_code=400)

    db.unbind_license_device(license_record["id"])
    db.log_license_event(license_record["id"], "deactivated")

    return {"status": "deactivated", "message": "License deactivated. You can now activate on another computer."}


def request_transfer(license_code: str, reason: str = "") -> dict:
    """Request a device transfer. Admin-approve flow."""
    license_record = get_license_by_code(license_code)
    if not license_record:
        raise CodeNotFound()
    if license_record["status"] != "active":
        raise LicenseError("NOT_ACTIVE", "License is not currently active.", status_code=400)

    if config.LPZ_TRANSFER_AUTO_APPROVE:
        db.unbind_license_device(license_record["id"])
        db.log_license_event(license_record["id"], "transfer_approved", details={"reason": reason})
        return {"status": "transfer_approved", "message": "Device transfer approved. You can now activate on the new computer."}

    db.log_license_event(license_record["id"], "transfer_requested", details={"reason": reason})
    raise TransferDenied("Transfer requested. Awaiting admin approval.")


def revoke_license(license_id: str, *, reason: str = "") -> None:
    """Revoke a license (e.g., after refund/chargeback)."""
    db.update_license_status(license_id, "revoked")
    db.log_license_event(license_id, "revoked", details={"reason": reason})
    log.warning("licensing: revoked license %s (reason=%s)", license_id, reason)
