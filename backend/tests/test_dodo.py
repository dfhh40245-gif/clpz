"""Phase 6 — Dodo Payments webhook integration tests.

Invariants (mirroring the Gumroad contract, Dodo event model):
  - bad/missing signature, stale timestamp -> rejected
  - one verified payment.succeeded -> one record -> one grant
  - duplicate delivery -> idempotent no-op
  - refund reverses the original grant exactly once
  - unlinked buyer / blocked product / UNKNOWN event type -> recorded, 0 credits
  - live route: oversized body 413, bad signature 403, bad JSON 400,
    verified unknown-buyer delivery grants 0 and moves no balance

Vectors implement the documented Standard-Webhooks scheme
(dodo.py docstring); re-confirm against a live test-mode delivery during
sandbox acceptance before checkout opens.
"""
import base64
import hashlib
import hmac
import json
import sys
import time
import uuid
from pathlib import Path
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import database as db
import dodo
from tests.test_remediation import isolated_data  # reuse the temp-dir fixture

SECRET = "dodo-test-secret-raw"


def _email(prefix="dd"):
    return f"{prefix}_{uuid.uuid4().hex[:8]}@test.com"


def _mkuser(email=None):
    user = db.create_user(uuid.uuid4().hex, email or _email(), "hash", "salt",
                          display_name="Tester")
    return user["id"]


def _sign(body: bytes, wid: str, ts: int, secret: str = SECRET):
    signed = f"{wid}.{ts}.".encode() + body
    digest = base64.b64encode(hmac.new(secret.encode(), signed, hashlib.sha256).digest())
    return f"v1,{digest.decode()}"


def _hdrs(body: bytes, secret: str = SECRET, skew: int = 0):
    wid = "evt_%s" % uuid.uuid4().hex[:12]
    ts = int(time.time()) + skew
    return {"wid": wid, "ts": str(ts), "sig": _sign(body, wid, ts, secret)}


def _pay_payload(etype="payment.succeeded", pid=None, email=None,
                 product="clpz-pro", uid=None, amount=2900):
    data = {"payment_id": pid or f"pay_{uuid.uuid4().hex[:10]}",
            "product_id": product, "amount": amount, "currency": "usd",
            "customer": {"email": email or "buyer@test.com"},
            "metadata": {}}
    if uid:
        data["metadata"] = {"clpz_user_id": uid}
    return {"type": etype, "data": data}


def _verify(body, secret=SECRET, skew=0, now=None):
    h = _hdrs(body, secret, skew)
    return dodo.verify_signature(body, h["wid"], h["ts"], h["sig"],
                                 now=now if now is not None else int(time.time()))


# ── signature ──────────────────────────────────────────────────────────

def test_valid_signature_accepted(monkeypatch):
    monkeypatch.setenv("DODO_PAYMENTS_WEBHOOK_KEY", SECRET)
    monkeypatch.setattr(dodo.config, "DEBUG", False)
    assert _verify(b'{"a":1}') is True


def test_tampered_body_rejected(monkeypatch):
    monkeypatch.setenv("DODO_PAYMENTS_WEBHOOK_KEY", SECRET)
    monkeypatch.setattr(dodo.config, "DEBUG", False)
    body = b'{"a":1}'
    h = _hdrs(body)
    assert dodo.verify_signature(b'{"a":2}', h["wid"], h["ts"], h["sig"]) is False


def test_wrong_secret_rejected(monkeypatch):
    monkeypatch.setenv("DODO_PAYMENTS_WEBHOOK_KEY", SECRET)
    monkeypatch.setattr(dodo.config, "DEBUG", False)
    body = b'{"a":1}'
    h = _hdrs(body, secret="other-secret")
    assert dodo.verify_signature(body, h["wid"], h["ts"], h["sig"]) is False


def test_missing_headers_rejected(monkeypatch):
    monkeypatch.setenv("DODO_PAYMENTS_WEBHOOK_KEY", SECRET)
    monkeypatch.setattr(dodo.config, "DEBUG", False)
    assert dodo.verify_signature(b"{}", None, None, None) is False
    h = _hdrs(b"{}")
    assert dodo.verify_signature(b"{}", h["wid"], h["ts"], None) is False


def test_stale_timestamp_rejected(monkeypatch):
    monkeypatch.setenv("DODO_PAYMENTS_WEBHOOK_KEY", SECRET)
    monkeypatch.setattr(dodo.config, "DEBUG", False)
    assert _verify(b"{}", skew=-301) is False
    assert _verify(b"{}", skew=+301) is False
    assert _verify(b"{}", skew=-120) is True


