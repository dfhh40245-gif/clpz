"""Canonical credit authority: website (Supabase) is the single source of truth.

The desktop backend spends/displays canonical credits through the website's
trusted device-token APIs; the local SQLite ledger is jobs/runtime only.
These tests run the REAL local stack against a stub website over REAL HTTP
(sockets, Bearer auth, atomic server-side balances), proving the desktop
contract: same identity, same balance, atomic charges, idempotent retries,
no-refund cancels, loud offline failure, zero local spending when linked.
"""
import json
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import requests as _requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import website_authority as wa  # noqa: E402
from tests.test_remediation import isolated_data  # noqa: F401  (fixture)


class _StubWebsite(BaseHTTPRequestHandler):
    """Faithful provider semantics: atomic balances, burn-once approvals,
    reference-bound idempotency keys, keyed refunds, live bucket balances."""
    balances: dict = {}
    buckets: dict = {}
    ledger: list = []
    approvals: dict = {}
    used_keys: set = set()
    revoked: set = set()
    consume_calls: int = 0
    lock = threading.Lock()

    @classmethod
    def _live(cls, email=None):
        """Displayed balance = current spendable total. Buckets overlay wins
        when present (expiry test); otherwise the plain balance (all other
        tests), mirroring stored-vs-live semantics."""
        import time as _time
        email = email or cls.account_email
        if email in cls.buckets:
            now = _time.time()
            return sum(b["amount"] for b in cls.buckets[email]
                       if b["amount"] > 0 and (
                           b["kind"] == "purchased" or b["expires"] is None
                           or b["expires"] > now))
        return cls.balances.get(email, 0)

    def log_message(self, *a):
        pass

    def _send(self, status, obj):
        body = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _bearer(self):
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return None
        token = auth[7:]
        with _StubWebsite.lock:
            if token in _StubWebsite.revoked:
                return None
            # Tokens are opaque to the stub; the linked user is fixed per test
            # via approved emails (single-user harness).
            return token if token.startswith("devicetoken-") else None

    def _read_json(self):
        try:
            return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        except ValueError:
            return None

    def do_POST(self):
        S = _StubWebsite
        if self.path == "/api/desktop-login/redeem":
            data = self._read_json()
            if data is None:
                return self._send(400, {"error": "bad json"})
            with S.lock:
                row = S.approvals.pop(data.get("state", ""), None)
            if not row:
                return self._send(401, {"error": "invalid"})
            host = f"http://127.0.0.1:{self.server.server_port}"
            return self._send(200, {"issuer": host, "email": row["email"],
                                   "device_token": row["token"]})
        token = self._bearer()
        if token is None:
            return self._send(401, {"error": "unauthorized"})
        if self.path == "/api/desktop/account":
            with S.lock:
                email = S.account_email
                return self._send(200, {
                    "email": email,
                    "display_name": S.account_name,
                    "credits": S._live(),
                    "subscription": None, "entitlements": []})
        data = self._read_json()
        if data is None:
            return self._send(400, {"error": "bad json"})
        if self.path == "/api/desktop/credits/consume":
            key, amount = data.get("idempotency_key", ""), data.get("amount", 0)
            ref = data.get("reason", "")
            if not key or not isinstance(amount, int) or amount < 1:
                return self._send(400, {"error": "bad request"})
            with S.lock:
                S.consume_calls += 1
                if S.drop_next_consume:
                    # Response-loss fault: the debit COMMITS, the reply dies.
                    S.drop_next_consume = False
                    email = S.account_email
                    S.balances[email] -= amount
                    S.used_keys.add(key)
                    S.ledger.append({"kind": "spend", "key": key, "ref": ref,
                                     "amount": -amount})
                    raise ConnectionError("response lost after commit")
                prior = next((e for e in S.ledger
                              if e["kind"] == "spend" and e["key"] == key), None)
                # Product contract: identical replays stay free (a retried
                # job never pays twice); a reused key for a DIFFERENT job
                # conflicts instead of comping it.
                if prior is not None:
                    if prior["ref"] != ref:
                        return self._send(409, {"error": "conflict"})
                    return self._send(200, {"ok": True, "balance": S.balances[S.account_email]})
                email = S.account_email
                if S.balances.get(email, 0) < amount:
                    return self._send(402, {"error": "insufficient", "balance": S.balances.get(email, 0)})
                S.balances[email] -= amount
                S.used_keys.add(key)
                S.ledger.append({"kind": "spend", "key": key, "ref": ref, "amount": -amount})
                return self._send(200, {"ok": True, "balance": S.balances[S.account_email]})
        if self.path == "/api/desktop/credits/refund":
            key, amount = data.get("idempotency_key", ""), data.get("amount", 0)
            ref = data.get("reference", "")
            if not key or not isinstance(amount, int) or amount < 1:
                return self._send(400, {"error": "bad request"})
            with S.lock:
                prior = next((e for e in S.ledger
                              if e["kind"] == "refund" and e["key"] == key), None)
                # Same identity (key+user+amount+reference) replays free;
                # any differing dimension conflicts (mirrors the SQL rule).
                if prior is not None:
                    if prior["ref"] != ref:
                        return self._send(409, {"error": "conflict"})
                    return self._send(200, {"ok": True, "balance": S.balances[S.account_email]})
                S.balances[S.account_email] = S.balances.get(S.account_email, 0) + amount
                S.used_keys.add(key)
                S.ledger.append({"kind": "refund", "key": key, "ref": ref,
                                 "amount": amount})
                return self._send(200, {"ok": True, "balance": S.balances[S.account_email]})
        return self._send(404, {"error": "nope"})

    def do_GET(self):
        S = _StubWebsite
        if self._bearer() is None:
            return self._send(401, {"error": "unauthorized"})
        if self.path == "/api/desktop/account":
            with S.lock:
                return self._send(200, {
                    "email": S.account_email, "display_name": S.account_name,
                    "credits": S._live(),
                    "subscription": None, "entitlements": []})
        if self.path.startswith("/api/desktop/credits/charged"):
            from urllib.parse import urlparse, parse_qs
            key = parse_qs(urlparse(self.path).query).get("key", [""])[0]
            with S.lock:
                row = next((e for e in S.ledger
                            if e["kind"] == "spend" and e["key"] == key), None)
            return self._send(200, {"reference": row["ref"] if row else None})
        if self.path.startswith("/api/desktop/credits/transactions"):
            with S.lock:
                txns = [{"amount": e["amount"],
                         "txn_type": ("spend" if e["amount"] < 0 else "refund"),
                         "description": e["key"], "external_ref": e["ref"]}
                        for e in S.ledger]
            return self._send(200, {"transactions": txns})
        return self._send(404, {"error": "nope"})

    def do_DELETE(self):
        S = _StubWebsite
        if self.path == "/api/desktop/device":
            token = (self.headers.get("Authorization", "") + " ")[7:].strip()
            with S.lock:
                S.revoked.add(token)
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "nope"})


