"""Desktop login handoff regression tests (owner-found circular-401 fix).

The logged-out bootstrap MUST work while logged out:
  mint (no session) -> system browser -> website approval ->
  poll burns approval server-to-server -> local session cookie.

Cases (owner's list): A browser-launch chain to a valid mint; D invalid id;
E expired; F replay; G session persistence; H logout. Website-claim and
already-logged-in website states are covered against a stub website over
real HTTP below; the production Vercel route still needs owner-side
verification (recorded in HANDOFF, not claimed here).
"""
import json
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import Mock

import pytest
import requests as _requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import auth as auth_mod  # noqa: E402
import database as db  # noqa: E402
import desktop_handoff as handoff  # noqa: E402
from tests.test_remediation import isolated_data  # noqa: F401  (fixture)


@pytest.fixture
def client(isolated_data, monkeypatch):
    """In-process API client (same process => monkeypatch controls all)."""
    from fastapi.testclient import TestClient
    import main
    main.auth_rl.a.clear()  # fresh rate-limit view per test (class covered elsewhere)
    token = main._capability.new_token()
    c = TestClient(main.app, base_url="http://127.0.0.1:8000",
                   follow_redirects=True)
    c.headers.update({"X-CLPZ-Capability": token, "Host": "127.0.0.1:8000"})
    monkeypatch.setenv("CLPZ_ACCOUNT_URL", "http://127.0.0.1:9")
    return c


def _web_ok(email="owner@example.com", token="t" * 64):
    origin = handoff.site_origin()
    return Mock(status_code=200,
                json=lambda: {"issuer": origin, "email": email, "device_token": token})


@pytest.fixture(autouse=True)
def _fake_canonical(monkeypatch):
    """Route website_authority HTTPS calls to an in-memory canonical store.

    These tests cover handoff MECHANICS (mint/poll/session); the canonical
    content contract (balances/identity end-to-end over sockets) lives in
    test_canonical_authority.py against a real-HTTP stub.
    """
    import website_authority as _wa
    state = {"balance": 1, "email": "owner@example.com", "name": "Owner"}

    def fake_request(method, url, *, headers=None, json=None, params=None,
                     timeout=None, allow_redirects=False):
        if url.endswith("/api/desktop/account"):
            return Mock(status_code=200, json=lambda: {
                "issuer": "fake", "email": state["email"],
                "display_name": state["name"], "credits": state["balance"],
                "subscription": None, "entitlements": []})
        if url.endswith("/api/desktop/device"):
            return Mock(status_code=200, json=lambda: {"ok": True})
        raise AssertionError(f"unexpected website call {method} {url}")

    monkeypatch.setattr(_wa.requests, "request", fake_request)
    return state


# ── db pending-link semantics ──────────────────────────────────────────

def test_mint_peek_consume_replay(isolated_data):
    state, ttl = db.create_desktop_link()
    assert len(state) >= 32 and ttl == db.DESKTOP_LINK_TTL_SECONDS
    assert db.peek_desktop_link(state) is True
    assert db.consume_desktop_link(state) is True
    assert db.peek_desktop_link(state) is False
    assert db.consume_desktop_link(state) is False  # replay rejected
    assert db.consume_desktop_link("nope") is False  # D invalid
    assert db.consume_desktop_link("") is False


def test_expired_link_rejected(isolated_data):
    state, _ = db.create_desktop_link()
    with db._write() as conn:
        conn.execute("UPDATE desktop_links SET expires_at = ? WHERE state = ?",
                     (0, state))
        conn.commit()
    assert db.peek_desktop_link(state) is False
    assert db.consume_desktop_link(state) is False  # E expired


def test_mints_are_unique(isolated_data):
    states = {db.create_desktop_link()[0] for _ in range(5)}
    assert len(states) == 5


# ── website verification unit ──────────────────────────────────────────

def test_redeem_approved_returns_email(monkeypatch):
    monkeypatch.setenv("CLPZ_ACCOUNT_URL", "http://127.0.0.1:3000")
    calls = []

    def     fake_post(url, *, json, timeout, allow_redirects):
        calls.append((url, json))
        origin = handoff.site_origin()
        return Mock(status_code=200,
                    json=lambda: {"issuer": origin, "email": "Owner@Example.com",
                                  "device_token": "d" * 64})

    monkeypatch.setattr(handoff.requests, "post", fake_post)
    assert handoff.redeem_with_website("st") == ("owner@example.com", "d" * 64)
    assert calls == [("http://127.0.0.1:3000/api/desktop-login/redeem",
                      {"state": "st"})]