def test_no_secret_fails_closed_outside_debug(monkeypatch):
    monkeypatch.delenv("DODO_PAYMENTS_WEBHOOK_KEY", raising=False)
    monkeypatch.setattr(dodo.config, "DEBUG", False)
    h = _hdrs(b"{}")
    assert dodo.verify_signature(b"{}", h["wid"], h["ts"], h["sig"]) is False
    monkeypatch.setattr(dodo.config, "DEBUG", True)
    assert dodo.verify_signature(b"{}", h["wid"], h["ts"], h["sig"]) is True


def test_whsec_prefix_secret_accepted(monkeypatch):
    raw = base64.b64encode(b"whsec-test-key").decode()
    monkeypatch.setenv("DODO_PAYMENTS_WEBHOOK_KEY", "whsec_" + raw)
    monkeypatch.setattr(dodo.config, "DEBUG", False)
    body = b'{"a":1}'
    wid, ts = "evt_x", int(time.time())
    signed = f"{wid}.{ts}.".encode() + body
    sig = "v1," + base64.b64encode(
        hmac.new(b"whsec-test-key", signed, hashlib.sha256).digest()).decode()
    assert dodo.verify_signature(body, wid, str(ts), sig) is True


# ── fulfillment ────────────────────────────────────────────────────────

def test_payment_grants_once(isolated_data, monkeypatch):
    monkeypatch.setenv("DODO_PRODUCT_IDS", "clpz-pro")
    monkeypatch.setenv("DODO_DEFAULT_CREDITS", "100")
    uid = _mkuser()
    payload = _pay_payload(email=db.get_user_by_id(uid)["email"])
    r1 = dodo.process_webhook(payload, event_uid="evt_dup1")
    assert r1["created"] is True and r1["credits"] == 100
    assert db.get_credit_balance(uid) == 100
    r2 = dodo.process_webhook(payload, event_uid="evt_dup1")
    assert r2["created"] is False and r2["credits"] == 0
    assert db.get_credit_balance(uid) == 100
    assert len(db.get_user_payments(uid)) == 1


def test_metadata_user_binding_without_email(isolated_data, monkeypatch):
    monkeypatch.setenv("DODO_PRODUCT_IDS", "clpz-pro")
    monkeypatch.setenv("DODO_DEFAULT_CREDITS", "100")
    uid = _mkuser()
    payload = _pay_payload(email="stranger@nowhere.test", uid=uid)
    r = dodo.process_webhook(payload, event_uid="evt_meta1")
    assert r["user_id"] == uid and r["credits"] == 100


def test_unlinked_buyer_grants_nothing(isolated_data, monkeypatch):
    monkeypatch.setenv("DODO_PRODUCT_IDS", "clpz-pro")
    r = dodo.process_webhook(_pay_payload(email="ghost@nowhere.test"),
                             event_uid="evt_ghost1")
    assert r["credits"] == 0 and r["user_id"] is None


def test_blocked_product_grants_nothing(isolated_data, monkeypatch):
    monkeypatch.setenv("DODO_PRODUCT_IDS", "clpz-pro")
    uid = _mkuser()
    payload = _pay_payload(email=db.get_user_by_id(uid)["email"],
                           product="evil-pack")
    r = dodo.process_webhook(payload, event_uid="evt_block1")
    assert r["credits"] == 0
    assert db.get_credit_balance(uid) == 0


def test_unknown_event_type_never_grants(isolated_data, monkeypatch):
    """A provider-side rename must fail closed, not mint credits."""
    monkeypatch.setenv("DODO_PRODUCT_IDS", "clpz-pro")
    uid = _mkuser()
    payload = _pay_payload(etype="super.deal.mega",
                           email=db.get_user_by_id(uid)["email"])
    r = dodo.process_webhook(payload, event_uid="evt_unk1")
    assert r["credits"] == 0
    assert db.get_credit_balance(uid) == 0


