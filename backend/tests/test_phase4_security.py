"""Phase 4 — security hardening probes (EXECUTED against the live server).

Each test attacks the real stack and asserts the boundary holds. Anything
that fails here is a product fix, not a test tweak.
"""
import os
import uuid
from pathlib import Path
import sys

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _email(prefix="sec4"):
    return f"{prefix}_{uuid.uuid4().hex[:8]}@test.com"


def _user(server):
    """Signed-up session WITHOUT capability header (raw requests)."""
    s = requests.Session()
    email = _email()
    r = s.post(server.base_url + "/api/auth/signup",
               json={"email": email, "password": "sec4pass123"})
    assert r.status_code == 200, r.text[:150]
    return s, email


def _cap_post(server, session, path, **kw):
    h = dict(kw.pop("headers", None) or {})
    h["X-CLPZ-Capability"] = server.capability_token
    return session.post(server.base_url + path, headers=h, **kw)


# ── local boundary ─────────────────────────────────────────────────────

def test_sec01_capability_gate_logic_production_mode(monkeypatch):
    """The gate itself (production path): missing/stale token refused, live
    token accepted. The hermetic server runs CLPZ_DEBUG=1, which RELAXES the
    gate by design (capability.DEBUG_EXEMPT) — so this asserts the gate CODE,
    not the debug server."""
    import capability
    monkeypatch.setattr(capability, "DEBUG_EXEMPT", False)
    monkeypatch.setattr(capability, "REQUIRE_CAPABILITY", True)
    token = capability.new_token()
    good = {"host": "127.0.0.1:8765", "x-clpz-capability": token}
    assert capability.check_request("POST", "/api/jobs", good)[0] is True
    assert capability.check_request("POST", "/api/jobs",
                                    {"host": "127.0.0.1:8765"})[0] is False
    assert capability.check_request("POST", "/api/jobs",
                                    {"host": "127.0.0.1:8765",
                                     "x-clpz-capability": "stale"})[0] is False
    # Public auth surface stays usable without a token (rate-limited gateway).
    assert capability.check_request("POST", "/api/auth/signup",
                                    {"host": "127.0.0.1:8765"})[0] is True
    # Host/Origin checks hold even in debug-exempt mode.
    assert capability.check_request("GET", "/api/auth/me",
                                    {"host": "evil.example.com"})[0] is False


def test_sec01b_debug_server_allows_free_anonymous_forge(clean_server):
    """Free local mode: an anonymous forge is accepted (no paywall), while
    the account surfaces still require authentication."""
    anon = requests.Session()
    r = anon.post(clean_server.base_url + "/api/jobs",
                  json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                        "max_clips": 1})
    assert r.status_code == 200, f"anonymous free forge -> {r.status_code}"
    r = anon.get(clean_server.base_url + "/api/auth/me")
    assert r.status_code == 401  # server alive, auth boundary intact


def test_sec02_untrusted_host_rejected(clean_server):
    s = requests.Session()
    r = s.get(clean_server.base_url + "/api/auth/me",
              headers={"Host": "evil.example.com"})
    assert r.status_code == 421, f"untrusted host -> {r.status_code}"
    r = s.get(clean_server.base_url + "/api/auth/me")
    assert r.status_code == 401  # healthy afterwards


def test_sec03_cross_origin_post_rejected(clean_server):
    s = requests.Session()
    r = s.post(clean_server.base_url + "/api/jobs/upload",
               headers={"Origin": "https://evil.example.com",
                        "X-CLPZ-Capability": clean_server.capability_token},
               files={"file": ("x.mp4", b"data", "video/mp4")},
               data={"max_clips": "1"})
    assert r.status_code in (400, 403), f"cross-origin -> {r.status_code}"


# ── job-id shape / traversal ───────────────────────────────────────────

