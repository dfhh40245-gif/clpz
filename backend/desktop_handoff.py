"""Logged-out desktop login via the production website (auth-handoff fix).

Flow:
  logged-out desktop → POST /api/auth/device-link → server-minted opaque
  pending ``state`` (no user, 10-min TTL) → system browser opens
  ``<site>/account?desktop_link=<state>`` → user authenticates on the website
  and approves that state → desktop polls POST /api/auth/device-link/poll
  → local backend asks the WEBSITE (server-to-server, TLS, hardcoded host)
  to burn-and-confirm the approval → local account found-or-created by the
  website-confirmed email → local session cookie set.

Security properties:
  - The state identifies a pending attempt ONLY; presenting it learns nothing
    and grants nothing without the website's one-time approval burn.
  - No tokens, secrets, or credentials ever appear in the browser URL.
  - Approval is single-use: the first redeem burns it; replays fail.
  - The website response is strictly validated (issuer == configured origin,
    well-formed email); anything else is treated as "not approved".
  - Website outages are reported as unavailable (retryable), never as login.
"""
from __future__ import annotations

import os
import re
import time
from urllib.parse import urlparse

import requests

DEFAULT_SITE = "https://clpzit.vercel.app"
REDEEM_PATH = "/api/desktop-login/redeem"
TIMEOUT_SECONDS = 10

_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s]{2,63}$")


class DesktopHandoffError(RuntimeError):
    """Base for handoff failures with UI-safe messages."""


class HandoffNotApproved(DesktopHandoffError):
    """The website has not approved this state (or it is invalid/expired/used)."""


class HandoffUnavailable(DesktopHandoffError):
    """The website could not be reached or answered unusably (retryable)."""


def site_origin() -> str:
    """Configured website origin. https only (http allowed for loopback dev).

    Mirrors cloud_identity's rule: no embedded credentials, path, query, or
    fragment — a bare origin, so a crafted value cannot redirect the redeem
    call or leak the state.
    """
    configured = (os.getenv("CLPZ_ACCOUNT_URL", "") or "").strip() or DEFAULT_SITE
    configured = configured.rstrip("/")
    parsed = urlparse(configured)
    if (not parsed.netloc or parsed.username or parsed.password or parsed.path or
            parsed.query or parsed.fragment or parsed.scheme not in ("https", "http") or
            (parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1"))):
        raise HandoffUnavailable("Sign-in website is not configured.")
    return configured


def redeem_with_website(state: str, *, now: float | None = None) -> tuple[str, str]:
    """Burn-and-confirm a website approval. Returns (email, device_token).

    The device token authenticates this machine to the trusted desktop APIs
    (DPAPI-stored, never logged, never in URLs). Raises HandoffNotApproved
    when the website reports the state pending, invalid, expired, or already
    used. Raises HandoffUnavailable on transport problems or malformed
    website answers. ``now`` is test-only plumbing.
    """
    _ = now  # reserved for deterministic tests of future TTL logic
    origin = site_origin()
    try:
        response = requests.post(
            origin + REDEEM_PATH,
            json={"state": state},
            timeout=TIMEOUT_SECONDS,
            allow_redirects=False,
        )
    except requests.RequestException as exc:
        raise HandoffUnavailable(
            "The CLPZ website could not be reached. Check your connection and retry."
        ) from exc
    if response.status_code == 401:
        raise HandoffNotApproved("This sign-in link is invalid or has expired.")
    if response.status_code != 200:
        raise HandoffUnavailable(
            "The CLPZ website is unavailable right now. Please retry.")
    try:
        body = response.json()
    except ValueError as exc:
        raise HandoffUnavailable(
            "The CLPZ website answered unusably. Please retry.") from exc
    if (not isinstance(body, dict) or body.get("issuer") != origin):
        raise HandoffUnavailable(
            "The CLPZ website answer failed validation. Please retry.")
    email = body.get("email")
    if (not isinstance(email, str) or len(email) > 254
            or not _EMAIL_RE.match(email.strip().lower())):
        raise HandoffUnavailable(
            "The CLPZ website answer failed validation. Please retry.")
    token = body.get("device_token")
    if (not isinstance(token, str) or not _TOKEN_RE.match(token)):
        raise HandoffUnavailable(
            "The CLPZ website answer failed validation. Please retry.")
    return email.strip().lower(), token


def find_or_create_local_user(email: str) -> dict:
    """Map a website-confirmed email to a local account (create if absent).

    Created accounts get a random unusable password hash — they can only be
    entered via a website handoff (or a later password reset), never by
    guessing. Local import is late to keep module import light for tests.
    """
    import secrets as _secrets
    import auth as auth_mod
    import database as db_mod

    email = email.strip().lower()
    existing = db_mod.get_user_by_email(email)
    if existing:
        return existing
    pwd_hash, salt = auth_mod._hash_password(_secrets.token_hex(32))
    name = email.split("@")[0]
    return db_mod.create_user(_secrets.token_hex(8), email, pwd_hash, salt,
                              display_name=name)