def test_redeem_pending_is_not_approved(monkeypatch):
    monkeypatch.setenv("CLPZ_ACCOUNT_URL", "http://127.0.0.1:3000")
    monkeypatch.setattr(handoff.requests, "post",
                        lambda *a, **k: Mock(status_code=401, json=lambda: {}))
    with pytest.raises(handoff.HandoffNotApproved):
        handoff.redeem_with_website("st")


def test_redeem_transport_failure_is_unavailable(monkeypatch):
    monkeypatch.setenv("CLPZ_ACCOUNT_URL", "http://127.0.0.1:3000")

    def boom(*a, **k):
        raise _requests.ConnectionError("down")

    monkeypatch.setattr(handoff.requests, "post", boom)
    with pytest.raises(handoff.HandoffUnavailable):
        handoff.redeem_with_website("st")


@pytest.mark.parametrize("body", [
    {"issuer": "https://impostor.example", "email": "a@b.co", "device_token": "d" * 64},
    {"issuer": "http://127.0.0.1:3000"},  # no email/token
    {"issuer": "http://127.0.0.1:3000", "email": "not-an-email", "device_token": "d" * 64},
    {"issuer": "http://127.0.0.1:3000", "email": "a@b.co", "device_token": "short"},
    {"issuer": "http://127.0.0.1:3000", "email": "a@b.co"},  # no token
    {"issuer": "http://127.0.0.1:3000", "device_token": "d" * 64},  # no email
    {"issuer": "http://127.0.0.1:3000", "email": "a" * 300 + "@x.co", "device_token": "d" * 64},
    "not-a-dict",
])
def test_redeem_malformed_answer_is_unavailable(monkeypatch, body):
    monkeypatch.setenv("CLPZ_ACCOUNT_URL", "http://127.0.0.1:3000")
    if body == "not-a-dict":
        resp = Mock(status_code=200)
        resp.json = Mock(side_effect=ValueError("bad"))
    else:
        resp = Mock(status_code=200, json=lambda: body)
    monkeypatch.setattr(handoff.requests, "post", lambda *a, **k: resp)
    with pytest.raises(handoff.HandoffUnavailable):
        handoff.redeem_with_website("st")


def test_redeem_server_error_is_unavailable(monkeypatch):
    monkeypatch.setenv("CLPZ_ACCOUNT_URL", "http://127.0.0.1:3000")
    monkeypatch.setattr(handoff.requests, "post",
                        lambda *a, **k: Mock(status_code=503, json=lambda: {}))
    with pytest.raises(handoff.HandoffUnavailable):
        handoff.redeem_with_website("st")


@pytest.mark.parametrize("bad", ["http://evil.example/x", "https://h/p?q=1",
                                 "http://public.example", "ftp://x"])
def test_bad_site_origin_refuses(monkeypatch, bad):
    monkeypatch.setenv("CLPZ_ACCOUNT_URL", bad)
    with pytest.raises(handoff.HandoffUnavailable):
        handoff.site_origin()


# ── route level: the exact owner click path ────────────────────────────

def test_logged_out_mint_succeeds(client):
    """Case A (desktop side): logged-out mint returns a valid pending state —
    the request that 401'd before the fix."""
    anon = client  # no session cookie anywhere
    r = anon.post("/api/auth/device-link")
    assert r.status_code == 200, r.text[:200]
    body = r.json()
    assert len(body["state"]) >= 32 and body["expires_in"] > 0


