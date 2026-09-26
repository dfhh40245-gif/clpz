"""Dodo Payments webhook integration (Phase 6).

Status: fulfillment path implemented and tested; checkout stays CLOSED
(owner decision — prices/terms unconfirmed, no sandbox acceptance yet).
Only VERIFIED webhook events ever grant credits, exactly once per provider
event id, through the same atomic ledger helpers as the Gumroad path.
The local CLPZ ledger remains the spend authority; Dodo is the grant
provider (see docs/foundation/DODO_PAYMENTS_MIGRATION.md).

Signature scheme: Standard Webhooks (the scheme Dodo's docs cite) —
  signed content:  "<webhook-id>.<webhook-timestamp>.<raw body>"
  key:            base64-decoded DODO_WEBHOOK_SECRET (raw bytes fallback)
  header:         webhook-signature: "v1,<base64>" (space-separated list OK)
  tolerance:      webhook-timestamp within 300 s of now
Sandbox lifecycle acceptance against real Dodo headers is still required
before checkout opens; the unit vectors below implement the documented
scheme and must be re-confirmed against a live test-mode delivery.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import os
import time

import config
import database as db

log = logging.getLogger(__name__)

PROVIDER = "dodo"
TIMESTAMP_TOLERANCE_SECONDS = 300


def _webhook_secret() -> str:
    return os.getenv("DODO_WEBHOOK_SECRET", "")


def _secret_key() -> bytes | None:
    """Decode the webhook secret (whsec_ base64 or raw). None when unset."""
    secret = _webhook_secret().strip()
    if not secret:
        return None
    if secret.startswith("whsec_"):
        secret = secret[len("whsec_"):]
    try:
        return base64.b64decode(secret, validate=True)
    except (binascii.Error, ValueError):
        return secret.encode("utf-8")


def verify_signature(raw_body: bytes, webhook_id: str | None,
                     timestamp: str | None, signature: str | None,
                     *, now: float | None = None) -> bool:
    """Verify Standard-Webhooks headers against the raw request body.

    Fail-closed: any missing/malformed input, stale timestamp, or bad MAC
    returns False. Without a configured secret, verification passes ONLY in
    debug mode (dev) — never enable that in production.
    """
    key = _secret_key()
    if key is None:
        return bool(config.DEBUG)
    if not raw_body or not webhook_id or not timestamp or not signature:
        return False
    try:
        ts = int(str(timestamp).strip())
    except (TypeError, ValueError):
        return False
    if abs((now if now is not None else time.time()) - ts) > TIMESTAMP_TOLERANCE_SECONDS:
        return False
    signed = f"{webhook_id}.{ts}.".encode("utf-8") + bytes(raw_body)
    expected = base64.b64encode(hmac.new(key, signed, hashlib.sha256).digest()).decode()
    for entry in str(signature).split():
        entry = entry.strip().rstrip(",")
        if entry.startswith("v1,"):
            entry = entry[3:]
        elif "," in entry:
            continue
        if entry and hmac.compare_digest(entry, expected):
            return True
    return False


def _parse_payload(raw_body: bytes) -> dict | None:
    try:
        data = json.loads(raw_body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _normalize(data: dict, event_uid: str = "") -> dict:
    """Flatten envelope/flat Dodo payloads into one working shape.

    Accepts {"type", "data"/"object"} envelopes as well as flat payloads so
    a provider-side field rename fails closed (ignored, never granted).
    """
    etype = str(data.get("type") or data.get("event") or "").strip().lower()
    inner = data.get("data")
    if not isinstance(inner, dict):
        inner = data.get("object")
    if not isinstance(inner, dict):
        inner = data
    external_id = str(
        inner.get("payment_id") or inner.get("subscription_id")
        or inner.get("invoice_id") or inner.get("id") or event_uid or ""
    ).strip()
    product_id = str(
        inner.get("product_id") or inner.get("product_cart")
        or inner.get("plan_id") or ""
    ).strip()
    customer = inner.get("customer")
    if not isinstance(customer, dict):
        customer = data.get("customer") if isinstance(data.get("customer"), dict) else {}
    email = str(customer.get("email") or inner.get("email") or "").strip().lower()
    metadata = inner.get("metadata")
    if not isinstance(metadata, dict):
        metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    try:
        amount = int(inner.get("amount") or inner.get("total_amount") or 0)
    except (TypeError, ValueError):
        amount = 0
    currency = str(inner.get("currency") or "usd").lower()
    return {"type": etype, "external_id": external_id, "product_id": product_id,
            "email": email, "metadata": metadata, "amount_cents": amount,
            "currency": currency}


_PAID_SIGNALS = ("succeed", "succeeded", "completed", "paid", "active",
                 "renewed", "created", "captured")
_REFUND_SIGNALS = ("refund", "chargeback", "dispute")
_CANCEL_SIGNALS = ("cancel", "expire", "on_hold", "paused", "failed")


def _status_for(event_type: str) -> str:
    """Map a normalized event type to paid/refunded/cancelled/ignored.

    Unknown types are IGNORED (recorded, never granted) — the fail-closed
    rule that keeps a provider-side rename from minting credits.
    """
    t = (event_type or "").lower()
    if any(s in t for s in _REFUND_SIGNALS):
        return "refunded"
    if any(s in t for s in _CANCEL_SIGNALS):
        return "cancelled"
    if any(s in t for s in _PAID_SIGNALS):
        return "paid"
    return "ignored"


def _product_allowed(product_id: str) -> bool:
    allowed = os.getenv("DODO_PRODUCT_IDS", "")
    if not allowed:
        return True  # No restriction configured -> accept all products.
    return product_id in {p.strip() for p in allowed.split(",") if p.strip()}


def _resolve_user(normalized: dict) -> str | None:
    """Map a Dodo event to a CLPZ user id.

    Matching order (same ownership rule as the Gumroad path):
    1. metadata.clpz_user_id — server-bound when checkout opens (a
       browser-supplied id/email is never proof on its own).
    2. The customer email address (must match a CLPZ account).
    """
    uid = normalized.get("metadata", {}).get("clpz_user_id")
    if uid and db.get_user_by_id(str(uid)):
        return str(uid)
    email = normalized.get("email") or ""
    if not email:
        return None
    user = db.get_user_by_email(email)
    return user["id"] if user else None


def _credits_for_product(product_id: str) -> int:
    mapping = os.getenv("DODO_PRODUCT_CREDITS", "")
    for entry in mapping.split(","):
        entry = entry.strip()
        if not entry or ":" not in entry:
            continue
        pid, amt = entry.split(":", 1)
        if pid.strip() == product_id and amt.strip().isdigit():
            return int(amt.strip())
    return int(os.getenv("DODO_DEFAULT_CREDITS", "100"))


def process_webhook(data: dict, event_uid: str = "") -> dict:
    """Process a VERIFIED Dodo webhook payload. Idempotent.

    Returns {event, created, payment_id, user_id, credits}. Mirrors the
    Gumroad fulfillment skeleton: record-first idempotency, atomic grant,
    exactly-once reversal, unlinked/blocked/unknown outcomes recorded with
    0 credits so replays never grant retroactively.
    """
    norm = _normalize(data, event_uid)
    event, external_id = norm["type"], norm["external_id"]
    product_id = norm["product_id"]
    if not external_id:
        log.warning("dodo: payload without usable event id (type=%r)", event)
        return {"event": event, "created": False, "payment_id": None,
                "user_id": None, "credits": 0}

    status = _status_for(event)
    if status == "ignored":
        log.info("dodo: ignoring unhandled event %r", event)
        db.record_payment(user_id=None, provider=PROVIDER, external_id=external_id,
                          product_id=product_id, amount_cents=norm["amount_cents"],
                          currency=norm["currency"], status="ignored",
                          raw_json=json.dumps(data), credits_granted=0)
        return {"event": event, "created": False, "payment_id": None,
                "user_id": None, "credits": 0}

    user_id = _resolve_user(norm)
    grant_intended = bool(user_id) and _product_allowed(product_id) and status == "paid"
    intended_amount = _credits_for_product(product_id) if grant_intended else 0
    created, payment_id = db.record_payment(
        user_id=user_id, provider=PROVIDER, external_id=external_id,
        product_id=product_id, amount_cents=norm["amount_cents"],
        currency=norm["currency"], status=status, raw_json=json.dumps(data),
        credits_granted=(None if grant_intended else 0),
    )

    if not created:
        existing = db.get_payment(PROVIDER, external_id)
        if existing and status == "refunded" and existing["status"] != "refunded":
            if existing.get("user_id"):
                try:
                    reversed_now, _bal = db.reverse_payment_credits(
                        PROVIDER, external_id, existing["user_id"],
                        fallback_amount=_credits_for_product(
                            existing.get("product_id") or product_id),
                        reason=f"Dodo refund {external_id}",
                    )
                except ValueError as exc:
                    log.warning("dodo: reversal skipped for %s: %s", external_id, exc)
                    reversed_now = False
                db.update_payment_status(PROVIDER, external_id, "refunded")
                if reversed_now:
                    log.info("dodo: reversed credits for refunded %s", external_id)
            else:
                db.update_payment_status(PROVIDER, external_id, "refunded")
            return {"event": event, "created": False, "payment_id": payment_id,
                    "user_id": existing.get("user_id"), "credits": 0}

        if (existing and status == "paid"
                and existing.get("credits_granted") is None
                and existing.get("user_id")):
            amount = intended_amount or _credits_for_product(
                existing.get("product_id") or product_id)
            fulfilled, _bal = db.fulfill_payment_credits(
                PROVIDER, external_id, existing["user_id"], amount,
                txn_type="purchase", description=f"Dodo purchase {external_id}",
            )
            if fulfilled:
                log.info("dodo: recovered fulfillment for %s (%d credits)",
                         external_id, amount)
            return {"event": event, "created": False, "payment_id": payment_id,
                    "user_id": existing["user_id"], "credits": amount if fulfilled else 0}

        log.info("dodo: duplicate webhook for %s (idempotent no-op)", external_id)
        return {"event": event, "created": False, "payment_id": payment_id,
                "user_id": user_id, "credits": 0}

    if status == "paid":
        if not user_id:
            log.warning("dodo: %s recorded but no CLPZ account matched; no credits granted",
                        external_id)
            return {"event": event, "created": True, "payment_id": payment_id,
                    "user_id": None, "credits": 0}
        if not _product_allowed(product_id):
            log.warning("dodo: %s product %r not allowlisted; no credits granted",
                        external_id, product_id)
            return {"event": event, "created": True, "payment_id": payment_id,
                    "user_id": user_id, "credits": 0}
        _fulfilled, _bal = db.fulfill_payment_credits(
            PROVIDER, external_id, user_id, intended_amount,
            txn_type="purchase", description=f"Dodo purchase {external_id}",
        )
        log.info("dodo: granted %d credits to %s for %s", intended_amount, user_id, external_id)
        return {"event": event, "created": True, "payment_id": payment_id,
                "user_id": user_id, "credits": intended_amount}

    if status == "refunded":
        try:
            reversed_now, _bal = db.reverse_payment_credits(
                PROVIDER, external_id, user_id,
                fallback_amount=intended_amount,
                reason=f"Dodo refund {external_id}",
            )
        except ValueError as exc:
            log.warning("dodo: reversal skipped for %s: %s", external_id, exc)
            reversed_now = False
        if reversed_now:
            log.info("dodo: reversed credits for refunded %s", external_id)
        return {"event": event, "created": True, "payment_id": payment_id,
                "user_id": user_id, "credits": 0}

    return {"event": event, "created": True, "payment_id": payment_id,
            "user_id": user_id, "credits": 0}
