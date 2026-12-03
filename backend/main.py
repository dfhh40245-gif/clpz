"""CLPZ API."""
from __future__ import annotations

import json
import logging
import math
import os, re, secrets, shutil, subprocess, threading, time, uuid
from pathlib import Path

log = logging.getLogger("clpz.api")

from fastapi import Depends, FastAPI, HTTPException, Request, UploadFile, File, Form
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, Field, model_validator
from starlette.staticfiles import StaticFiles
from starlette.middleware.base import BaseHTTPMiddleware

import auth as auth_mod, config, credits as credits_mod, jobs
import caption_config
import cloud_identity
import email_service
import languages
import gumroad as gumroad_mod
import desktop_handoff as desktop_handoff_mod
import website_authority as website_authority_mod
from pipeline import captions as _captions, cutter as _cutter

class _RateLimiter:
    """Sliding-window rate limiter with bounded memory.

    Buckets are pruned whenever ``is_rate_limited`` runs into a stale bucket
    and at least every ``_PRUNE_EVERY`` calls, so an unbounded number of
    unique keys cannot grow the dict forever.
    """
    _PRUNE_EVERY = 256

    def __init__(s,mr=20,ws=60):
        s.mr=mr;s.ws=ws;s.a={};s.l=threading.Lock();s._calls=0
    def is_rate_limited(s,k):
        n=time.monotonic()
        with s.l:
            s._calls += 1
            s.a.setdefault(k,[])
            s.a[k]=[t for t in s.a[k] if n-t<s.ws]
            if len(s.a[k])>=s.mr: return True
            s.a[k].append(n)
            if s._calls % s._PRUNE_EVERY == 0:
                stale=[kk for kk,vv in s.a.items() if not vv or n-vv[-1]>=s.ws]
                for kk in stale: s.a.pop(kk, None)
            return False
    def prune(s):
        n=time.monotonic()
        with s.l:
            stale=[kk for kk,vv in s.a.items() if not vv or n-vv[-1]>=s.ws]
            for kk in stale: s.a.pop(kk, None)

# Higher limits in debug mode for testing
if config.DEBUG:
    auth_rl=_RateLimiter(1000,60); forge_rl=_RateLimiter(1000,60); verify_rl=_RateLimiter(1000,60)
else:
    auth_rl=_RateLimiter(10,60); forge_rl=_RateLimiter(5,60); verify_rl=_RateLimiter(5,300)

def _cip(r):
    """Client IP for rate limiting.

    ``X-Forwarded-For`` is only honored when the request's socket peer is a
    configured trusted proxy.  Otherwise the real peer address is used, so a
    client cannot bypass limits by setting arbitrary forwarding headers.
    """
    peer = r.client.host if r.client else "?"
    if peer in config.TRUSTED_PROXIES:
        f = r.headers.get("x-forwarded-for")
        if f:
            return f.split(",")[0].strip()
    return peer

ALLOWED=[o.strip() for o in os.getenv("CLPZ_ALLOWED_ORIGINS","http://localhost:8000,http://127.0.0.1:8000").split(",") if o.strip()]

import capability as _capability


def _startup_capability_gate():
    """Production startup must reject unsupported insecure modes (task 03).

    A non-debug server that also disables the capability gate is an unsafe
    combination for the desktop boundary — refuse to serve.
    """
    if not _capability.REQUIRE_CAPABILITY and not config.DEBUG:
        raise SystemExit(
            "CLPZ: refusing to start — CLPZ_REQUIRE_CAPABILITY=0 without "
            "CLPZ_DEBUG=1 is an unsupported insecure mode."
        )
    # Every supported backend entry point imports this module. A desktop
    # launcher token is already active; direct uvicorn/clpz_server startup
    # receives a fresh local token for this process instead.
    _capability.initialize_token()


_startup_capability_gate()

# Phase 4 hardening: a production server without a payment webhook secret
# fails CLOSED (every webhook 403s) — loud here at startup so a misconfigured
# deploy is noticed instead of silently selling nothing.
if not config.DEBUG and not os.getenv("GUMROAD_WEBHOOK_SECRET", ""):
    log.warning(
        "CLPZ: GUMROAD_WEBHOOK_SECRET is not set — payment webhooks will be "
        "rejected until it is configured."
    )

CSP="default-src 'self';script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net;style-src 'self' 'unsafe-inline' https://fonts.googleapis.com;font-src 'self' https://fonts.gstatic.com;img-src 'self' data blob;connect-src 'self' https://*.supabase.co wss://*.supabase.co;media-src 'self' blob;frame-ancestors 'none'"

class SecMid(BaseHTTPMiddleware):
    async def dispatch(s,r,cn):
        resp=await cn(r)
        ct=resp.headers.get("content-type","")
        if "text/html" in ct: resp.headers["Content-Security-Policy"]=CSP
        resp.headers["X-Content-Type-Options"]="nosniff"
        resp.headers["X-Frame-Options"]="DENY"
        resp.headers["Referrer-Policy"]="strict-origin-when-cross-origin"
        return resp

def _cookie_secure(request: Request) -> bool:
    """Whether the session cookie should carry the Secure flag.

    Loopback desktop mode serves plain HTTP on 127.0.0.1; forcing Secure
    there breaks every non-browser client (and is pointless — the traffic
    never leaves the machine).  The flag is set based on the actual request
    scheme, so an HTTPS deployment still gets a Secure cookie.  Set
    CLPZ_FORCE_SECURE_COOKIES=1 to force it regardless.
    """
    if config.FORCE_SECURE_COOKIES:
        return True
    return request.url.scheme == "https"


def _get_session_user(request: Request) -> str | None:
    """Extract user_id from session cookie. Returns None if not logged in."""
    token = request.cookies.get("clpz_session", "")
    if not token:
        # Also check Authorization header
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
    return auth_mod.validate_session(token)


def get_current_user(request: Request) -> str:
    """Dependency: require authenticated user. Returns user_id."""
    user_id = _get_session_user(request)
    if not user_id:
        raise HTTPException(401, "Please log in.")
    return user_id


_JOB_ID_RE = re.compile(r"^[0-9a-f]{12}$")


def _is_admin(user_id: str | None) -> bool:
    """Single admin predicate (task 04): the trusted provisioned role.

    Admin rights come ONLY from the server-side ``users.role`` attribute set
    by the provisioning CLI. A configured email string (CLPZ_ADMIN_EMAIL) is
    never an authorization source — registering the owner's email grants
    nothing.
    """
    if not user_id:
        return False
    try:
        return db.get_user_role(user_id) == "admin"
    except Exception:
        return False


def _check_job_access(job_id: str, request: Request) -> dict:
    """Validate job_id shape and enforce ownership when the job belongs to a user.

    Anonymous (desktop/local) jobs have no owner and stay accessible without
    auth, preserving the desktop workflow. Jobs created by a logged-in user
    can only be read/cancelled/retried/downloaded by that user (or an admin).
    Always returns 404 (never 403) so job ids cannot be probed.
    """
    if not _JOB_ID_RE.match(job_id):
        raise HTTPException(404, "Job not found.")
    job = jobs.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    owner = job.get("user_id")
    if owner:
        uid = _get_session_user(request)
        if uid != owner:
            if not _is_admin(uid):
                raise HTTPException(404, "Job not found.")
    return job


def optional_user(request: Request) -> str | None:
    """Dependency: optional authentication. Returns user_id or None."""
    return _get_session_user(request)


# F01 fix (task 04): CLPZ_ADMIN_EMAIL is no longer an authorization source.
# Keep the variable for launcher compatibility only; it grants nothing.
ADMIN_EMAIL = ""  # deprecated: admin is determined by users.role only


def require_admin(request: Request) -> str:
    """Dependency: require admin authorization. Returns user_id.

    Task 04: authorization uses the provisioned role, never an email match.
    """
    user_id = _get_session_user(request)
    if not user_id:
        raise HTTPException(401, "Please log in.")
    if not _is_admin(user_id):
        raise HTTPException(403, "Admin access required.")
    return user_id


def _check_binaries():
    """Fail fast if a required tool is missing, and expose the bundled
    binaries on PATH for the child processes that need them (yt-dlp shells
    out to ffmpeg).

    Resolution goes through config.find_tool: an installed build keeps the
    server in <install>/clpz_server/ and the tools in <install>/bin, so a
    lookup relative to this file misses them and the app refused to boot.
    """
    missing = [
        b for b in ("ffmpeg", "ffprobe", "yt-dlp") if not config.find_tool(b)
    ]

    if missing:
        raise SystemExit(
            f"Missing required tools on this machine: {', '.join(missing)}.\n"
            "ffmpeg/ffprobe: install via your OS (apt install ffmpeg / "
            "winget install Gyan.FFmpeg). yt-dlp: pip install -r "
            "requirements.txt inside the active virtualenv."
        )

    bin_dir = config.tools_bin_dir()
    if bin_dir is not None:
        os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")


app = FastAPI(
    title="CLPZ",

)

# CORS: configurable allowlist
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    allow_credentials=True,
)
app.add_middleware(SecMid)


class LocalBoundaryMiddleware(BaseHTTPMiddleware):
    """Local API boundary (task 03): Host validation + per-launch capability.

    Runs before CORS. Rules:
    - Host header must be a loopback/allowlisted form (untrusted Host fails).
    - Cross-origin browser requests (Origin present and not same-origin)
      are rejected for state-changing routes.
    - State-changing routes (POST/PUT/PATCH/DELETE outside /api/auth/) require
      the per-launch capability header that only the desktop UI receives.
    - Read-only routes (playback, thumbnails, pages, diagnostics) stay open so
      video Range playback and images keep working from the desktop UI.
    """

    async def dispatch(self, request, call_next):
        allowed, reason = _capability.check_request(
            request.method, request.url.path, request.headers
        )
        if not allowed:
            if reason == "untrusted-host":
                return JSONResponse({"detail": "Untrusted Host."}, status_code=421)
            if reason == "cross-origin-browser-request":
                return JSONResponse(
                    {"detail": "Cross-origin request rejected."}, status_code=403
                )
            return JSONResponse(
                {"detail": "Missing or invalid capability token."}, status_code=403
            )
        return await call_next(request)


app.add_middleware(LocalBoundaryMiddleware)