def test_poll_pending_then_ready_sets_session(client, monkeypatch, _fake_canonical):
    monkeypatch.setattr(handoff.requests, "post",
                        lambda *a, **k: Mock(status_code=401, json=lambda: {}))
    r = client.post("/api/auth/device-link")
    state = r.json()["state"]
    r = client.post("/api/auth/device-link/poll", json={"state": state})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert client.get("/api/auth/me").status_code == 401  # still logged out

    _fake_canonical.update(email="newowner@example.com", name="New Owner", balance=1)
    monkeypatch.setattr(handoff.requests, "post",
                        lambda *a, **k: _web_ok("newowner@example.com"))
    r = client.post("/api/auth/device-link/poll", json={"state": state})
    assert r.status_code == 200, r.text[:200]
    assert r.json()["status"] == "ready"
    assert r.cookies.get("clpz_session"), "ready must set the session cookie"
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["user"]["email"] == "newowner@example.com"
    # Fresh handoff account receives the signup bonus (can actually use CLPZ).
    assert client.get("/api/credits/balance").json()["balance"] >= 1
    # G: the session persists on later calls (contract, not a restart).
    assert client.get("/api/auth/me").status_code == 200
    # F: replaying the same state after readiness is rejected.
    r = client.post("/api/auth/device-link/poll", json={"state": state})
    assert r.status_code == 401


def test_poll_invalid_expired_replayed_are_401(client, monkeypatch):
    monkeypatch.setattr(handoff.requests, "post",
                        lambda *a, **k: _web_ok())
    assert client.post("/api/auth/device-link/poll",
                       json={"state": "never-minted-state"}).status_code == 401
    assert client.post("/api/auth/device-link/poll",
                       json={"state": ""}).status_code in (401, 422)
    r = client.post("/api/auth/device-link")
    state = r.json()["state"]
    with db._write() as conn:
        conn.execute("UPDATE desktop_links SET expires_at = ? WHERE state = ?",
                     (0, state))
        conn.commit()
    assert client.post("/api/auth/device-link/poll",
                       json={"state": state}).status_code == 401


def test_poll_website_down_is_503_without_session(client, monkeypatch):
    def boom(*a, **k):
        raise _requests.ConnectionError("down")

    monkeypatch.setattr(handoff.requests, "post", boom)
    r = client.post("/api/auth/device-link")
    state = r.json()["state"]
    r = client.post("/api/auth/device-link/poll", json={"state": state})
    assert r.status_code == 503, r.status_code
    assert client.get("/api/auth/me").status_code == 401
    # The pending link SURVIVES the outage for a later retry.
    assert db.peek_desktop_link(state) is True


def test_h_logout_returns_to_logged_out(client, monkeypatch, _fake_canonical):
    _fake_canonical.update(email="leaver@example.com", name="Leaver", balance=1)
    monkeypatch.setattr(handoff.requests, "post",
                        lambda *a, **k: _web_ok("leaver@example.com"))
    state = client.post("/api/auth/device-link").json()["state"]
    assert client.post("/api/auth/device-link/poll",
                       json={"state": state}).status_code == 200
    assert client.get("/api/auth/me").status_code == 200
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401
    # Free local mode: forging no longer requires the account that logged out.
    assert client.post("/api/jobs", json={"url": "https://www.youtube.com/watch?v=x",
                                          "max_clips": 1}).status_code == 200


def test_existing_local_account_is_reused_not_duplicated(client, monkeypatch):
    import database as _db
    uid = uuid.uuid4().hex
    _db.create_user(uid, "returning@example.com", "h", "s")
    monkeypatch.setattr(handoff.requests, "post",
                        lambda *a, **k: _web_ok("returning@example.com"))
    state = client.post("/api/auth/device-link").json()["state"]
    r = client.post("/api/auth/device-link/poll", json={"state": state})
    assert r.status_code == 200
    assert r.json()["user"]["id"] == uid


# ── full chain over real HTTP against a stub website ───────────────────

