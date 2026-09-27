"""Canonical (Supabase-backed) account/credit authority for the desktop.

Single spend authority lives in Supabase; the website server (service role)
is the only writer. This module is the desktop backend's authenticated
client to the website's trusted desktop APIs:

  GET  /api/desktop/account                  canonical profile + credits
  POST /api/desktop/credits/consume          atomic idempotent job charge
  POST /api/desktop/credits/refund           idempotent reversal
  GET  /api/desktop/credits/transactions     own ledger history
  DELETE /api/desktop/device                 revoke this device token

Authentication: the device token minted at desktop-login redeem, stored
DPAPI-encrypted for the Windows account (separate file from the cloud
token). Presented as `Authorization: Bearer`. No Supabase tokens, no
service keys, no secrets ever leave the server side.

Failure contract: every failure raises AuthorityError subclasses with
UI-safe messages. Callers map NotLinked/Unauthorized -> 401, Insufficient
-> 402, Conflict -> 409, Unavailable -> 503. There is NO silent fallback
to any local balance: without a linked token in production, spending is
refused loudly.
"""
from __future__ import annotations

import re
from pathlib import Path

import requests

import config
import desktop_handoff

_TIMEOUT_SECONDS = 10
_STORE_NAME = "desktop-device.dat"
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s]{2,63}$")


class AuthorityError(RuntimeError):
    """Base for canonical-authority failures (UI-safe messages)."""


class NotLinked(AuthorityError):
    """No device token on this machine (login via Continue in browser)."""


class Unauthorized(AuthorityError):
    """Token rejected/expired/revoked (re-link required)."""


class Insufficient(AuthorityError):
    """Canonical balance too low (includes current balance when known)."""

    def __init__(self, message: str, balance: int | None = None):
        super().__init__(message)
        self.balance = balance


class Conflict(AuthorityError):
    """Idempotency key reused with different terms (never misapplied)."""


class Unavailable(AuthorityError):
    """Website unreachable or answered unusably (retryable)."""


def _store_path() -> Path:
    return config.DATA_DIR / _STORE_NAME


def store_token(token: str) -> None:
    """Persist a device token (DPAPI, current Windows account only)."""
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        raise Unauthorized("Invalid device credential.")
    from cloud_identity import _dpapi
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_suffix(".tmp")
    staged.write_bytes(_dpapi(token.encode("ascii"), protect=True))
    import os as _os
    _os.replace(staged, path)


def load_token() -> str | None:
    """Return the stored device token, or None when this machine is unlinked."""
    from cloud_identity import _dpapi
    path = _store_path()
    if not path.exists():
        return None
    try:
        token = _dpapi(path.read_bytes(), protect=False).decode("ascii")
    except Exception:
        return None
    return token if _TOKEN_RE.match(token) else None


def clear_token() -> None:
    """Drop the local device credential (logout/unlink). Never raises."""
    try:
        _store_path().unlink(missing_ok=True)
    except Exception:
        pass