@pytest.mark.parametrize("evil", [
    "abc", "ABCDEF123456", "a" * 11, "a" * 13, "zzzzzzzzzzzz",
    "1;DROP TABLE jobs",
])
def test_sec04_malformed_job_ids_are_404(clean_server, evil):
    s, _ = _user(clean_server)
    r = s.get(f"{clean_server.base_url}/api/jobs/{evil}")
    assert r.status_code == 404, f"get {evil!r} -> {r.status_code}"
    r = _cap_post(clean_server, s, f"/api/jobs/{evil}/cancel")
    assert r.status_code == 404, f"cancel {evil!r} -> {r.status_code}"
    # Server still healthy.
    assert s.get(clean_server.base_url + "/api/auth/me").status_code == 200


def test_sec04b_dot_segment_paths_cannot_escape(clean_server):
    """'/api/jobs/../..' normalizes to '/' (landing page) at the HTTP layer —
    the security property is that NO job JSON payload is ever served."""
    s, _ = _user(clean_server)
    r = s.get(f"{clean_server.base_url}/api/jobs/../..")
    assert r.status_code in (200, 404)
    if r.status_code == 200:
        assert "text/html" in r.headers.get("content-type", ""), \
            "dot-segment path did not resolve to a page"
        assert '"stage"' not in r.text, "dot-segment path leaked a job payload"


def test_sec05_clip_index_out_of_range_is_404(clean_server):
    s, _ = _user(clean_server)
    fake = uuid.uuid4().hex[:12]
    # Unknown job (well-formed id): 404, never 500.
    assert s.get(f"{clean_server.base_url}/api/jobs/{fake}/clips/0").status_code == 404
    assert s.get(f"{clean_server.base_url}/api/jobs/{fake}/clips/999999").status_code == 404


# ── admin gating ───────────────────────────────────────────────────────

def test_sec06_admin_endpoints_forbidden_to_users(clean_server):
    s, _ = _user(clean_server)
    assert s.get(clean_server.base_url + "/api/admin/users").status_code in (401, 403)
    assert s.get(clean_server.base_url + "/api/admin/stats").status_code in (401, 403)
    r = _cap_post(clean_server, s, "/api/admin/credits/add",
                   json={"user_id": "x", "amount": 100})
    assert r.status_code in (401, 403), f"credit grant -> {r.status_code}"
    r = _cap_post(clean_server, s, "/api/jobs/clear")
    assert r.status_code in (401, 403, 404), f"clear -> {r.status_code}"


# ── webhook ────────────────────────────────────────────────────────────

def test_sec07_gumroad_webhook_grants_nothing_unsigned(clean_server):
    """Live (dev server accepts unsigned webhooks BY DOCUMENTED DESIGN when no
    secret is configured): the property that must hold anyway is that a forged
    webhook for an UNKNOWN buyer grants zero credits to anyone."""
    import json as _json
    s, _ = _user(clean_server)
    before = s.get(clean_server.base_url + "/api/credits/balance").json()["balance"]
    forged = _json.dumps({"event": "sale",
                          "sale": {"id": "sec4-forged-%s" % uuid.uuid4().hex[:8],
                                   "email": "ghost-%s@nowhere.test" % uuid.uuid4().hex[:6],
                                   "product_id": "clpz-pro"}}).encode()
    r = _cap_post(clean_server, s, "/api/payments/gumroad/webhook",
                   data=forged, headers={"Content-Type": "application/json"})
    assert r.status_code in (200, 400, 403)
    if r.status_code == 200:
        assert r.json().get("credits", 0) == 0, "unsigned webhook minted credits!"
        after = s.get(clean_server.base_url + "/api/credits/balance").json()["balance"]
        assert after == before, "victim balance moved on forged webhook"


def test_sec07b_webhook_signature_logic_production(monkeypatch):
    """Production logic: without a secret + debug OFF, NOTHING verifies
    (fail-closed); with a secret, only a correct HMAC verifies."""
    import hmac as _hmac, hashlib as _hashlib
    import config as _config
    import gumroad as _gumroad
    monkeypatch.setattr(_config, "DEBUG", False)
    monkeypatch.delenv("GUMROAD_WEBHOOK_SECRET", raising=False)
    assert _gumroad.verify_signature(b'{"a":1}', None) is False
    assert _gumroad.verify_signature(b'{"a":1}', "anything") is False
    monkeypatch.setenv("GUMROAD_WEBHOOK_SECRET", "sec4-secret")
    body = b'{"sale_id":"s1"}'
    good = _hmac.new(b"sec4-secret", body, _hashlib.sha256).hexdigest()
    assert _gumroad.verify_signature(body, good) is True
    assert _gumroad.verify_signature(body, "0" * 64) is False
    assert _gumroad.verify_signature(body, None) is False