@pytest.fixture
def stub_website(monkeypatch, isolated_data):
    _StubWebsite.balances = {}
    _StubWebsite.buckets = {}
    _StubWebsite.ledger = []
    _StubWebsite.approvals = {}
    _StubWebsite.used_keys = set()
    _StubWebsite.revoked = set()
    _StubWebsite.consume_calls = 0
    _StubWebsite.drop_next_consume = False
    _StubWebsite.account_email = "canon@example.com"
    _StubWebsite.account_name = "Canon User"
    srv = HTTPServer(("127.0.0.1", 0), _StubWebsite)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05},
                     daemon=True).start()
    monkeypatch.setenv("CLPZ_ACCOUNT_URL", f"http://127.0.0.1:{port}")
    yield srv
    srv.shutdown()


@pytest.fixture(autouse=True)
def _clean_jobs(monkeypatch):
    """Isolate the process-global worker/admission state (stubbed runs never
    release slots). Setup AND teardown so later files are unaffected."""
    import jobs as _jobs

    def scrub():
        _jobs.JOBS.clear()
        _jobs._cancel_events.clear()
        with _jobs._queue_lock:
            _jobs._admissions.clear()

    scrub()
    monkeypatch.setattr(_jobs, "_slots",
                        threading.Semaphore(_jobs.MAX_CONCURRENT_JOBS))
    yield
    scrub()