@pytest.mark.parametrize("etype,grants", [
    ("payment.succeeded", True),
    ("subscription.active", True),
    ("subscription.renewed", True),
    ("payment.failed", False),
    ("payment.processing", False),
    ("payment.cancelled", False),
    ("refund.succeeded", False),   # reversal path, covered separately
    ("refund.failed", False),      # failed refund changes nothing
    ("dispute.won", False),        # merchant keeps funds
    ("dispute.opened", False),
    ("subscription.cancelled", False),
    ("subscription.past_due", False),
    ("license_key.created", False),
    ("payout.success", False),
    ("payment.pre_succeeded", False),  # near-miss names never match
])
def test_event_taxonomy_grant_surface(isolated_data, monkeypatch, etype, grants):
    """Exact documented event types decide money movement — nothing else."""
    monkeypatch.setenv("DODO_PRODUCT_IDS", "clpz-pro")
    monkeypatch.setenv("DODO_DEFAULT_CREDITS", "100")
    uid = _mkuser()
    payload = _pay_payload(etype=etype, email=db.get_user_by_id(uid)["email"])
    r = dodo.process_webhook(payload, event_uid=f"evt-tax-{etype}")
    assert (r["credits"] > 0) == grants, (etype, r)
    assert db.get_credit_balance(uid) == (100 if grants else 0)


def test_refund_reverses_once(isolated_data, monkeypatch):
    monkeypatch.setenv("DODO_PRODUCT_IDS", "clpz-pro")
    monkeypatch.setenv("DODO_DEFAULT_CREDITS", "100")
    uid = _mkuser()
    email = db.get_user_by_id(uid)["email"]
    pid = f"pay_{uuid.uuid4().hex[:10]}"
    r = dodo.process_webhook(_pay_payload(etype="payment.succeeded", pid=pid,
                                          email=email), event_uid="evt_r1")
    assert r["credits"] == 100
    r = dodo.process_webhook(_pay_payload(etype="refund.succeeded", pid=pid,
                                          email=email), event_uid="evt_r2")
    assert r["credits"] == 0
    assert db.get_credit_balance(uid) == 0
    # Second refund delivery: still zero, never negative.
    r = dodo.process_webhook(_pay_payload(etype="refund.succeeded", pid=pid,
                                          email=email), event_uid="evt_r3")
    assert db.get_credit_balance(uid) == 0


def test_flat_payload_shape_tolerated(isolated_data, monkeypatch):
    monkeypatch.setenv("DODO_PRODUCT_IDS", "clpz-pro")
    monkeypatch.setenv("DODO_DEFAULT_CREDITS", "100")
    uid = _mkuser()
    flat = {"event": "payment.succeeded",
            "payment_id": f"pay_{uuid.uuid4().hex[:10]}",
            "product_id": "clpz-pro",
            "email": db.get_user_by_id(uid)["email"]}
    r = dodo.process_webhook(flat, event_uid="evt_flat1")
    assert r["credits"] == 100


# ── removed local HTTP surface ─────────────────────────────────────────
# The local /api/payments/dodo/* routes were deleted: Dodo can only reach
# the PUBLIC website, never a localhost backend, and the local keys were
# never configured — a local inbox would be dead surface and a split-brain
# hazard. Production fulfillment lives in website/app/api/dodo/* (covered
# by website/tests/cloud-contract.mjs). What covered the deleted routes:
#   test_route_rejects_* / test_route_verified_* (webhook gate) and
#   test_checkout_route_* (session creation) now live as website contract
#   tests + the module tests below, which are unchanged and still green.
# This fixture remains for potential in-process app checks.
@pytest.fixture
def client(isolated_data, monkeypatch):
    """In-process API client (same process => setenv controls the route)."""
    from fastapi.testclient import TestClient
    import main
    token = main._capability.new_token()
    c = TestClient(main.app, base_url="http://127.0.0.1:8000",
                   follow_redirects=True)
    c.headers.update({"X-CLPZ-Capability": token, "Host": "127.0.0.1:8000"})
    return c


# ── checkout sessions ──────────────────────────────────────────────────

def _checkout_env(monkeypatch, key="test-key-123"):
    monkeypatch.setenv("DODO_PAYMENTS_API_KEY", key)
    monkeypatch.setenv("DODO_PRODUCT_IDS", "pdt_pro,pdt_pack")
    monkeypatch.setenv("DODO_PAYMENTS_ENV", "test_mode")