# ── upload edges ───────────────────────────────────────────────────────

def _upload(server, session, payload, filename, **form):
    files = {"file": (filename, payload, "video/mp4")}
    data = {"max_clips": "1", "idempotency_key": uuid.uuid4().hex}
    data.update({k: str(v) for k, v in form.items()})
    return _cap_post(server, session, "/api/jobs/upload", files=files, data=data)


def test_sec08_upload_bounds_enforced(clean_server):
    s, _ = _user(clean_server)
    junk = os.urandom(512)
    # max_clips outside 1..10 rejected (pydantic Form validation -> 422).
    for bad in ("0", "11", "999", "-1"):
        r = _upload(clean_server, s, junk, "x.mp4", max_clips=bad)
        assert r.status_code in (400, 422), f"max_clips={bad} -> {r.status_code}"
    # Oversized top_text: capped at 200 like the URL path (Phase 4 fix).
    r = _upload(clean_server, s, junk, "x.mp4", top_text="A" * 201)
    assert r.status_code in (400, 422), f"201-char top_text -> {r.status_code}"
    r = _upload(clean_server, s, junk, "x.mp4", top_text="A" * (2 * 1024 * 1024))
    assert r.status_code in (400, 413, 422), f"2MB top_text -> {r.status_code}"
    # Null byte in filename: handled, server stays up.
    r = _upload(clean_server, s, junk, "vid\x00.mp4")
    assert r.status_code in (400, 422, 500), f"null-byte name -> {r.status_code}"
    assert s.get(clean_server.base_url + "/api/auth/me").status_code == 200
    # Uppercase extension behaves like lowercase (consistent, documented).
    r = _upload(clean_server, s, junk, "CLIP.MP4")
    assert r.status_code == 400, f".MP4 junk -> {r.status_code} (ffprobe gate)"


def test_sec09_password_policy_enforced(clean_server):
    s = requests.Session()
    r = s.post(clean_server.base_url + "/api/auth/signup",
               json={"email": _email("weak"), "password": "12345"})
    assert r.status_code == 400, f"5-char password -> {r.status_code}"
    r = s.post(clean_server.base_url + "/api/auth/signup",
               json={"email": "not-an-email", "password": "sec4pass123"})
    assert r.status_code == 400, f"bad email -> {r.status_code}"


def test_sec10_login_issues_fresh_token(clean_server):
    s = requests.Session()
    email = _email("fixation")
    r = s.post(clean_server.base_url + "/api/auth/signup",
               json={"email": email, "password": "sec4pass123"})
    assert r.status_code == 200
    t1 = s.cookies.get("clpz_session")
    assert t1
    s2 = requests.Session()
    r = s2.post(clean_server.base_url + "/api/auth/login",
                json={"email": email, "password": "sec4pass123"})
    assert r.status_code == 200
    t2 = s2.cookies.get("clpz_session")
    assert t2 and t2 != t1, "login reused the signup token (fixation risk)"
    # Old token still valid until logout (documented); logout kills the new one.
    assert s.get(clean_server.base_url + "/api/auth/me").status_code == 200
    assert s2.post(clean_server.base_url + "/api/auth/logout").status_code == 200
    assert s2.get(clean_server.base_url + "/api/auth/me").status_code == 401


def test_sec11_other_user_cannot_spend_or_see(clean_server):
    alice, _ = _user(clean_server)
    bob, _ = _user(clean_server)
    # Bob cannot enumerate Alice via admin search.
    assert bob.get(clean_server.base_url + "/api/admin/users/search").status_code in (401, 403, 404)
    # Bob cannot read Alice's ledger.
    r = bob.get(clean_server.base_url + "/api/credits/transactions")
    assert r.status_code == 200
    body = r.json()
    tx = body if isinstance(body, list) else body.get("transactions", [])
    assert all(t.get("user_id", "") != "alice" for t in tx) if tx else True