@pytest.fixture
def app_client(isolated_data, monkeypatch):
    """In-process local app bound to the isolated dir."""
    from fastapi.testclient import TestClient
    import main
    main.auth_rl.a.clear()
    token = main._capability.new_token()
    c = TestClient(main.app, base_url="http://127.0.0.1:8000", follow_redirects=True)
    c.headers.update({"X-CLPZ-Capability": token, "Host": "127.0.0.1:8000"})
    return c


def _link(app_client, stub_website, email="canon@example.com"):
    """Run the real handoff against the stub: mint -> approve -> poll."""
    state = app_client.post("/api/auth/device-link").json()["state"]
    token = f"devicetoken-{uuid.uuid4().hex}"
    _StubWebsite.approvals[state] = {"email": email, "token": token}
    r = app_client.post("/api/auth/device-link/poll", json={"state": state})
    assert r.status_code == 200 and r.json()["status"] == "ready", r.text[:200]
    assert wa.load_token() == token
    return state


def _local_ledger_rows():
    import sqlite3
    import database as db
    conn = sqlite3.connect(str(db._DB_PATH))
    try:
        return conn.execute("SELECT * FROM credit_transactions").fetchall()
    finally:
        conn.close()


@pytest.fixture(scope="module")
def tiny_mp4(tmp_path_factory):
    """Real 2 s clip (upload gate runs ffprobe)."""
    import shutil
    import subprocess
    d = tmp_path_factory.mktemp("canonmedia")
    out = d / "tiny.mp4"
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        cand = Path(__file__).resolve().parent.parent / "bin" / "ffmpeg.exe"
        ffmpeg = str(cand) if cand.exists() else None
    assert ffmpeg, "ffmpeg unavailable"
    subprocess.run([ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=navy:s=320x240:d=2:r=10",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                    "-c:a", "aac", "-shortest", str(out)],
                   capture_output=True, check=True, timeout=60)
    return out.read_bytes()


# ── identity + balance unity ───────────────────────────────────────────

def test_same_identity_and_balance_both_surfaces(app_client, stub_website):
    _StubWebsite.balances["canon@example.com"] = 7
    _link(app_client, stub_website)
    me = app_client.get("/api/auth/me").json()["user"]
    assert me["email"] == "canon@example.com"
    assert me["display_name"] == "Canon User"  # canonical, not a local guess
    assert me["credits"] == 7
    assert app_client.get("/api/credits/balance").json()["balance"] == 7
    txns = app_client.get("/api/credits/transactions").json()["transactions"]
    assert isinstance(txns, list)
    # Zero local money moved for a canonical user.
    assert _local_ledger_rows() == []


def test_forge_charges_canonical_once(app_client, stub_website, monkeypatch, tiny_mp4):
    import jobs as _jobs
    _StubWebsite.balances["canon@example.com"] = 5
    _link(app_client, stub_website)
    monkeypatch.setattr(_jobs, "_run", lambda jid: None)
    monkeypatch.setattr(_jobs, "start_uploaded_job", lambda *a, **k: None)
    files = {"file": ("c.mp4", tiny_mp4, "video/mp4")}
    r = app_client.post("/api/jobs/upload", files=files,
                        data={"max_clips": "1", "idempotency_key": "canon-forge-1"})
    assert r.status_code == 200, r.text[:200]
    assert _StubWebsite.balances["canon@example.com"] == 4
    assert _local_ledger_rows() == []
    # Same key replay: no second charge.
    files = {"file": ("c.mp4", tiny_mp4, "video/mp4")}
    r = app_client.post("/api/jobs/upload", files=files,
                        data={"max_clips": "1", "idempotency_key": "canon-forge-1"})
    assert r.status_code in (200, 409)
    assert _StubWebsite.balances["canon@example.com"] == 4


def test_canonical_forge_pair_and_concurrent_exact_one(app_client, stub_website, monkeypatch, tiny_mp4):
    """Sequential 200-then-402 plus true concurrency: N threads, 2 credits,
    same-distinct keys -> exactly 2 succeed, balance 0, never negative."""
    import jobs as _jobs
    import credits as _credits
    _StubWebsite.balances["canon@example.com"] = 3
    _link(app_client, stub_website)
    monkeypatch.setattr(_jobs, "_run", lambda jid: None)
    monkeypatch.setattr(_jobs, "start_uploaded_job", lambda *a, **k: None)
    files = {"file": ("s1.mp4", tiny_mp4, "video/mp4")}
    assert app_client.post("/api/jobs/upload", files=files,
                           data={"max_clips": "1", "idempotency_key": "seq-1"}).status_code == 200
    files = {"file": ("s2.mp4", tiny_mp4, "video/mp4")}
    assert app_client.post("/api/jobs/upload", files=files,
                           data={"max_clips": "1", "idempotency_key": "seq-2"}).status_code == 200
    assert _StubWebsite.balances["canon@example.com"] == 1
    # True concurrency against the canonical charge path (1 credit left).
    barrier = threading.Barrier(4)
    results = []

    def charge(i):
        barrier.wait()
        try:
            results.append(_credits.check_and_charge("canon-local-uid", 1,
                                                     related_id=f"conc-{i}"))
        except Exception as exc:  # noqa: BLE001
            results.append(exc)

    threads = [threading.Thread(target=charge, args=(i,)) for i in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    oks = [r for r in results if isinstance(r, tuple) and r[0]]
    assert len(oks) == 1, results
    assert _StubWebsite.balances["canon@example.com"] == 0
    assert _local_ledger_rows() == []


def test_retry_free_and_cancel_no_refund(app_client, stub_website, monkeypatch, tiny_mp4):
    import jobs as _jobs
    _StubWebsite.balances["canon@example.com"] = 3
    _link(app_client, stub_website)
    monkeypatch.setattr(_jobs, "_run", lambda jid: None)
    monkeypatch.setattr(_jobs, "start_uploaded_job", lambda *a, **k: None)
    files = {"file": ("r.mp4", tiny_mp4, "video/mp4")}
    jid = app_client.post("/api/jobs/upload", files=files,
                          data={"max_clips": "1", "idempotency_key": "rc-1"}).json()["job_id"]
    before = _StubWebsite.consume_calls
    # Force terminal error state, then retry: must not consume again.
    with _jobs._lock:
        _jobs.JOBS[jid]["stage"] = "error"
        _jobs.JOBS[jid]["error"] = "boom"
    # The (stubbed, never-running) worker would have retired the creation
    # admission when taking the job; release it so retry can re-acquire.
    _jobs._release_admission(jid)
    assert app_client.post(f"/api/jobs/{jid}/retry").status_code == 200
    assert _StubWebsite.consume_calls == before
    assert _StubWebsite.balances["canon@example.com"] == 2
    # Cancel path records no refund: balance untouched.
    with _jobs._lock:
        _jobs.JOBS[jid]["stage"] = "queued"
    assert app_client.post(f"/api/jobs/{jid}/cancel").status_code == 200
    assert _StubWebsite.balances["canon@example.com"] == 2


def test_offline_fails_closed_without_local_spend(app_client, stub_website, monkeypatch, tiny_mp4):
    import jobs as _jobs
    _StubWebsite.balances["canon@example.com"] = 9
    _link(app_client, stub_website)
    # Website disappears after linking: every canonical op must fail loudly,
    # and the local ledger must stay untouched.
    monkeypatch.setattr(wa.requests, "request",
                        lambda *a, **k: (_ for _ in ()).throw(
                            wa.requests.ConnectionError("down")))
    files = {"file": ("o.mp4", tiny_mp4, "video/mp4")}
    r = app_client.post("/api/jobs/upload", files=files,
                        data={"max_clips": "1", "idempotency_key": "off-1"})
    assert r.status_code == 503, r.status_code
    assert app_client.get("/api/credits/balance").status_code == 503
    assert _local_ledger_rows() == []
    assert _StubWebsite.balances["canon@example.com"] == 9


def test_forged_token_rejected(app_client, stub_website):
    _link(app_client, stub_website)
    # Well-shaped but unknown token (real DPAPI blob): the website 401s it.
    wa.store_token("f" * 43)
    r = app_client.get("/api/auth/me")
    assert r.status_code == 401, r.status_code


def test_logout_revokes_and_clears(app_client, stub_website):
    _link(app_client, stub_website)
    token = wa.load_token()
    assert token
    assert app_client.post("/api/auth/logout").status_code == 200
    assert wa.load_token() is None
    assert token in _StubWebsite.revoked
    assert app_client.get("/api/auth/me").status_code == 401


def test_same_key_different_reference_conflicts(app_client, stub_website):
    """Same key + same user + same amount + DIFFERENT job → Conflict
    (never a silent free ride for another job)."""
    import credits as _credits
    import website_authority as _wa
    _StubWebsite.balances["canon@example.com"] = 5
    _link(app_client, stub_website)
    assert _credits.check_and_charge("canon-local-uid", 1, related_id="job-A") == (True, 4)
    with __import__("pytest").raises(_wa.Conflict):
        _credits.check_and_charge("canon-local-uid", 1, related_id="job-B",
                                  idempotency_key="job-A")


def test_same_key_same_reference_replays_free(app_client, stub_website):
    """Same key + same job reference → free replay, single debit total."""
    import credits as _credits
    _StubWebsite.balances["canon@example.com"] = 5
    _link(app_client, stub_website)
    assert _credits.check_and_charge("canon-local-uid", 1, related_id="job-A",
                                     idempotency_key="rep-1") == (True, 4)
    assert _credits.check_and_charge("canon-local-uid", 1, related_id="job-A",
                                     idempotency_key="rep-1") == (True, 4)
    spends = [t for t in _StubWebsite.ledger if t["kind"] == "spend"]
    assert len(spends) == 1 and _StubWebsite.balances["canon@example.com"] == 4


def test_refund_without_key_rejected_and_concurrent_once(app_client, stub_website):
    """Unkeyed refunds are refused; ×10 concurrent same-key refunds grant once."""
    import threading
    import website_authority as _wa
    _StubWebsite.balances["canon@example.com"] = 0
    _link(app_client, stub_website)
    with __import__("pytest").raises(Exception):
        _wa.refund(5, "", reason="no key")
    assert _StubWebsite.balances["canon@example.com"] == 0
    barrier = threading.Barrier(10)
    results = []

    def refund():
        barrier.wait()
        try:
            results.append(_wa.refund(5, "race-refund-1",
                                      reason="BMP", reference="BMP"))
        except Exception as exc:  # noqa: BLE001
            results.append(exc)

    threads = [threading.Thread(target=refund) for _ in range(10)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not [r for r in results if isinstance(r, Exception)], results[:1]
    assert _StubWebsite.balances["canon@example.com"] == 5
    assert sum(1 for t in _StubWebsite.ledger if t["kind"] == "refund") == 1


def test_refund_same_key_different_reference_conflicts(app_client, stub_website):
    """Same refund key for a different reference conflicts (mirrors the 0006
    rule); the identical refund replays free."""
    import website_authority as _wa
    _StubWebsite.balances["canon@example.com"] = 0
    _link(app_client, stub_website)
    assert _wa.refund(5, "ref-k1", reason="r", reference="job-1") == 5
    assert _wa.refund(5, "ref-k1", reason="r", reference="job-1") == 5
    with __import__("pytest").raises(_wa.Conflict):
        _wa.refund(5, "ref-k1", reason="r", reference="job-2")
    assert _StubWebsite.balances["canon@example.com"] == 5
    assert sum(1 for t in _StubWebsite.ledger if t["kind"] == "refund") == 1


def test_expired_buckets_excluded_live(app_client, stub_website):
    """Stored 50 with an expired subscription bucket + 3 purchased shows 3
    on BOTH website (/me) and desktop (/balance): displayed == spendable."""
    import time as _time
    _StubWebsite.balances["canon@example.com"] = 50  # stale stored value
    _StubWebsite.buckets["canon@example.com"] = [
        {"kind": "subscription", "amount": 50, "expires": _time.time() - 3600},
        {"kind": "purchased", "amount": 3, "expires": None},
    ]
    _link(app_client, stub_website)
    assert app_client.get("/api/auth/me").json()["user"]["credits"] == 3
    assert app_client.get("/api/credits/balance").json()["balance"] == 3


def test_unlinked_prefers_local_and_never_touches_website(app_client, stub_website, monkeypatch):
    """Without a link, behavior is exactly the historical local ledger (dev/tests)."""
    calls = []
    orig = wa.requests.request

    def spy(*a, **k):
        calls.append(a)
        return orig(*a, **k)

    monkeypatch.setattr(wa.requests, "request", spy)
    s = app_client.post("/api/auth/signup",
                        json={"email": "local@example.com", "password": "localpass123"})
    assert s.status_code == 200
    assert s.json()["credits"] == 1
    assert calls == []


def test_charge_response_lost_refunds_proven_debit(app_client, stub_website, monkeypatch, tiny_mp4):
    """Committed-but-unconfirmed canonical charge is refunded (never leaked,
    never blindly granted): the was_charged probe proves the debit first."""
    import jobs as _jobs
    _StubWebsite.balances["canon@example.com"] = 4
    _link(app_client, stub_website)
    monkeypatch.setattr(_jobs, "_run", lambda jid: None)
    monkeypatch.setattr(_jobs, "start_uploaded_job", lambda *a, **k: None)
    _StubWebsite.drop_next_consume = True
    files = {"file": ("l.mp4", tiny_mp4, "video/mp4")}
    r = app_client.post("/api/jobs/upload", files=files,
                        data={"max_clips": "1", "idempotency_key": "lost-1"})
    assert r.status_code == 503, r.status_code
    # Proven debit refunded exactly once: balance whole again.
    assert _StubWebsite.balances["canon@example.com"] == 4
    assert _local_ledger_rows() == []
    # Retrying the same key for a NEW job id is a conflict (the key is bound
    # to the original job reference): the user retries via the retry
    # button (free, no consume call) or a fresh submission. Balance stays
    # whole and no second debit exists.
    _StubWebsite.drop_next_consume = False
    files = {"file": ("l.mp4", tiny_mp4, "video/mp4")}
    r = app_client.post("/api/jobs/upload", files=files,
                        data={"max_clips": "1", "idempotency_key": "lost-1"})
    assert r.status_code == 409, r.status_code
    assert _StubWebsite.balances["canon@example.com"] == 4
    spends = [t for t in _StubWebsite.ledger if t["kind"] == "spend"]
    assert len(spends) == 1, spends


def test_refunded_debit_resubmit_conflicts(app_client, stub_website, monkeypatch, tiny_mp4):
    """Refunded key resubmitted for a NEW job id conflicts (the key is bound
    to the original reference): no free ride, no second debit. The retry
    button stays the free path (no consume call)."""
    import jobs as _jobs
    _StubWebsite.balances["canon@example.com"] = 2
    _link(app_client, stub_website)
    monkeypatch.setattr(_jobs, "_run", lambda jid: None)
    monkeypatch.setattr(_jobs, "start_uploaded_job", lambda *a, **k: None)
    files = {"file": ("v.mp4", tiny_mp4, "video/mp4")}
    r = app_client.post("/api/jobs/upload", files=files,
                        data={"max_clips": "1", "idempotency_key": "void-1"})
    assert r.status_code == 200, r.text[:200]
    jid = r.json()["job_id"]
    assert _StubWebsite.balances["canon@example.com"] == 1
    # Pipeline failure refunds (canonical reversal, keyed to the job).
    import credits as _credits
    _credits.refund("canon-local-uid", 1, related_id=jid, reason="pipeline failed")
    assert _StubWebsite.balances["canon@example.com"] == 2
    # Same submission key for a NEW job id AFTER the local job mapping
    # lapses (e.g. the 24 h cleanup): 409, money whole, nothing new spent.
    import database as _db
    _db.delete_idempotency_jobs_by_job(jid)
    files = {"file": ("v.mp4", tiny_mp4, "video/mp4")}
    r = app_client.post("/api/jobs/upload", files=files,
                        data={"max_clips": "1", "idempotency_key": "void-1"})
    assert r.status_code == 409, r.status_code
    assert _StubWebsite.balances["canon@example.com"] == 2
    spends = [t for t in _StubWebsite.ledger if t["kind"] == "spend"]
    assert len(spends) == 1, spends


def test_unproven_charge_never_refunded(app_client, stub_website, monkeypatch, tiny_mp4):
    """was_charged False (nothing committed) → no refund row, no free money;
    the later retry still heals via replay."""
    import jobs as _jobs
    _StubWebsite.balances["canon@example.com"] = 4
    _link(app_client, stub_website)
    assert wa.was_charged("never-committed-key") is None
    refunds_before = [t for t in _StubWebsite.ledger if t["kind"] == "refund"]
    monkeypatch.setattr(_jobs, "_run", lambda jid: None)
    monkeypatch.setattr(_jobs, "start_uploaded_job", lambda *a, **k: None)
    files = {"file": ("u.mp4", tiny_mp4, "video/mp4")}
    r = app_client.post("/api/jobs/upload", files=files,
                        data={"max_clips": "1", "idempotency_key": "clean-1"})
    assert r.status_code == 200, r.text[:200]
    assert [t for t in _StubWebsite.ledger if t["kind"] == "refund"] == refunds_before
    assert _StubWebsite.balances["canon@example.com"] == 3


def test_same_key_concurrency_single_debit(app_client, stub_website):
    """N threads, SAME key, 1 credit: the canonical ledger holds exactly one
    spend row and the balance drops exactly once (provider-serialized)."""
    import credits as _credits
    _StubWebsite.balances["canon@example.com"] = 1
    _link(app_client, stub_website)
    barrier = threading.Barrier(6)
    results = []

    def charge():
        barrier.wait()
        try:
            results.append(_credits.check_and_charge("canon-local-uid", 1,
                                                     related_id="samekey-job"))
        except Exception as exc:  # noqa: BLE001
            results.append(exc)

    threads = [threading.Thread(target=charge) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not [r for r in results if isinstance(r, Exception)], results[:1]
    spends = [t for t in _StubWebsite.ledger
              if t["kind"] == "spend" and t["key"] == "samekey-job"]
    assert len(spends) == 1, spends
    assert _StubWebsite.balances["canon@example.com"] == 0
    assert _local_ledger_rows() == []