def _call(method: str, path: str, token: str, body: dict | None = None,
          params: dict | None = None) -> dict:
    origin = desktop_handoff.site_origin()
    try:
        response = requests.request(
            method, origin + path,
            headers={"Authorization": "Bearer " + token},
            json=body, params=params, timeout=_TIMEOUT_SECONDS,
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        raise Unavailable(
            "The CLPZ account service could not be reached. Check your connection and retry."
        ) from exc
    if response.status_code == 401:
        raise Unauthorized("Desktop sign-in expired or was revoked; sign in again.")
    if response.status_code == 402:
        balance = None
        try:
            balance = response.json().get("balance")
        except ValueError:
            pass
        raise Insufficient("Not enough credits.", balance=balance)
    if response.status_code == 409:
        raise Conflict("Duplicate request refused.")
    if response.status_code != 200:
        raise Unavailable("The CLPZ account service is unavailable right now. Please retry.")
    try:
        payload = response.json()
    except ValueError as exc:
        raise Unavailable("The CLPZ account service answered unusably. Please retry.") from exc
    if not isinstance(payload, dict):
        raise Unavailable("The CLPZ account service answered unusably. Please retry.")
    return payload


def _require_token() -> str:
    token = load_token()
    if not token:
        raise NotLinked("Sign in to CLPZ to continue.")
    return token


def account() -> dict:
    """Canonical profile: {email, display_name, credits, subscription, entitlements}."""
    payload = _call("GET", "/api/desktop/account", _require_token())
    email = payload.get("email")
    if not isinstance(email, str) or not _EMAIL_RE.match(email.strip().lower()):
        raise Unavailable("The CLPZ account service answered unusably. Please retry.")
    credits = payload.get("credits")
    if not isinstance(credits, int) or credits < 0:
        raise Unavailable("The CLPZ account service answered unusably. Please retry.")
    name = payload.get("display_name") or ""
    if not isinstance(name, str) or not name.strip():
        name = email.split("@")[0]
    return {
        "email": email.strip().lower(),
        "display_name": name.strip()[:64],
        "credits": credits,
        "subscription": payload.get("subscription"),
        "entitlements": payload.get("entitlements") or [],
    }


def balance() -> int:
    return int(account()["credits"])


def consume(amount: int, idempotency_key: str, reason: str = "") -> int:
    """Atomically charge the canonical balance. Returns the new balance."""
    payload = _call("POST", "/api/desktop/credits/consume", _require_token(), {
        "idempotency_key": idempotency_key, "amount": amount, "reason": reason,
    })
    new_balance = payload.get("balance")
    if not isinstance(new_balance, int):
        raise Unavailable("The CLPZ account service answered unusably. Please retry.")
    return new_balance


def refund(amount: int, idempotency_key: str, reason: str = "",
           reference: str = "") -> int:
    """Idempotent canonical reversal. Returns the new balance.

    ``reference`` links the reversal to the voided debit (normally the job
    id the original spend carried): a later replay of the voided charge key
    re-charges instead of running free (mirrors the local ledger, where a
    refund deletes the replay cache).
    """
    payload = _call("POST", "/api/desktop/credits/refund", _require_token(), {
        "idempotency_key": idempotency_key, "amount": amount, "reason": reason,
        "reference": reference,
    })
    new_balance = payload.get("balance")
    if not isinstance(new_balance, int):
        raise Unavailable("The CLPZ account service answered unusably. Please retry.")
    return new_balance


def transactions(limit: int = 50) -> list:
    payload = _call("GET", "/api/desktop/credits/transactions", _require_token(),
                    params={"limit": str(limit)})
    txns = payload.get("transactions")
    return txns if isinstance(txns, list) else []


def was_charged(idempotency_key: str) -> str | None:
    """Reference of the canonical spend for this key, or None.

    Returns the spend's job reference (normally the job id the desktop
    passed as reason) when committed, else None. Callers refund ONLY on a
    reference match with their own job: a prior spend under a reused key
    (conflict path) or a probe failure must never trigger a refund —
    healing happens via idempotent retry instead.
    """
    if not idempotency_key:
        return None
    try:
        payload = _call("GET", "/api/desktop/credits/charged", _require_token(),
                        params={"key": idempotency_key})
    except AuthorityError:
        return None
    ref = payload.get("reference")
    return ref if isinstance(ref, str) and ref else None


def revoke_and_clear() -> None:
    """Revoke server-side (best-effort) and always drop the local copy."""
    token = load_token()
    if token:
        try:
            _call("DELETE", "/api/desktop/device", token)
        except AuthorityError:
            pass
    clear_token()


def is_linked() -> bool:
    """Whether this machine holds a device credential (no network)."""
    return load_token() is not None


# Re-export for callers that probe liveness without importing requests.
__all__ = [
    "AuthorityError", "NotLinked", "Unauthorized", "Insufficient",
    "Conflict", "Unavailable", "store_token", "load_token", "clear_token",
    "account", "balance", "consume", "refund", "transactions",
    "was_charged", "revoke_and_clear", "is_linked",
]