def test_checkout_builds_docs_shaped_request(monkeypatch):
    import requests as _rq
    _checkout_env(monkeypatch)
    calls = []

    class Resp:
        status_code = 200

        @staticmethod
        def json():
            return {"checkout_url": "https://checkout.dodopayments.com/s/abc",
                    "session_id": "sess_1"}

    def fake_post(url, *, headers, json, timeout, allow_redirects):
        calls.append((url, headers, json))
        return Resp()

    monkeypatch.setattr(_rq, "post", fake_post)
    out = dodo.create_checkout_session("uid-1", "buyer@example.com", "pdt_pro",
                                       name="Buyer", return_url="https://site.example/ok")
    assert out["checkout_url"].startswith("https://checkout.dodopayments.com/")
    (url, headers, body), = calls
    assert url == "https://test.dodopayments.com/checkouts"
    assert headers["Authorization"] == "Bearer test-key-123"
    assert body["product_cart"] == [{"product_id": "pdt_pro", "quantity": 1}]
    assert body["customer"]["email"] == "buyer@example.com"
    assert body["metadata"] == {"clpz_user_id": "uid-1"}  # server-bound buyer
    assert body["return_url"] == "https://site.example/ok"


def test_checkout_requires_key_and_allowlisted_product(monkeypatch):
    monkeypatch.delenv("DODO_PAYMENTS_API_KEY", raising=False)
    monkeypatch.delenv("DODO_API_KEY", raising=False)
    monkeypatch.setenv("DODO_PRODUCT_IDS", "pdt_pro")
    with pytest.raises(dodo.CheckoutUnavailable):
        dodo.create_checkout_session("u", "e@x.co", "pdt_pro")
    monkeypatch.setenv("DODO_PAYMENTS_API_KEY", "k")
    monkeypatch.setenv("DODO_PRODUCT_IDS", "")
    with pytest.raises(dodo.CheckoutUnavailable):
        dodo.create_checkout_session("u", "e@x.co", "pdt_pro")
    monkeypatch.setenv("DODO_PRODUCT_IDS", "pdt_pro")
    with pytest.raises(dodo.CheckoutUnavailable):
        dodo.create_checkout_session("u", "e@x.co", "pdt_other")


@pytest.mark.parametrize("answer", [
    {"no_url": True},
    {"checkout_url": "http://checkout.dodopayments.com/s/x"},   # plain http
    {"checkout_url": "https://evil.example/s/x"},              # foreign host
    {"checkout_url": "javascript:alert(1)"},
])
def test_checkout_rejects_bad_provider_answer(monkeypatch, answer):
    import requests as _rq
    _checkout_env(monkeypatch)

    class Resp:
        status_code = 200

        @staticmethod
        def json():
            return answer

    monkeypatch.setattr(_rq, "post", lambda *a, **k: Resp())
    with pytest.raises(dodo.CheckoutUnavailable):
        dodo.create_checkout_session("u", "e@x.co", "pdt_pro")


def test_checkout_provider_outage_is_unavailable(monkeypatch):
    import requests as _rq
    _checkout_env(monkeypatch)

    def boom(*a, **k):
        raise _rq.ConnectionError("down")

    monkeypatch.setattr(_rq, "post", boom)
    with pytest.raises(dodo.CheckoutUnavailable):
        dodo.create_checkout_session("u", "e@x.co", "pdt_pro")
    monkeypatch.setattr(_rq, "post",
                        lambda *a, **k: Mock(status_code=500, json=lambda: {}))
    with pytest.raises(dodo.CheckoutUnavailable):
        dodo.create_checkout_session("u", "e@x.co", "pdt_pro")


# NOTE: test_checkout_route_binds_session_user and
# test_checkout_route_without_key_is_503 covered the deleted local checkout
# route; its contract (auth binding, allowlist, fail-closed) now lives in
# website/app/api/dodo/checkout/route.ts. The local dodo.py session builder
# above keeps equivalent unit coverage.


def test_duplicate_delivery_ten_times_grants_once(isolated_data, monkeypatch):
    """10 concurrent duplicate deliveries: exactly one grant, one row."""
    import threading
    monkeypatch.setenv("DODO_PRODUCT_IDS", "clpz-pro")
    monkeypatch.setenv("DODO_DEFAULT_CREDITS", "100")
    uid = _mkuser()
    payload = _pay_payload(etype="payment.succeeded",
                           email=db.get_user_by_id(uid)["email"])
    results, errors = [], []
    barrier = threading.Barrier(10)

    def deliver(i):
        try:
            barrier.wait()
            results.append(dodo.process_webhook(dict(payload), event_uid="evt_x10"))
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=deliver, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, errors[:1]
    assert sum(1 for r in results if r["created"]) == 1
    assert sum(r["credits"] for r in results) == 100
    assert db.get_credit_balance(uid) == 100
    assert len(db.get_user_payments(uid)) == 1