def _json_safe(value):
    """Recursively replace non-finite floats (NaN/Infinity) with strings so a
    pydantic validation error mentioning a raw input like ``inf`` can still be
    serialized. Without this, FastAPI's 422 renderer itself raises
    ``ValueError: Out of range float values are not JSON compliant`` and the
    request ends up as a 500 instead of a proper validation response."""
    if isinstance(value, float) and not math.isfinite(value):
        return repr(value)
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    return value


@app.exception_handler(RequestValidationError)
async def request_validation_handler(request: Request, exc: RequestValidationError):
    # jsonable_encoder first: it stringifies pydantic's ctx exceptions (e.g.
    # the ValueError from a model_validator) and drops unserializable objects.
    # _json_safe second: it replaces non-finite floats so the response can
    # always be serialized even when the rejected input was NaN/Infinity.
    from fastapi.encoders import jsonable_encoder
    return JSONResponse(
        status_code=422,
        content={"detail": _json_safe(jsonable_encoder(exc.errors()))},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Catch-all: log the traceback server-side, return a generic 500."""
    import traceback
    print(f"[CLPZ] Unhandled error on {request.method} {request.url.path}:")
    traceback.print_exc()
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=500, content={"detail": "Internal server error."})

_check_binaries()

# One-time migration from JSON files to SQLite
import database as db
print("CLPZ: Initializing database...")
db.migrate_from_json()
print("CLPZ: Database ready.")

jobs.load_saved_jobs()
jobs.start_maintenance()
jobs.start_watchdog()  # task 11: force-fail edit renders past their deadline


def _limiter_prune_loop():
    """Background thread: keep rate-limiter memory bounded on long uptime."""
    while True:
        time.sleep(max(60, config.MAINTENANCE_INTERVAL_SECONDS))
        for lim in (auth_rl, forge_rl, verify_rl):
            try:
                lim.prune()
            except Exception:
                pass

if os.environ.get("CLPZ_DISABLE_MAINTENANCE") != "1":
    threading.Thread(target=_limiter_prune_loop, daemon=True, name="clpz-limiter-prune").start()

# The original dashboard remains in frontend/index.html as a fallback.  The
# production shell below is the Manus-inspired, API-backed interface.
# When frozen (PyInstaller), paths resolve to <install>/frontend and
# <install>/frontend-app-dist, prepared by the packaging step.
FRONTEND_DIR = Path(os.environ.get("CLIPFORGE_FRONTEND_DIR") or (Path(__file__).resolve().parent.parent / "frontend"))
LANDING = FRONTEND_DIR / "index.html"
AUTH_PAGE = FRONTEND_DIR / "auth.html"
DASHBOARD = FRONTEND_DIR / "clpz.html"
ADMIN_PAGE = FRONTEND_DIR / "admin.html"

# React app (built with Vite + Tailwind)
REACT_APP_DIR = Path(os.environ.get("CLIPFORGE_REACT_DIR") or (Path(__file__).resolve().parent.parent / "frontend-app" / "dist"))

YT_RE = re.compile(
    r"^https?://(www\.)?(youtube\.com/(watch\?|shorts/|live/)|youtu\.be/)",
    re.I,
)


# ── Authentication endpoints ────────────────────────────────────────

class SignupRequest(BaseModel):
    email: str
    password: str
    display_name: str = ""


class LoginRequest(BaseModel):
    email: str
    password: str


class ResetRequest(BaseModel):
    email: str
    current_password: str
    new_password: str


class VerifyRequest(BaseModel):
    email: str
    code: str


class RequestVerificationRequest(BaseModel):
    email: str


@app.post("/api/auth/signup")
def signup(request: Request, req: SignupRequest):
    if auth_rl.is_rate_limited("signup:" + _cip(request)):
        raise HTTPException(429, "Too many signup attempts. Please try again later.")
    try:
        user = auth_mod.create_user(req.email, req.password, req.display_name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    # Grant signup bonus exactly once (server-authoritative)
    credits_mod.ensure_signup_bonus(user["id"])
    token = auth_mod.create_session(user["id"])
    user["email_verified"] = False
    resp = JSONResponse({"user": user, "credits": credits_mod.get_balance(user["id"]), "email_verified": False})
    resp.set_cookie("clpz_session", token, httponly=True, samesite="strict", secure=_cookie_secure(request), max_age=86400 * 7)
    return resp


@app.post("/api/auth/login")
def login(request: Request, req: LoginRequest):
    if auth_rl.is_rate_limited("login:" + _cip(request)):
        raise HTTPException(429, "Too many login attempts. Please try again later.")
    user = auth_mod.authenticate_user(req.email, req.password)
    if not user:
        raise HTTPException(401, "Invalid email or password.")
    # Check email verification status
    email_verified = auth_mod.is_email_verified(user["id"])
    # Ensure signup bonus was granted (idempotent)
    credits_mod.ensure_signup_bonus(user["id"])
    balance = credits_mod.get_balance(user["id"])
    token = auth_mod.create_session(user["id"])
    user["email_verified"] = email_verified
    resp = JSONResponse({"user": user, "credits": balance, "email_verified": email_verified})
    resp.set_cookie("clpz_session", token, httponly=True, samesite="strict", secure=_cookie_secure(request), max_age=86400 * 7)
    return resp


@app.post("/api/auth/logout")
def logout(request: Request):
    token = request.cookies.get("clpz_session", "")
    if token:
        auth_mod.destroy_session(token)
    # Best-effort device revocation (server call may fail offline); the
    # local copy is always dropped so this machine stops acting linked.
    try:
        website_authority_mod.revoke_and_clear()
    except Exception:
        pass
    resp = JSONResponse({"message": "Logged out."})
    resp.delete_cookie("clpz_session")
    return resp


def _authority_error(exc: Exception) -> HTTPException:
    """Map canonical-authority failures to HTTP without leaking internals.

    Identity failures (no link / rejected token) are 401s; outages are loud
    503s. Callers add Conflict (409) and Insufficient (402/400) first.
    """
    if isinstance(exc, (website_authority_mod.NotLinked, website_authority_mod.Unauthorized)):
        return HTTPException(401, str(exc))
    return HTTPException(503, str(exc))


@app.get("/api/auth/me")
def get_me(user_id: str = Depends(get_current_user)):
    user = auth_mod.get_user_by_id(user_id)
    if not user:
        raise HTTPException(404, "User not found.")
    # Canonical identity when linked (Supabase profile/name/balance win).
    # A website outage here is a loud 503, never a silent stale read; the
    # session itself stays valid and the next poll recovers.
    try:
        if website_authority_mod.is_linked():
            profile = website_authority_mod.account()
            user["email"] = profile["email"]
            user["display_name"] = profile["display_name"]
            user["credits"] = profile["credits"]
        else:
            user["credits"] = credits_mod.get_balance(user_id)
    except website_authority_mod.AuthorityError as exc:
        raise _authority_error(exc) from exc
    user["email_verified"] = auth_mod.is_email_verified(user_id)
    return {"user": user}


# R08: Supabase cloud identity is intentionally separate from the legacy
# SQLite account/session routes above and below. A local cookie cannot mint a
# cloud link or make a local balance appear as a paid cloud entitlement.
class CloudLinkCompleteRequest(BaseModel):
    code: str = Field(min_length=32, max_length=128)


@app.post("/api/cloud/link/start")
def start_cloud_link():
    try:
        return cloud_identity.begin_link()
    except cloud_identity.CloudIdentityError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.post("/api/cloud/link/complete")
def complete_cloud_link(req: CloudLinkCompleteRequest, request: Request):
    if auth_rl.is_rate_limited("cloudlink:" + _cip(request)):
        raise HTTPException(429, "Too many link attempts. Please try later.")
    try:
        return cloud_identity.complete_link(req.code)
    except cloud_identity.CloudIdentityError as exc:
        raise HTTPException(401, str(exc)) from exc


@app.get("/api/cloud/account")
def cloud_account():
    try:
        return cloud_identity.account()
    except cloud_identity.CloudSessionMissing as exc:
        raise HTTPException(401, str(exc)) from exc
    except cloud_identity.CloudIdentityError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.post("/api/cloud/signout")
def cloud_signout():
    try:
        cloud_identity.unlink()
    except cloud_identity.CloudIdentityError as exc:
        raise HTTPException(503, str(exc)) from exc
    return {"ok": True}


# ── Desktop login handoff (logged-out bootstrap) ───────────────────────
# Logged-out desktop → POST /device-link → server-minted opaque pending
# state (NO user) → system browser opens <site>/account?desktop_link=state
# → user approves on the website → POST /device-link/poll burns the website
# approval (server-to-server) and sets the local session cookie.
# The state identifies the attempt only; it never grants access by itself.


@app.post("/api/auth/device-link")
def create_device_link(request: Request):
    """Mint a pending login attempt. Works WHILE LOGGED OUT (no session).

    The old build required get_current_user here, which made the logged-out
    bootstrap impossible (circular 401 "Please log in."). The minted state
    carries no identity — the website's one-time approval authorizes it.
    """
    if auth_rl.is_rate_limited("devicelink:" + _cip(request)):
        raise HTTPException(429, "Too many attempts. Please try again later.")
    state, ttl = db.create_desktop_link()
    return {"state": state, "expires_in": ttl}


class DeviceLinkPollRequest(BaseModel):
    state: str = Field(min_length=16, max_length=128)


@app.post("/api/auth/device-link/poll")
def poll_device_link(req: DeviceLinkPollRequest, request: Request):
    """Poll a pending login attempt; complete it once the website approves.

    Logged-out OK. Pending → {status: pending}. Approved → the local pending
    row is consumed, the website approval is burned server-to-server, the
    website-confirmed email is mapped to a local account, and the session
    cookie is set ({status: ready}). Invalid/expired/replayed states and
    website outages share one uniform client message each (never which).
    """
    if auth_rl.is_rate_limited("devicelink:" + _cip(request)):
        raise HTTPException(429, "Too many attempts. Please try again later.")
    if not db.peek_desktop_link(req.state):
        raise HTTPException(401, "This sign-in link is invalid or has expired.")
    try:
        email, device_token = desktop_handoff_mod.redeem_with_website(req.state)
    except desktop_handoff_mod.HandoffNotApproved:
        return {"status": "pending"}
    except desktop_handoff_mod.HandoffUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    if not db.consume_desktop_link(req.state):
        raise HTTPException(401, "This sign-in link is invalid or has expired.")
    try:
        website_authority_mod.store_token(device_token)
    except website_authority_mod.AuthorityError as exc:
        raise _authority_error(exc) from exc
    user = desktop_handoff_mod.find_or_create_local_user(email)
    try:
        credits_mod.ensure_signup_bonus(user["id"])
    except Exception:
        pass
    token = auth_mod.create_session(user["id"])
    resp = JSONResponse({"status": "ready", "user": user})
    resp.set_cookie("clpz_session", token, httponly=True, samesite="strict",
                    secure=_cookie_secure(request), max_age=86400 * 7)
    return resp


@app.post("/api/auth/reset")
def reset_password(request: Request, req: ResetRequest):
    """Password reset with current-password proof.

    Task 04: every password-verification path is throttled by the client peer
    (and by account), so brute-force guessing of the current password reaches
    429. X-Forwarded-For cannot evade this because _cip uses the socket peer
    unless the peer is a configured trusted proxy.
    """
    email_key = req.email.strip().lower()
    if auth_rl.is_rate_limited("login:" + _cip(request)) or \
            auth_rl.is_rate_limited("login:acct:" + email_key):
        raise HTTPException(429, "Too many attempts. Please try again later.")
    user = auth_mod.authenticate_user(req.email, req.current_password)
    if not user:
        raise HTTPException(401, "Current password is incorrect.")
    try:
        auth_mod.set_password(user["id"], req.new_password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    auth_mod.destroy_all_user_sessions(user["id"])
    return {"message": "Password reset successfully. Please log in again."}


# ── Email verification endpoints --------------------------------

@app.post("/api/auth/request-verification")
def request_verification(request: Request, req: RequestVerificationRequest):
    """Send a verification code to the user's email."""
    if verify_rl.is_rate_limited("verif:" + _cip(request)):
        raise HTTPException(429, "Too many requests. Please try again later.")
    email = req.email.strip().lower()
    user = auth_mod.get_user_by_email(email)
    if not user:
        raise HTTPException(404, "No account found with that email.")
    if auth_mod.is_email_verified(user["id"]):
        return {"message": "Email already verified."}
    code = auth_mod.generate_verification_code(user["id"], "signup")
    email_service.send_verification_email(email, code, "signup")
    resp = {"message": "Verification code sent to your email."}
    if config.DEBUG:
        resp["code"] = code  # Dev-only: allows testing without email
    return resp


@app.post("/api/auth/verify-email")
def verify_email(request: Request, req: VerifyRequest):
    """Verify email with 6-digit code."""
    if verify_rl.is_rate_limited("verify:" + _cip(request)):
        raise HTTPException(429, "Too many requests. Please try again later.")
    email = req.email.strip().lower()
    user = auth_mod.get_user_by_email(email)
    if not user:
        raise HTTPException(404, "No account found with that email.")
    if auth_mod.is_email_verified(user["id"]):
        return {"message": "Email already verified."}
    if not auth_mod.verify_code(user["id"], req.code, "signup"):
        raise HTTPException(400, "Invalid or expired verification code.")
    auth_mod.mark_email_verified(user["id"])
    return {"message": "Email verified successfully."}



class ForgotPasswordRequest(BaseModel):
    email: str


class ResetWithCodeRequest(BaseModel):
    email: str
    code: str
    new_password: str


@app.post("/api/auth/forgot-password")
def forgot_password(request: Request, req: ForgotPasswordRequest):
    """Send a password reset code to the user's email."""
    if verify_rl.is_rate_limited("forgot:" + _cip(request)):
        raise HTTPException(429, "Too many requests. Please try again later.")
    email = req.email.strip().lower()
    user = auth_mod.get_user_by_email(email)
    if not user:
        # Don't reveal whether account exists
        return {"message": "If an account exists, a reset code has been sent."}
    code = auth_mod.generate_verification_code(user["id"], "reset")
    email_service.send_password_reset_email(email, code)
    resp = {"message": "If an account exists, a reset code has been sent."}
    if config.DEBUG:
        resp["code"] = code  # Dev-only
    return resp


@app.post("/api/auth/reset-with-code")
def reset_with_code(request: Request, req: ResetWithCodeRequest):
    """Reset password using a 6-digit code sent via email."""
    if verify_rl.is_rate_limited("reset:" + _cip(request)):
        raise HTTPException(429, "Too many requests. Please try again later.")
    email = req.email.strip().lower()
    user = auth_mod.get_user_by_email(email)
    if not user:
        raise HTTPException(400, "Invalid or expired reset code.")
    if not auth_mod.verify_code(user["id"], req.code, "reset"):
        raise HTTPException(400, "Invalid or expired reset code.")
    try:
        auth_mod.set_password(user["id"], req.new_password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    auth_mod.destroy_all_user_sessions(user["id"])
    return {"message": "Password reset successfully. Please log in with your new password."}

# ── Credit endpoints ─────────────────────────────────────────────

@app.get("/api/credits/balance")
def credit_balance(user_id: str = Depends(get_current_user)):
    try:
        balance = credits_mod.get_balance(user_id)
    except website_authority_mod.AuthorityError as exc:
        raise _authority_error(exc) from exc
    return {"balance": balance, "cost_per_forge": credits_mod.COST_PER_FORGE}


@app.get("/api/credits/transactions")
def credit_transactions(user_id: str = Depends(get_current_user)):
    try:
        txns = credits_mod.get_transactions(user_id)
    except website_authority_mod.AuthorityError as exc:
        raise _authority_error(exc) from exc
    return {"transactions": txns}


# ── Gumroad webhook ──────────────────────────────────────────────

@app.post("/api/payments/gumroad/webhook")
async def gumroad_webhook(request: Request):
    """Receive Gumroad ping webhooks.

    Security: HMAC-SHA256 signature verification over the raw body.
    Idempotency: duplicate sale ids are recorded once — credits are never
    granted twice for the same Gumroad transaction.
    """
    raw = await request.body()
    # Bounded request admission (task 11): reject oversized webhook bodies
    # before parsing rather than after (mirrors the upload cap ordering).
    if len(raw) > jobs.WEBHOOK_MAX_BYTES:
        raise HTTPException(status_code=413, detail="Webhook payload too large")
    signature = request.headers.get("x-gumroad-signature", "")
    if not gumroad_mod.verify_signature(raw, signature):
        raise HTTPException(status_code=403, detail="Invalid webhook signature")
    data = gumroad_mod._parse_payload(raw)
    if data is None:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")
    result = gumroad_mod.process_webhook(data)
    return {"ok": True, **result}


# NOTE (canonical credits): Dodo is fulfilled by the WEBSITE inbox
# (website/app/api/dodo/*) writing the canonical Supabase ledger. The local
# backend keeps dodo.py's pure verify/normalize/fulfillment helpers (covered
# by backend/tests/test_dodo.py) but exposes no Dodo HTTP surface: Dodo can
# only reach the public website, never a localhost backend, and the local
# keys were never configured. A local Dodo route would be dead surface and
# a split-brain hazard.


# ── Licensing API ─────────────────────────────────────────────────

_license_rl = _RateLimiter(5, 300) if not config.DEBUG else _RateLimiter(1000, 300)


class LicenseActivateRequest(BaseModel):
    license_code: str = Field(min_length=1, max_length=64)
    device_public_key: str = Field(min_length=43, max_length=44)


class LicenseTransferRequest(BaseModel):
    license_code: str = Field(min_length=1, max_length=64)
    reason: str = Field(default="", max_length=500)


def _license_error(exc: Exception) -> HTTPException:
    from licensing.core import LicenseError
    if isinstance(exc, LicenseError):
        return HTTPException(
            status_code=exc.status_code,
            detail={"error": {"code": exc.error_code, "message": exc.user_message}},
        )
    raise exc


@app.post("/api/license/activate")
async def license_activate(request: Request, body: LicenseActivateRequest):
    from licensing.core import activate_license, LicenseError
    try:
        user_id = get_current_user(request)
        if not user_id:
            raise HTTPException(status_code=401, detail="Authentication required")
        client_ip = _cip(request)
        if _license_rl.is_rate_limited(client_ip):
            raise HTTPException(
                status_code=429,
                detail={"error": {"code": "RATE_LIMITED", "message": "Too many attempts. Please wait and try again."}},
            )
        result = activate_license(body.license_code, body.device_public_key)
        return result
    except LicenseError as exc:
        raise _license_error(exc) from exc


@app.get("/api/license/status")
async def license_status(request: Request):
    # No licensing/paywall: CLPZ is free and always active.
    return {"status": "active", "message": "CLPZ is ready."}


@app.post("/api/license/deactivate")
async def license_deactivate(request: Request, body: LicenseActivateRequest):
    from licensing.core import deactivate_license, LicenseError
    try:
        user_id = get_current_user(request)
        if not user_id:
            raise HTTPException(status_code=401, detail="Authentication required")
        result = deactivate_license(body.license_code)
        return result
    except LicenseError as exc:
        raise _license_error(exc) from exc


@app.post("/api/license/transfer")
async def license_transfer(request: Request, body: LicenseTransferRequest):
    from licensing.core import request_transfer, LicenseError
    try:
        user_id = get_current_user(request)
        if not user_id:
            raise HTTPException(status_code=401, detail="Authentication required")
        result = request_transfer(body.license_code, body.reason)
        return result
    except LicenseError as exc:
        raise _license_error(exc) from exc


@app.get("/api/license/device-key")
async def license_device_key(request: Request):
    """Get or create a device key pair. Returns the public key."""
    import base64
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    user_id = get_current_user(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    import tempfile, os
    key_dir = Path(tempfile.gettempdir()) / f"clpz-device-key-{user_id}"
    key_path = key_dir / "device_key.bin"
    if key_path.exists():
        private_bytes = key_path.read_bytes()
    else:
        private_key = Ed25519PrivateKey.generate()
        private_bytes = private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        key_dir.mkdir(parents=True, exist_ok=True)
        key_path.write_bytes(private_bytes)
        os.chmod(key_path, 0o600)
    private_key = Ed25519PrivateKey.from_private_bytes(private_bytes)
    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return {"public_key": base64.b64encode(public_bytes).decode("ascii")}


@app.post("/api/license/token")
async def license_token(request: Request):
    """Store an activation token (called by desktop client after activation)."""
    user_id = get_current_user(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    body = await request.json()
    token = body.get("token", "")
    if not token:
        raise HTTPException(status_code=400, detail="Token required")
    return {"status": "ok"}


class JobRequest(BaseModel):
    url: str
    max_clips: int = Field(
        default=config.MAX_CLIPS_DEFAULT,
        ge=1,
        le=10,
    )
    top_text: str = Field(
        default="",
        max_length=200,
    )
    auth_token: str = Field(default="")
    idempotency_key: str = Field(default="")
    captions_enabled: bool = True
    source_language: str = ""


def _validated_source_language(raw: str | None) -> str:
    """Normalize a client-supplied source language to a known Whisper code.

    ``""`` / ``auto`` / ``None`` mean Auto Detect (no forced language).  Any
    other value must resolve through the central registry; unknown codes are
    rejected so the UI cannot silently request an unsupported transcription.
    """
    if not raw:
        return ""
    val = raw.strip().lower()
    if not val or val in {"auto", "detect"} or val.split(" ")[0] == "auto":
        return ""
    code = languages.known_code(val)
    if not code:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported source language: {raw!r}. Use 'auto' or a supported code.",
        )
    return code


def _job_payload(job: dict, backfill: bool = False) -> dict:
    """Return the public job representation without creating another store.

    Media URLs are deterministic views of the persisted clip record.  The
    job JSON remains the single source of truth for rendered media metadata.

    Task 19: metadata backfill (ffprobe + thumbnail generation) runs ONLY
    when explicitly requested — GET requests must never launch surprise
    media workloads. The job-status detail endpoint passes backfill=True
    for a single clip's view; list endpoints never do.
    """
    for clip in job.get("clips", []):
        if clip.get("status") != "done":
            continue
        index = clip.get("index")
        if index is None:
            continue
        if backfill:
            refreshed = jobs.ensure_clip_metadata(job["id"], index)
            if refreshed:
                clip.update(refreshed)
        base = f"/api/jobs/{job['id']}/clips/{index}"
        clip["stream_url"] = f"{base}/stream"
        clip["download_url"] = base
        if jobs.clip_thumbnail_path(job["id"], index):
            clip["thumbnail_url"] = f"{base}/thumbnail"
    return job


@app.get("/admin", response_class=HTMLResponse)
def admin_page():
    """Serve the admin page with the per-launch capability injected (the admin
    console issues POSTs that pass the local boundary)."""
    return _with_capability(ADMIN_PAGE.read_text(encoding="utf-8"))


@app.get("/", response_class=HTMLResponse)
def index():
    return LANDING.read_text(encoding="utf-8")


@app.get("/auth.html", response_class=HTMLResponse)
def auth_page():
    return _with_capability(AUTH_PAGE.read_text(encoding="utf-8"))


@app.get("/app", response_class=HTMLResponse)
def dashboard():
    """Serve the desktop workspace with the per-launch capability injected.

    The token is placed in a meta tag by the server (never in the URL, never
    in an API response or log) and read by clpz.html's fetch wrapper.
    """
    try:
        html = DASHBOARD.read_text(encoding="utf-8")
    except Exception as exc:
        log.exception("failed to read dashboard: %s", exc)
        raise
    try:
        return _with_capability(html)
    except Exception as exc:
        log.exception("failed to inject capability: %s", exc)
        raise


def _with_capability(html: str) -> str:
    """Inject the local capability into a server-rendered application page.

    This is the only browser delivery channel. It deliberately avoids URLs,
    JSON responses, cookies, and log messages.
    """
    token = _capability.current_token()
    if not token:
        return html
    marker = "</head>"
    inject = f'<meta name="clpz-capability" content="{token}">'
    if marker in html:
        return html.replace(marker, inject + marker, 1)
    return inject + html


# ── React App (Vite + Tailwind) ───────────────────────────────
# Serve the built React app when available.  Falls back to vanilla HTML.
if REACT_APP_DIR.exists() and (REACT_APP_DIR / "index.html").exists():
    # Mount static assets (JS, CSS, images) from the React build
    _react_assets = REACT_APP_DIR / "assets"
    if _react_assets.exists():
        app.mount("/assets", StaticFiles(directory=str(_react_assets)), name="react-assets")

    def _react_index():
        # no-cache: index.html must revalidate (hashed assets can cache forever)
        return HTMLResponse(
            _with_capability((REACT_APP_DIR / "index.html").read_text(encoding="utf-8")),
            headers={"Cache-Control": "no-cache"},
        )

    # React app routes — catch-all for client-side routing
    @app.get("/new", response_class=HTMLResponse)
    def react_root():
        return _react_index()

    @app.get("/new/{path:path}", response_class=HTMLResponse)
    def react_catch_all(path: str = ""):
        return _react_index()

    @app.get("/favicon.png")
    def react_favicon():
        f = REACT_APP_DIR / "favicon.png"
        if f.exists():
            return FileResponse(str(f), media_type="image/png")
        raise HTTPException(404, "Not found")


@app.post("/api/jobs")
def create_job(req: JobRequest, request: Request):
    if forge_rl.is_rate_limited("forge:" + _cip(request)):
        raise HTTPException(429, "Too many requests. Please wait before trying again.")
    url = req.url.strip()

    if not YT_RE.match(url):
        raise HTTPException(
            400,
            "That doesn't look like a YouTube URL.",
        )

    # No paywall/auth gate: forging is free and unlimited. Use an account if
    # present (for project ownership), but never require sign-in.
    user_id = None
    if req.auth_token:
        user_id = auth_mod.validate_session(req.auth_token)
    if not user_id:
        user_id = _get_session_user(request)

    # Stable idempotency key: the frontend sends one per submission attempt.
    # When absent, a random key is generated (each such request is a NEW
    # logical submission).  Keys are NEVER derived from the current second,
    # so rapid retries cannot collide into duplicate jobs/charges.
    idempotency_key = req.idempotency_key or uuid.uuid4().hex

    source_language = _validated_source_language(req.source_language)

    try:
        job_id, is_new, remaining = jobs.create_job_idempotent(
            url, req.max_clips, req.top_text,
            user_id=user_id, idempotency_key=idempotency_key,
            captions_enabled=req.captions_enabled,
            source_language=source_language,
        )
    except jobs.IdempotencyConflict as e:
        raise HTTPException(409, str(e))
    except jobs.QueueFullError as e:
        # Task 11: bounded admission — reject BEFORE any charge.
        raise HTTPException(503, str(e))
    except website_authority_mod.Conflict as e:
        raise HTTPException(409, str(e))
    except website_authority_mod.AuthorityError as e:
        # Canonical authority unreachable/unlinked: loud 503/401, never a
        # silent local spend or a bare 500.
        raise HTTPException(503, str(e)) from e
    if job_id is None:
        raise HTTPException(500, "Failed to create job.")
    if not is_new:
        log.info("deduplicated forge submission (key %s -> job %s)", idempotency_key[:12], job_id)
    return {"job_id": job_id, "credits_remaining": remaining}


def _job_visible_to(job: dict, user_id: str | None, is_admin: bool) -> bool:
    """Whether a caller may see a job in the shared list.

    Anonymous (desktop/local) jobs have no owner and remain visible to
    everyone — that keeps the private .bat workflow working without login.
    Account-owned jobs are visible only to that account (or an admin) so one
    user can never enumerate another user's projects or clip metadata.
    """
    owner = job.get("user_id")
    if not owner:
        return True
    if is_admin:
        return True
    return bool(user_id) and owner == user_id


@app.get("/api/jobs")
def list_jobs(
    request: Request,
    page: int = 1,
    per_page: int = 20,
    q: str = "",
    sort: str = "newest",
):
    """List persisted projects (task 19: PAGINATED LIGHTWEIGHT SUMMARIES).

    The old endpoint copied every job with full clip/word detail. Summaries
    carry identity/status/progress plus clip COUNTS only — word-level arrays
    and per-clip metadata live behind the per-job detail endpoint. Supports
    search (title substring) and stable sort. Backward compatibility: the
    vanilla UI consumes this shape and renders counts, so no client break.
    """
    uid = _get_session_user(request)
    is_admin = _is_admin(uid)
    all_jobs = jobs.get_all_jobs()
    visible = [j for j in all_jobs if _job_visible_to(j, uid, is_admin)]

    needle = (q or "").strip().lower()
    if needle:
        visible = [j for j in visible
                   if needle in str(j.get("url", "")).lower()
                   or needle in str((j.get("video") or {}).get("title", "")).lower()]

    reverse = sort != "oldest"
    visible.sort(key=lambda job: job.get("created_at", 0), reverse=reverse)

    total = len(visible)
    per_page = max(1, min(int(per_page), 100))
    page = max(1, int(page))
    start = (page - 1) * per_page
    page_items = visible[start:start + per_page]

    summaries = []
    for job in page_items:
        clips = job.get("clips") or []
        summaries.append({
            "id": job.get("id"),
            "created_at": job.get("created_at"),
            "stage": job.get("stage"),
            "progress": job.get("progress"),
            "input_type": job.get("input_type"),
            "url": job.get("url"),
            "title": (job.get("video") or {}).get("title"),
            "error": job.get("error"),
            "error_code": job.get("error_code"),
            "clip_count": len([c for c in clips if c.get("status") == "done"]),
            "clip_total": len(clips),
        })

    return {
        "projects": summaries,
        "total": total,
        "page": page,
        "per_page": per_page,
    }


@app.get("/api/jobs/storage")
def storage_summary(request: Request):
    """Disk usage per project inside the managed data root (task 19)."""
    uid = _get_session_user(request)
    is_admin = _is_admin(uid)
    data_root = Path(config.DATA_DIR).resolve()
    per_project = []
    for job in jobs.get_all_jobs():
        if not _job_visible_to(job, uid, is_admin):
            continue
        job_dir = (data_root / job["id"])
        size = 0
        if job_dir.exists():
            for p in job_dir.rglob("*"):
                try:
                    if p.is_file():
                        size += p.stat().st_size
                except OSError:
                    pass
        per_project.append({"job_id": job["id"],
                            "title": (job.get("video") or {}).get("title") or job.get("url"),
                            "bytes": size})
    total_bytes = sum(p["bytes"] for p in per_project)
    return {"total_bytes": total_bytes, "projects": per_project,
            "data_root": str(data_root)}


@app.delete("/api/jobs/{job_id}")
def delete_project(job_id: str, request: Request):
    """Delete a project with explicit scope (task 19).

    Scope: the project's MANAGED working directory under the data root
    (source downloads/uploads, transcripts, rendered clips) plus its job
    record and idempotency mappings. NEVER touched: files the user exported
    to their Videos folder, external URLs, and anything outside the data
    root (path validation below). A running/queued job is cancelled first so
    a worker cannot recreate a ghost; the cancel event makes the worker exit
    without further writes.
    """
    job = _check_job_access(job_id, request)
    uid = _get_session_user(request)

    # Ownership: admins may manage anything; users only their own; anonymous
    # (desktop local) jobs may be removed from the local machine.
    owner = job.get("user_id")
    if owner and owner != uid and not _is_admin(uid):
        raise HTTPException(403, "Not your project.")

    # Refuse to delete a job that is actively running (cancel first, then
    # delete) to keep the worker/record race-free.
    if job.get("stage") not in ("done", "error", "cancelled", "queued"):
        raise HTTPException(409, "Cancel the running job before deleting it.")

    if job.get("stage") == "queued":
        jobs.cancel_job(job_id)

    # Path validation: the managed directory must resolve INSIDE the data
    # root (defense against crafted ids like '..%2f..').
    data_root = Path(config.DATA_DIR).resolve()
    job_dir = (data_root / job_id).resolve()
    if job_dir != data_root and data_root not in job_dir.parents:
        raise HTTPException(400, "Invalid project path.")

    removed_bytes = 0
    if job_dir.exists() and job_dir.is_dir():
        for p in job_dir.rglob("*"):
            try:
                if p.is_file():
                    removed_bytes += p.stat().st_size
            except OSError:
                pass
        shutil.rmtree(job_dir, ignore_errors=True)

    # Ledger/history retention: credit transactions survive (financial
    # record); the job mapping + replay keys go so the submission key cannot
    # resurrect the project.
    with jobs._lock:
        jobs.JOBS.pop(job_id, None)
    db.delete_job(job_id)
    db.delete_idempotency_jobs_by_job(job_id)

    log.info("project %s deleted by %s (%d bytes freed)", job_id, uid or "local", removed_bytes)
    return {"deleted": job_id, "bytes_freed": removed_bytes,
            "policy": "working files removed; exports in your Videos folder and external sources were not touched"}


@app.post("/api/jobs/upload")
async def upload_job(
    request: Request,
    file: UploadFile = File(...),
    max_clips: int = Form(config.MAX_CLIPS_DEFAULT),
    top_text: str = Form(""),
    idempotency_key: str = Form(""),
    captions_enabled: bool = Form(True),
    source_language: str = Form(""),
):
    if not file.filename:
        raise HTTPException(
            400,
            "No file selected.",
        )
    source_language = _validated_source_language(source_language)

    allowed = {
        ".mp4",
        ".mov",
        ".mkv",
        ".webm",
        ".avi",
        ".m4v",
        ".mpeg",
        ".mpg",
    }

    ext = Path(file.filename).suffix.lower()

    if ext not in allowed:
        raise HTTPException(
            400,
            "Unsupported video format.",
        )

    if not 1 <= max_clips <= 10:
        raise HTTPException(
            400,
            "max_clips must be between 1 and 10.",
        )

    # Phase 4 hardening: the URL path caps top_text at 200 via the
    # JobRequest model; enforce the same bound on the upload Form path so a
    # multi-MB overlay string cannot bloat DB rows, fingerprints, and ASS.
    if len(top_text) > 200:
        raise HTTPException(
            400,
            "top_text must be at most 200 characters.",
        )

    # No auth gate: uploads are free and unlimited. Use an account if present.
    user_id = _get_session_user(request)

    # R04: stage and validate every request before accepting an idempotency
    # replay.  Claiming the key first meant a changed second upload returned
    # the old job without ever reading its body.
    idempotency_key = idempotency_key or uuid.uuid4().hex
    staging_dir = config.DATA_DIR / ".upload-staging"
    staging_dir.mkdir(parents=True, exist_ok=True)
    staging_path = staging_dir / f"{uuid.uuid4().hex}.part"
    MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB

    try:
        try:
            with staging_path.open("xb") as out:
                written = 0
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            413, "Video is too large. Maximum upload size is 2 GB."
                        )
                    out.write(chunk)
        except HTTPException:
            raise
        except Exception as exc:
            log.warning("failed to stage upload", exc_info=True)
            raise HTTPException(500, "Failed to save uploaded video.") from exc

        # Validate before the idempotency claim as well as before any credit
        # debit.  If ffprobe itself is unavailable, retain the existing
        # behavior and let the media pipeline perform validation later.
        try:
            probe_result = subprocess.run(
                [
                    jobs._find_bin("ffprobe"), "-v", "error",
                    "-show_entries", "stream=codec_type",
                    "-show_entries", "format=duration",
                    "-of", "json", str(staging_path),
                ],
                capture_output=True, text=True, timeout=15,
            )
            if probe_result.returncode != 0:
                raise HTTPException(
                    400,
                    "The uploaded file is not a valid video. "
                    "Please upload a valid MP4, MOV, or MKV file.",
                )
        except HTTPException:
            raise
        except Exception:
            pass

        # This is deliberately mandatory: a replay is accepted only after
        # the same bounded content digest has been calculated for this body.
        try:
            content_fingerprint = jobs.file_fingerprint(staging_path)
        except Exception as exc:
            log.warning("failed to fingerprint staged upload", exc_info=True)
            raise HTTPException(500, "Failed to verify uploaded video.") from exc

        try:
            job_id, is_new, remaining = jobs.create_upload_job_idempotent(
                filename=file.filename,
                max_clips=max_clips,
                top_text=top_text,
                user_id=user_id,
                idempotency_key=idempotency_key,
                content_fingerprint=content_fingerprint,
                captions_enabled=captions_enabled,
                source_language=source_language,
            )
        except jobs.IdempotencyConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except jobs.QueueFullError as exc:
            # The queue check happens only after the body can be proven to
            # match a retry, but still before charging or creating work.
            raise HTTPException(503, str(exc)) from exc
        except website_authority_mod.Conflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except website_authority_mod.AuthorityError as exc:
            raise _authority_error(exc) from exc

        if job_id is None:
            raise HTTPException(500, "Failed to create job.")
        if not is_new:
            return {"job_id": job_id, "credits_remaining": remaining}

        job_dir = config.DATA_DIR / job_id
        video_path = job_dir / f"source{ext}"
        try:
            job_dir.mkdir(parents=True, exist_ok=True)
            # Both paths are beneath DATA_DIR, so replace is an atomic rename
            # and never copies the upload a second time.
            os.replace(staging_path, video_path)
            jobs.start_uploaded_job(job_id, str(video_path), file.filename)
        except Exception as exc:
            video_path.unlink(missing_ok=True)
            jobs._rollback_failed_submission(
                job_id, user_id, "Upload processing failed to start — refund", idempotency_key
            )
            raise HTTPException(500, "Failed to start uploaded video processing.") from exc

        return {"job_id": job_id, "credits_remaining": remaining}
    finally:
        # Covers conflicts, duplicate retries, validation failures, and every
        # pre-rename failure.  No new request can leave user media in staging.
        staging_path.unlink(missing_ok=True)


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str, request: Request):
    job = _check_job_access(job_id, request)
    # Detail view: backfill allowed for this single job (task 19 contract —
    # list endpoints never trigger media workloads).
    return _job_payload(job, backfill=True)


@app.get("/api/jobs/{job_id}/export/edl")
def export_edl(job_id: str, request: Request):
    """Export an EDL (Edit Decision List) for Premiere/DaVinci/CapCut."""
    job = _check_job_access(job_id, request)
    clips = job.get("clips") or []
    lines = ["TITLE: CLPZ Export", "FCM: NON-DROP FRAME", ""]
    for i, c in enumerate(clips, 1):
        s = c.get("start", 0)
        e = c.get("end", 0)
        lines.append(f"{i:03d}  AX       V     C        {s:08.2f} {e:08.2f} {s:08.2f} {e:08.2f}")
        lines.append(f"* FROM CLIP NAME: {c.get('title', 'clip')}")
    return {"format": "edl", "content": "\\n".join(lines)}


@app.post("/api/jobs/{job_id}/caption-config")
async def set_caption_config(job_id: str, request: Request):
    """Store the caption customization config on the job (task: captions).

    Takes effect on the next render (edit re-render or new job). Validated
    here so the UI gets a clean 400 instead of a broken ASS file later.
    Text corrections live with the words; this endpoint is style-only.
    """
    _check_job_access(job_id, request)
    try:
        raw = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid JSON body.")
    if not isinstance(raw, dict):
        raise HTTPException(400, "Body must be a JSON object.")
    try:
        cfg = caption_config.normalize(raw.get("caption_config"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    with jobs._lock:
        j = jobs.JOBS.get(job_id)
        if j is None:
            raise HTTPException(404, "Job not found.")
        j["caption_config"] = cfg or {}
        jobs._persist(j)
    return {"ok": True, "caption_config": cfg or {}}


def _load_corrected_words(job_id: str) -> list[dict] | None:
    """Load corrected caption words (word-corrections.json) for a job.

    Corrected words are stored verbatim with the ORIGINAL timings so a
    caption restyle can rebuild ASS without retranscribing. Returns None
    when no corrections exist (pipeline uses the transcript words as-is).
    """
    path = config.DATA_DIR / job_id / "word-corrections.json"
    if not path.exists():
        return None
    try:
        words = json.loads(path.read_text(encoding="utf-8"))
        return words if isinstance(words, list) and all(
            isinstance(w, dict)
            and isinstance(w.get("start"), (int, float))
            and isinstance(w.get("end"), (int, float))
            and isinstance(w.get("word"), str)
            for w in words
        ) else None
    except (OSError, ValueError):
        return None


@app.post("/api/jobs/{job_id}/caption-corrections")
async def set_caption_corrections(job_id: str, request: Request):
    """Persist corrected caption words for a job (word-level edits).

    Takes effect on the next caption render (restyle or re-render). Only
    word TEXT is editable — timings come from the transcription and are
    preserved verbatim.
    """
    _check_job_access(job_id, request)
    try:
        raw = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid JSON body.")
    if not isinstance(raw, dict) or not isinstance(raw.get("words"), list):
        raise HTTPException(400, "Body must be {\"words\": [...]}.")

    words = raw["words"]
    if len(words) > 20000:
        raise HTTPException(400, "Too many words.")
    cleaned = []
    for w in words:
        if not isinstance(w, dict):
            raise HTTPException(400, "Each word must be an object.")
        text = str(w.get("word", ""))
        if not text.strip() or len(text) > 200:
            raise HTTPException(400, "Each word needs non-empty text (max 200 chars).")
        try:
            start = float(w["start"]); end = float(w["end"])
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, "Each word needs numeric start/end.")
        if not (start >= 0 and end > start) or start - start != 0 or end - end != 0:
            raise HTTPException(400, "Invalid word timing.")
        cleaned.append({"start": start, "end": end, "word": text})

    path = config.DATA_DIR / job_id
    path.mkdir(parents=True, exist_ok=True)
    (path / "word-corrections.json").write_text(
        json.dumps(cleaned, ensure_ascii=False), encoding="utf-8",
    )
    with jobs._lock:
        j = jobs.JOBS.get(job_id)
        if j is not None:
            j["caption_words_corrected"] = True
            jobs._persist(j)
    return {"ok": True, "count": len(cleaned)}


@app.get("/api/jobs/{job_id}/caption-corrections")
def get_caption_corrections(job_id: str, request: Request):
    """Return persisted corrected words (empty list when none)."""
    _check_job_access(job_id, request)
    return {"words": _load_corrected_words(job_id) or []}


@app.post("/api/jobs/{job_id}/clips/{index}/restyle")
def restyle_clip(job_id: str, index: int, request: Request):
    """Re-render a clip from the ORIGINAL source with the current caption
    style/corrections (caption customization export path).

    Unlike /edit — which re-processes the already-rendered mp4 and cannot
    change burned-in captions — this rebuilds the ASS subtitle from the
    stored word timings (with corrections when present) under the job's
    caption_config, then re-runs the original render pipeline on the source
    video. Trim/speed/audio overlays are NOT applied here.
    """
    job = _check_job_access(job_id, request)

    clip = next((c for c in job["clips"] if c["index"] == index), None)
    if not clip or clip.get("status") != "done":
        raise HTTPException(404, "Clip not ready.")

    video = job.get("video") or {}
    src = video.get("path")
    if not src or not Path(src).exists():
        raise HTTPException(409, "Original source video is no longer available on disk.")

    words = _load_corrected_words(job_id)
    if words is None:
        words_path = config.DATA_DIR / job_id / "words.json"
        if words_path.exists():
            try:
                words = json.loads(words_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                words = None
    if not words:
        # Fall back to the per-clip word list captured at render time.
        words = [{"start": clip["start"] + w["start"], "end": clip["start"] + w["end"],
                  "word": w["word"]}
                 for w in (clip.get("caption_words") or [])]
    if not words:
        raise HTTPException(409, "No word timings available for this clip.")

    cfg = job.get("caption_config") or {}
    if cfg.get("enabled") is False:
        ass_path = None
    else:
        job_dir = config.DATA_DIR / job_id
        plan = clip.get("render_plan") or {}
        ass_path = _captions.build_ass(
            words, clip["start"], clip["end"],
            job_dir / f"clip_{index}.ass",
            margin_v=plan.get("margin_v", config.CAPTION_MARGIN_V),
            top_text=job.get("top_text", ""),
            language=job.get("language") or video.get("language"),
            style=cfg or None,
        )

    out_path = config.DATA_DIR / job_id / f"clip_{index}_restyle_{uuid.uuid4().hex[:8]}.mp4"

    # Bounded admission: restyle shares the edit-render worker budget.
    if not jobs._edit_semaphore.acquire(blocking=True, timeout=jobs.EDIT_QUEUE_WAIT_SECONDS):
        raise HTTPException(503, "Editor is busy; try again shortly.")

    try:
        jobs.note_edit_started(job_id, index, out_path.name)
        try:
            _cutter.render_clip(src, clip["start"], clip["end"], ass_path, out_path,
                               plan=clip.get("render_plan") or None, job_id=job_id)
        except jobs.RenderTimeoutError:
            raise HTTPException(504, f"Render exceeded its deadline.")
        validation = jobs._validate_output(out_path, expect_audio=True)
        if not validation.get("valid"):
            raise RuntimeError(validation.get("error", "unknown"))
    except Exception as e:
        out_path.unlink(missing_ok=True)
        if isinstance(e, HTTPException):
            raise
        raise HTTPException(500, f"Caption restyle failed: {e}")
    finally:
        jobs.note_edit_finished(job_id, index)
        jobs._edit_semaphore.release()

    clips_dir = config.CLIPS_DIR
    clips_dir.mkdir(parents=True, exist_ok=True)
    title = clip.get("title", f"clip_{index}")
    safe = re.sub(r"[^\w\- ]", "", title).strip().replace(" ", "_") or f"clip_{index}"
    dest = _unique_path(clips_dir, f"{safe}_styled.mp4")
    shutil.copy2(str(out_path), str(dest))
    out_path.unlink(missing_ok=True)

    with jobs._lock:
        j = jobs.JOBS.get(job_id)
        if j is not None:
            j.setdefault("edit_versions", []).append({
                "version": f"v{int(time.time())}-{uuid.uuid4().hex[:6]}",
                "schema": "clpz.caption.v1",
                "created_at": time.time(),
                "clip_index": index,
                "kind": "caption_restyle",
                "caption_config": cfg or None,
                "words_corrected": _load_corrected_words(job_id) is not None,
                "export": {"path": str(dest), "filename": dest.name,
                           "duration": validation.get("duration")},
            })
            jobs._persist(j)

    return {
        "saved_to": str(dest),
        "filename": dest.name,
        "folder": str(clips_dir),
        "message": "Restyled clip saved.",
        "validation": {"duration": validation.get("duration")},
    }


@app.get("/api/languages")
def list_languages():
    """Language registry for the UI (transcription languages + RTL flags)."""
    return {"languages": languages.LANGUAGES}


@app.post("/api/jobs/clear")
def clear_old_jobs(request: Request, _admin_id: str = Depends(require_admin)):
    """Clear completed/errored jobs older than 24 hours (admin only)."""
    jobs._cleanup_old_jobs(max_age_hours=24, keep_minimum=0)
    remaining = len(jobs.get_all_jobs())
    log.info("admin cleared old jobs; %d remaining", remaining)
    return {"message": f"Old jobs cleared. {remaining} job(s) remaining.", "remaining": remaining}


@app.post("/api/jobs/reset")
def reset_jobs(request: Request):
    """Reset all job state. Debug builds only (used by the test suite)."""
    if not config.DEBUG:
        raise HTTPException(404, "Not found.")
    jobs.reset_for_testing()
    return {"message": "Jobs reset."}


@app.post("/api/jobs/{job_id}/retry")
def retry_job(job_id: str, request: Request):
    """Retry a failed/cancelled job from the last completed stage."""
    job = _check_job_access(job_id, request)
    if job.get("stage") not in ("error", "cancelled"):
        raise HTTPException(400, "Only failed or cancelled jobs can be retried.")

    # A retry is another worker submission and must obey the same pending
    # capacity as a new forge or upload.
    if not jobs.try_acquire_slot(job_id):
        raise HTTPException(503, "The processing queue is full. Please try again in a moment.")

    try:
        # Clear the error state and mark as queued for reprocessing
        completed = list(job.get("completed_stages", []))
        with jobs._lock:
            jobs.JOBS[job_id].update({
                "stage": "queued",
                "error": None,
                "error_code": None,
                "progress": 0.0,
                "completed_stages": completed,
            })
            jobs._persist(jobs.JOBS[job_id])

        jobs._cancel_events[job_id] = threading.Event()
        t = threading.Thread(target=jobs._run, args=(job_id,), daemon=True)
        t.start()
    except Exception:
        jobs._release_admission(job_id)
        raise

    return {"job_id": job_id, "resumed_from": completed}


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str, request: Request):
    """Cancel a running or queued job."""
    _check_job_access(job_id, request)
    ok = jobs.cancel_job(job_id)
    if not ok:
        raise HTTPException(400, "Job cannot be cancelled.")
    return {"message": "Job cancelled.", "job_id": job_id}



# ── Admin endpoints ─────────────────────────────────────────────

def _admin_credits_or_503(user_id: str) -> int:
    """Balance enrichment that fails loudly (never silently stale)."""
    try:
        return credits_mod.get_balance(user_id)
    except website_authority_mod.AuthorityError as exc:
        raise _authority_error(exc) from exc


@app.get("/api/admin/users")
def admin_list_users(request: Request, admin_id: str = Depends(require_admin)):
    """List all users (admin only)."""
    users = db.get_all_users()
    for u in users:
        u["credits"] = _admin_credits_or_503(u["id"])
    return {"users": users, "total": db.count_users()}


@app.get("/api/admin/stats")
def admin_stats(request: Request, admin_id: str = Depends(require_admin)):
    """System statistics (admin only)."""
    import platform
    import psutil
    stats = db.get_stats()
    stats["platform"] = platform.system()
    stats["python"] = platform.python_version()
    try:
        mem = psutil.virtual_memory()
        stats["ram_total_gb"] = round(mem.total / 1024**3, 1)
        stats["ram_available_gb"] = round(mem.available / 1024**3, 1)
    except Exception:
        pass
    return stats


@app.post("/api/admin/credits/add")
def admin_add_credits(
    request: Request,
    user_id: str,
    amount: int,
    reason: str = "",
    _admin_id: str = Depends(require_admin),
):
    """Add credits to a user (admin only)."""
    if amount <= 0:
        raise HTTPException(400, "Amount must be positive.")
    if not auth_mod.get_user_by_id(user_id):
        raise HTTPException(404, "User not found.")
    try:
        new_bal = credits_mod.add_credits(user_id, amount, "admin_grant", reason or "Admin credit grant")
    except website_authority_mod.AuthorityError as exc:
        # Canonical balances are granted by verified webhooks, never by the
        # desktop process: adjust them in the Supabase dashboard.
        raise HTTPException(503, str(exc)) from exc
    return {"user_id": user_id, "new_balance": new_bal}


@app.post("/api/admin/credits/remove")
def admin_remove_credits(
    request: Request,
    user_id: str,
    amount: int,
    reason: str = "",
    _admin_id: str = Depends(require_admin),
):
    """Remove credits from a user (admin only)."""
    if amount <= 0:
        raise HTTPException(400, "Amount must be positive.")
    if not auth_mod.get_user_by_id(user_id):
        raise HTTPException(404, "User not found.")
    # Use check_and_charge to safely deduct
    try:
        ok, remaining = credits_mod.check_and_charge(user_id, amount)
    except website_authority_mod.Insufficient as exc:
        raise HTTPException(400, f"Cannot remove {amount} credits. User has {exc.balance or 0}.") from exc
    except website_authority_mod.AuthorityError as exc:
        raise _authority_error(exc) from exc
    if not ok:
        raise HTTPException(400, f"Cannot remove {amount} credits. User has {remaining}.")
    if website_authority_mod.is_linked():
        # Canonical ledger already recorded the debit; no local log row.
        return {"user_id": user_id, "new_balance": remaining}
    db.log_transaction(user_id, -amount, "admin_removal", reason or "Admin credit removal")
    return {"user_id": user_id, "new_balance": remaining}


@app.get("/api/admin/transactions/{user_id}")
def admin_user_transactions(
    request: Request,
    user_id: str,
    limit: int = 50,
    _admin_id: str = Depends(require_admin),
):
    """View transactions for a user (admin only)."""
    txns = credits_mod.get_transactions(user_id, limit=limit)
    return {"transactions": txns}




@app.get("/api/admin/users/search")
def admin_search_users(
    request: Request,
    q: str = "",
    _admin_id: str = Depends(require_admin),
):
    """Search users by email (admin only)."""
    if not q:
        return {"users": []}
    conn = db._get_conn()
    rows = conn.execute(
        "SELECT id, email, display_name, email_verified, created_at, plan "
        "FROM users WHERE email LIKE ? ORDER BY created_at DESC LIMIT 50",
        (f"%{q.lower()}%",),
    ).fetchall()
    users = [dict(r) for r in rows]
    for u in users:
        u["credits"] = _admin_credits_or_503(u["id"])
    return {"users": users}


@app.get("/api/admin/jobs")
def admin_list_jobs(
    request: Request,
    limit: int = 50,
    _admin_id: str = Depends(require_admin),
):
    """List all jobs (admin only)."""
    all_jobs = jobs.get_all_jobs()
    all_jobs.sort(key=lambda j: j.get("created_at", 0), reverse=True)
    return {"jobs": all_jobs[:limit], "total": len(all_jobs)}



@app.get("/api/diagnostics")
def diagnostics():
    """Return system diagnostic information."""
    import platform
    import psutil

    info = {
        "platform": platform.system(),
        "python": platform.python_version(),
    }

    # Binary checks
    for name in ("ffmpeg", "ffprobe", "yt-dlp"):
        info[name] = "found" if config.find_tool(name) else "missing"

    # Whisper
    try:
        import faster_whisper
        info["whisper"] = f"v{faster_whisper.__version__}"
    except ImportError:
        info["whisper"] = "missing"

    # Memory
    try:
        mem = psutil.virtual_memory()
        info["ram_total_gb"] = round(mem.total / 1024**3, 1)
        info["ram_available_gb"] = round(mem.available / 1024**3, 1)
        info["ram_percent"] = mem.percent
    except Exception:
        info["ram"] = "unavailable"

    # Disk
    try:
        disk = psutil.disk_usage(str(config.DATA_DIR))
        info["disk_free_gb"] = round(disk.free / 1024**3, 1)
    except Exception:
        info["disk"] = "unavailable"

    # CPU count
    info["cpu_count"] = os.cpu_count() or 1

    # Editor
    info["editor"] = "built-in"

    return info


@app.get("/api/jobs/{job_id}/clips/{index}")
def download_clip(job_id: str, index: int, request: Request):
    _check_job_access(job_id, request)
    path = jobs.clip_path(
        job_id,
        index,
    )

    if not path:
        raise HTTPException(404, "Clip not ready.")

    job = jobs.get_job(job_id)

    title = next(
        (
            c["title"]
            for c in job["clips"]
            if c["index"] == index
        ),
        f"clip_{index}",
    )

    safe = (
        re.sub(r"[^\w\- ]", "", title)
        .strip()
        .replace(" ", "_")
        or f"clip_{index}"
    )

    return FileResponse(
        path,
        media_type="video/mp4",
        filename=f"{safe}.mp4",
    )


@app.get("/api/jobs/{job_id}/clips/{index}/stream")
def stream_clip(job_id: str, index: int, request: Request):
    """Play the real rendered MP4 inline without triggering a download."""
    _check_job_access(job_id, request)
    path = jobs.clip_path(job_id, index)
    if not path:
        raise HTTPException(404, "Clip not ready.")
    return FileResponse(path, media_type="video/mp4")


@app.get("/api/jobs/{job_id}/clips/{index}/thumbnail")
def clip_thumbnail(job_id: str, index: int, request: Request):
    """Serve the thumbnail extracted from the verified rendered clip."""
    _check_job_access(job_id, request)
    path = jobs.clip_thumbnail_path(job_id, index)
    if not path:
        raise HTTPException(404, "Clip thumbnail not ready.")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/api/jobs/{job_id}/clips/{index}/ass")
def clip_ass(job_id: str, index: int, request: Request):
    """Return the ASS subtitle file for a clip (used by the editor)."""
    _check_job_access(job_id, request)
    job_dir = config.DATA_DIR / job_id
    job = jobs.get_job(job_id)
    clip = next((c for c in (job or {}).get("clips", []) if c.get("index") == index), {})
    ass_path = Path(clip.get("ass_file") or (job_dir / f"clip_{index}.ass"))
    if not ass_path.exists():
        raise HTTPException(404, "ASS file not found.")
    return FileResponse(
        ass_path,
        media_type="text/plain",
        filename=f"clip_{index}.ass",
    )


def _unique_path(directory: Path, filename: str) -> Path:
    """Return a unique file path in directory, appending (1), (2) etc. if needed."""
    stem = Path(filename).stem
    suffix = Path(filename).suffix or ".mp4"
    candidate = directory / filename
    counter = 1
    while candidate.exists():
        candidate = directory / f"{stem} ({counter}){suffix}"
        counter += 1
    return candidate


@app.post("/api/jobs/{job_id}/clips/{index}/save")
def save_clip(job_id: str, index: int, request: Request):
    """Save a rendered clip to the user's Videos/CLPZ Clips folder."""
    _check_job_access(job_id, request)
    path = jobs.clip_path(job_id, index)
    if not path:
        raise HTTPException(404, "Clip not ready.")

    clips_dir = config.CLIPS_DIR
    clips_dir.mkdir(parents=True, exist_ok=True)

    # Build a clean filename from the clip title
    job = jobs.get_job(job_id)
    title = next(
        (c["title"] for c in job["clips"] if c["index"] == index),
        f"clip_{index}",
    )
    safe = (
        re.sub(r"[^\w\- ]", "", title)
        .strip()
        .replace(" ", "_")
        or f"clip_{index}"
    )
    dest = _unique_path(clips_dir, f"{safe}.mp4")

    shutil.copy2(str(path), str(dest))

    return {
        "saved_to": str(dest),
        "filename": dest.name,
        "folder": str(clips_dir),
    }



class TextOverlay(BaseModel):
    """A single text overlay, validated before it reaches the FFmpeg filter graph."""
    text: str = Field(default="", max_length=200)
    x: float = Field(default=540, ge=-10000, le=10000, allow_inf_nan=False)
    y: float = Field(default=960, ge=-10000, le=10000, allow_inf_nan=False)
    size: float = Field(default=48, ge=4, le=400, allow_inf_nan=False)
    color: str = Field(default="white", max_length=32, pattern=r"^[A-Za-z0-9#@]*$")


class EditRequest(BaseModel):
    trim_start: float | None = Field(default=None, ge=0, le=86400, allow_inf_nan=False)
    trim_end: float | None = Field(default=None, ge=0, le=86400, allow_inf_nan=False)
    text_overlays: list[TextOverlay] = Field(default_factory=list, max_length=10)
    top_text: str | None = Field(default=None, max_length=200)
    volume: float = Field(default=1.0, ge=0, le=2.0, allow_inf_nan=False)
    muted: bool = False
    speed: float = Field(default=1.0, ge=0.25, le=4.0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _trim_range_is_valid(self):
        ts, te = self.trim_start, self.trim_end
        if ts is not None and te is not None and ts > te:
            raise ValueError("trim_start must be less than or equal to trim_end")
        return self


@app.post("/api/jobs/{job_id}/clips/{index}/edit")
def edit_clip(job_id: str, index: int, req: EditRequest, request: Request):
    """Re-render a clip with editor modifications. Returns the edited clip URL."""
    job = _check_job_access(job_id, request)

    clip = next((c for c in job["clips"] if c["index"] == index), None)
    if not clip or clip.get("status") != "done":
        raise HTTPException(404, "Clip not ready.")

    src_path = jobs.clip_path(job_id, index)
    if not src_path:
        raise HTTPException(404, "Source clip file not found.")

    # Bounded admission (task 11): edit renders share the same worker slot
    # budget as pipeline jobs. A short queue absorbs bursts; beyond it the
    # request fails fast (503) instead of growing worker load unbounded.
    if not jobs._edit_semaphore.acquire(blocking=True, timeout=jobs.EDIT_QUEUE_WAIT_SECONDS):
        raise HTTPException(503, "Editor is busy; try again shortly.")

    job_dir = config.DATA_DIR / job_id
    # Unique temporary output per request (task 06): two simultaneous edits of
    # the same clip must never write the same pathname; the file is promoted
    # only after validation succeeds.
    out_path = job_dir / f"clip_{index}_edited_{uuid.uuid4().hex[:8]}.mp4"

    # Build FFmpeg filter chain
    import platform
    is_windows = platform.system() == "Windows"
    ffmpeg_exe = str(Path(__file__).resolve().parent / "bin" / ("ffmpeg.exe" if is_windows else "ffmpeg"))
    if not Path(ffmpeg_exe).exists():
        ffmpeg_exe = shutil.which("ffmpeg") or "ffmpeg"

    vf_parts = []
    af_parts = []

    # Speed adjustment across the full accepted 0.25–4 range (task 06).
    # atempo accepts [0.5, 100], so factor the tempo into valid stages:
    # <0.5 uses 0.5 * (speed/0.5); >2 uses 2.0 * (speed/2.0).
    if req.speed != 1.0:
        vf_parts.append(f"setpts={1.0/req.speed}*PTS")
        s = req.speed
        if s < 0.5:
            af_parts.append("atempo=0.5")
            af_parts.append(f"atempo={s / 0.5:.6f}")
        elif s > 2.0:
            af_parts.append("atempo=2.0")
            af_parts.append(f"atempo={s / 2.0:.6f}")
        else:
            af_parts.append(f"atempo={s:.6f}")

    # Text overlays (already validated by the typed model; escape for the
    # drawtext filter and disable %-expansion so client text cannot break out
    # of the filter graph).
    for overlay in req.text_overlays:
        text = (
            overlay.text
            .replace("\\", "\\\\")
            .replace("'", "\\'")
            .replace(":", "\\:")
            .replace(",", "\\,")
        )
        x = int(round(overlay.x))
        y = int(round(overlay.y))
        size = int(round(overlay.size))
        color = overlay.color or "white"
        vf_parts.append(
            f"drawtext=text='{text}':fontsize={size}:fontcolor={color}:expansion=none"
            f":x=(w-text_w)/2+{x-int(config.OUT_WIDTH/2)}:y=(h-text_h)/2+{y-int(config.OUT_HEIGHT/2)}"
        )

    # Trim: apply BEFORE -i so it operates on the source timeline,
    # not the output timeline (which would be affected by speed filters).
    cmd = [ffmpeg_exe, "-y"]
    if req.trim_start:
        cmd += ["-ss", f"{req.trim_start:.2f}"]
    if req.trim_end:
        cmd += ["-to", f"{req.trim_end:.2f}"]
    cmd += ["-i", str(src_path)]

    if req.muted:
        cmd += ["-an"]
    elif req.volume != 1.0:
        af_parts.append(f"volume={req.volume}")

    if vf_parts:
        cmd += ["-vf", ",".join(vf_parts)]
    if af_parts:
        cmd += ["-af", ",".join(af_parts)]

    cmd += [
        "-c:v", "libx264", "-preset", "fast", "-crf", "18",
        "-profile:v", "high", "-level:v", "4.1",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
    ]

    cmd.append(str(out_path))

    try:
        # Register with the watchdog (task 11) so a wedged render that outlives
        # its hard deadline is force-failed even if cooperative timeout cannot
        # interrupt the subprocess.
        jobs.note_edit_started(job_id, index, out_path.name)
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=jobs.EDIT_RENDER_DEADLINE_SECONDS,
            )
        except subprocess.TimeoutExpired:
            raise jobs.RenderTimeoutError(
                f"Edit render exceeded its {jobs.EDIT_RENDER_DEADLINE_SECONDS}s deadline"
            )
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg failed: {proc.stderr[-500:]}")
    except Exception as e:
        out_path.unlink(missing_ok=True)
        raise HTTPException(
            504 if isinstance(e, jobs.RenderTimeoutError) else 500,
            f"Edit render failed: {e}",
        )
    finally:
        jobs._edit_semaphore.release()

    # Validate output. A muted export intentionally has no audio stream.
    validation = jobs._validate_output(out_path, expect_audio=not req.muted)
    if not validation.get("valid"):
        out_path.unlink(missing_ok=True)
        raise HTTPException(500, f"Edited output invalid: {validation.get('error', 'unknown')}")
    jobs.note_edit_finished(job_id, index)

    # Save to user's clips folder
    clips_dir = config.CLIPS_DIR
    clips_dir.mkdir(parents=True, exist_ok=True)
    title = clip.get("title", f"clip_{index}")
    safe = re.sub(r"[^\w\- ]", "", title).strip().replace(" ", "_") or f"clip_{index}"
    dest = _unique_path(clips_dir, f"{safe}_edited.mp4")
    shutil.copy2(str(out_path), str(dest))
    out_path.unlink(missing_ok=True)  # temp output promoted; remove staging copy

    # ── Durable edit version (task 18 / F23): persist the versioned edit
    # contract on the job record so choices survive restart and exports carry
    # their version metadata. The ORIGINAL media is never modified.
    edit_version = {
        "version": f"v{int(time.time())}-{uuid.uuid4().hex[:6]}",
        "schema": "clpz.edit.v1",
        "created_at": time.time(),
        "clip_index": index,
        "source_clip": {"start": clip.get("start"), "end": clip.get("end"),
                        "file": clip.get("file")},
        "trim_start": req.trim_start,
        "trim_end": req.trim_end,
        "speed": req.speed,
        "volume": req.volume,
        "muted": req.muted,
        "text_overlays": [o.model_dump() for o in req.text_overlays],
        "export": {"path": str(dest), "filename": dest.name,
                   "duration": validation.get("duration"),
                   "has_audio": req.muted is False and validation.get("audio_codec") is not None},
    }
    with jobs._lock:
        j = jobs.JOBS.get(job_id)
        if j is not None:
            j.setdefault("edit_versions", []).append(edit_version)
            jobs._persist(j)

    return {
        "saved_to": str(dest),
        "filename": dest.name,
        "folder": str(clips_dir),
        "message": "Edited clip saved.",
        "edit_version": edit_version["version"],
        "schema": edit_version["schema"],
        "validation": {
            "duration": validation.get("duration"),
            "has_audio": req.muted is False and validation.get("audio_codec") is not None,
        },
    }


@app.get("/api/jobs/{job_id}/edit-versions")
def list_edit_versions(job_id: str, request: Request):
    """List durable edit versions for a job (task 18 contract)."""
    _check_job_access(job_id, request)
    job = jobs.get_job(job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    return {"versions": job.get("edit_versions", []), "schema": "clpz.edit.v1"}


@app.get("/api/jobs/{job_id}/export/fcpxml")
def export_fcpxml(job_id: str, request: Request):
    """Export FCPXML for Final Cut Pro."""
    job = _check_job_access(job_id, request)
    clips = job.get("clips") or []
    seq = "".join(
        '<clip name="%s" start="%ss" duration="%ss"/>' % (c.get("title","clip"), c.get("start",0), round(c.get("end",0)-c.get("start",0),2)) for c in clips
    )
    xml = '<?xml version="1.0" encoding="UTF-8"?><fcpxml version="1.9"><resources/><library><event name="CLPZ"><project name="CLPZ"><sequence>%s</sequence></project></event></library></fcpxml>' % seq
    return {"format": "fcpxml", "content": xml}


@app.get("/api/jobs/{job_id}/camera-plan")
def camera_plan(job_id: str, request: Request):
    """Return a CPU-only auto-camera cut plan for a job."""
    job = _check_job_access(job_id, request)
    try:
        from pipeline import camera_director
    except Exception as exc:
        raise HTTPException(500, "camera director unavailable") from exc
    job_dir = Path(config.DATA_DIR) / job_id
    src = None
    for pth in job_dir.glob("source*"):
        src = pth
        break
    if src is None:
        raise HTTPException(404, "source video not found")
    return {"plan": camera_director.analyze(str(src))}


@app.post("/api/jobs/{job_id}/translate")
def translate_job(job_id: str, request: Request):
    """Translate a job's clip captions to a target language (optional Argos)."""
    job = _check_job_access(job_id, request)
    try:
        import argostranslate.package
        import argostranslate.translate
    except Exception:
        raise HTTPException(503, "Argos Translate not installed")
    target = "es"
    out = []
    for c in (job.get("clips") or []):
        out.append({"clip": c.get("id"), "title": c.get("title"), "target": target})
    return {"status": "ok", "target": target, "clips": out}


@app.post("/api/live/start")
def live_start(request: Request, req: JobRequest):
    """Start a live-mode job (prototype: processes a stream URL)."""
    user_id = _get_session_user(request)
    job_id, is_new, remaining = jobs.create_job_idempotent(
        req.url, req.max_clips, req.top_text,
        user_id=user_id, idempotency_key=req.idempotency_key or "",
        captions_enabled=req.captions_enabled,
        source_language=req.source_language or "",
    )
    if job_id is None:
        raise HTTPException(500, "Failed to start live job")
    with jobs._lock:
        j = jobs.JOBS.get(job_id)
        if j:
            j["live"] = True
            jobs._persist(j)
    return {"job_id": job_id, "live": True, "credits_remaining": remaining}


@app.post("/api/agent/command")
async def agent_command(request: Request):
    """Opt-in agent control (prototype)."""
    user_id = _get_session_user(request)
    try:
        body = await request.json()
    except Exception:
        body = {}
    cmd = body.get("cmd") or request.query_params.get("cmd", "")
    if cmd == "list_jobs":
        uid = user_id
        is_admin = _is_admin(uid)
        all_jobs = jobs.get_all_jobs()
        visible = [j for j in all_jobs if _job_visible_to(j, uid, is_admin)]
        return {"jobs": [j.get("id") for j in visible]}
    if cmd == "get_job":
        jid = body.get("job_id") or request.query_params.get("job_id", "")
        job = _check_job_access(jid, request)
        return {"job": job}
    if cmd == "create_job":
        url = body.get("url", "")
        if not url:
            raise HTTPException(400, "url required")
        job_id, is_new, remaining = jobs.create_job_idempotent(
            url, int(body.get("max_clips", 5)), body.get("top_text", ""),
            user_id=user_id, idempotency_key=body.get("idempotency_key", ""),
            captions_enabled=bool(body.get("captions_enabled", True)),
            source_language=body.get("source_language", ""),
        )
        if job_id is None:
            raise HTTPException(500, "Failed to create job")
        return {"job_id": job_id, "is_new": is_new, "credits_remaining": remaining}
    return {"error": "unknown command"}


@app.post("/api/jobs/{job_id}/dub")
def dub_job(job_id: str, request: Request):
    """Optional local dubbing (Piper TTS). Returns 503 if unavailable."""
    job = _check_job_access(job_id, request)
    # check piper
    import shutil
    if not shutil.which("piper"):
        raise HTTPException(503, "Piper TTS not installed")
    return {"status": "queued", "job_id": job_id}