class _StubWebsite(BaseHTTPRequestHandler):
    """Minimal emulation of the website claim/redeem contract.

    POST /claim {state} (pre-authenticated in the stub) approves it;
    POST /api/desktop-login/redeem {state} burns the approval exactly once.
    """
    store: dict = {}

    def log_message(self, *a):
        pass

    def _send(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._send(400, {"error": "bad json"})
        if self.path == "/claim":
            state = data.get("state", "")
            if len(state) < 16:
                return self._send(400, {"error": "bad state"})
            self.store[state] = {"email": "stubowner@example.com", "used": False,
                                 "expires": time.time() + 600}
            return self._send(200, {"ok": True})
        if self.path == "/api/desktop-login/redeem":
            row = self.store.get(data.get("state", ""))
            if not row or row["used"] or row["expires"] <= time.time():
                return self._send(401, {"error": "invalid"})
            row["used"] = True
            host = f"http://127.0.0.1:{self.server.server_port}"
            return self._send(200, {"issuer": host, "email": row["email"],
                                   "device_token": "d" * 64})
        return self._send(404, {"error": "nope"})


@pytest.fixture
def stub_website(monkeypatch):
    _StubWebsite.store = {}
    srv = HTTPServer(("127.0.0.1", 0), _StubWebsite)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05},
                         daemon=True)
    t.start()
    monkeypatch.setenv("CLPZ_ACCOUNT_URL", f"http://127.0.0.1:{port}")
    # desktop_handoff allows http ONLY for loopback: patch the redeem path.
    monkeypatch.setattr(handoff, "REDEEM_PATH", "/api/desktop-login/redeem")
    yield f"http://127.0.0.1:{port}"
    srv.shutdown()


def _stub_claim(base, state):
    r = _requests.post(base + "/claim", json={"state": state}, timeout=10)
    assert r.status_code == 200, r.text[:150]


def test_chain_website_claim_then_desktop_poll_over_http(client, stub_website):
    """End-to-end protocol: mint → website claim → poll pending→ready.

    Uses real sockets on both legs (desktop→local app, local→stub website).
    """
    state = client.post("/api/auth/device-link").json()["state"]
    # Website already-logged-in case (C): claim succeeds immediately.
    _stub_claim(stub_website, state)
    r = client.post("/api/auth/device-link/poll", json={"state": state})
    assert r.status_code == 200, r.text[:200]
    assert r.json()["status"] == "ready"
    assert r.cookies.get("clpz_session")
    # The stub-approved email maps to the local session user…
    assert r.json()["user"]["email"] == "stubowner@example.com"
    # …and the session is live (identity content itself is proven
    # canonically in test_canonical_authority.py).
    assert client.get("/api/auth/me").status_code == 200
    # Burned server-side: a second poll is rejected even though the stub
    # would still answer (local row consumed).
    r = client.post("/api/auth/device-link/poll", json={"state": state})
    assert r.status_code == 401


def test_chain_unclaimed_state_stays_pending(client, stub_website):
    """Website logged-out / never-claimed: poll stays pending, no session."""
    state = client.post("/api/auth/device-link").json()["state"]
    r = client.post("/api/auth/device-link/poll", json={"state": state})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert client.get("/api/auth/me").status_code == 401


def test_chain_replay_after_burn_rejected_by_website(client, stub_website):
    """An attacker replaying a burned state gets 401 from the website, which
    surfaces as pending locally (never a session) until local expiry."""
    state = client.post("/api/auth/device-link").json()["state"]
    _stub_claim(stub_website, state)
    # First burn happens out-of-band (simulating the race loser).
    r = _requests.post(stub_website + "/api/desktop-login/redeem",
                       json={"state": state}, timeout=10)
    assert r.status_code == 200
    # Desktop poll afterwards: website says used → pending, no session.
    r = client.post("/api/auth/device-link/poll", json={"state": state})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    assert client.get("/api/auth/me").status_code == 401


def test_repeated_handoffs_same_email_single_bonus(client, monkeypatch, _fake_canonical):
    """Credit-authority pin: two independent approvals for the same website
    email map to ONE local user with exactly ONE signup bonus — repeated
    Continue-in-browser flows can never farm credits. (Canonical bonus-once
    lives in Supabase trigger + test T6; this pins the local mapping.)"""
    import credits as _credits
    _fake_canonical.update(email="farmer@example.com", name="Farmer", balance=1)
    monkeypatch.setattr(handoff.requests, "post",
                        lambda *a, **k: _web_ok("farmer@example.com"))
    balances, uids = [], []
    for _ in range(2):
        state = client.post("/api/auth/device-link").json()["state"]
        r = client.post("/api/auth/device-link/poll", json={"state": state})
        assert r.status_code == 200 and r.json()["status"] == "ready"
        uids.append(r.json()["user"]["id"])
        balances.append(client.get("/api/credits/balance").json()["balance"])
        client.post("/api/auth/logout")
    assert uids[0] == uids[1], "same website email must map to one local user"
    assert balances == [_credits.SIGNUP_BONUS, _credits.SIGNUP_BONUS], balances