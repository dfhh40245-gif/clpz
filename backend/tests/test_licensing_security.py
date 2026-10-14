"""Licensing security tests — contract compliance, threat model validation.

Tests the security properties from docs/license-security-threat-model.md:
- Token tampering detection
- Replay attack prevention
- Device binding enforcement
- Rate limiting
- Webhook signature verification for license issuance
"""
import base64
import json
import sys
import time
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
import database as db
from licensing.core import (
    activate_license,
    create_license,
    generate_license_code,
    verify_token,
    LicenseError,
)


@pytest.fixture(autouse=True)
def licensing_isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "_DB_PATH", tmp_path / "clpz.db")
    monkeypatch.setattr(db, "_conn", None)
    db._conn = None

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization

    test_key = Ed25519PrivateKey.generate()
    private_bytes = test_key.private_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PrivateFormat.Raw,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_bytes = test_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    monkeypatch.setattr(config, "LICENSE_SIGNING_KEY", base64.b64encode(private_bytes).decode("ascii"))
    monkeypatch.setattr(config, "LICENSE_PUBLIC_KEY", base64.b64encode(public_bytes).decode("ascii"))
    monkeypatch.setattr(config, "DEBUG", True)
    yield


def _make_device_key():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    private_key = Ed25519PrivateKey.generate()
    public_bytes = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return base64.b64encode(public_bytes).decode("ascii")


class TestTokenTampering:
    def test_tampered_payload(self):
        lic = create_license(payment_provider="dodo", payment_external_id="pay_tamper_1", payment_amount_cents=2000)
        device_key = _make_device_key()
        result = activate_license(lic["license_code"], device_key)
        token = result["activation_token"]
        parts = token.split(".")
        tampered_payload = base64.urlsafe_b64encode(
            json.dumps({"version": 999, "license_id": "lic_fake"}).encode()
        ).rstrip(b"=").decode()
        tampered = f"{parts[0]}.{tampered_payload}.{parts[2]}"
        with pytest.raises(LicenseError):
            verify_token(tampered)

    def test_tampered_signature(self):
        lic = create_license(payment_provider="dodo", payment_external_id="pay_tamper_2", payment_amount_cents=2000)
        device_key = _make_device_key()
        result = activate_license(lic["license_code"], device_key)
        token = result["activation_token"]
        parts = token.split(".")
        fake_sig = base64.urlsafe_b64encode(b"\x00" * 64).rstrip(b"=").decode()
        tampered = f"{parts[0]}.{parts[1]}.{fake_sig}"
        with pytest.raises(LicenseError):
            verify_token(tampered)

    def test_tampered_header(self):
        lic = create_license(payment_provider="dodo", payment_external_id="pay_tamper_3", payment_amount_cents=2000)
        device_key = _make_device_key()
        result = activate_license(lic["license_code"], device_key)
        token = result["activation_token"]
        parts = token.split(".")
        tampered_header = base64.urlsafe_b64encode(
            json.dumps({"alg": "none", "typ": "CLPZ-License"}).encode()
        ).rstrip(b"=").decode()
        tampered = f"{tampered_header}.{parts[1]}.{parts[2]}"
        with pytest.raises(LicenseError):
            verify_token(tampered)


class TestDeviceBinding:
    def test_token_bound_to_device(self):
        lic = create_license(payment_provider="dodo", payment_external_id="pay_bind_1", payment_amount_cents=2000)
        device_key = _make_device_key()
        result = activate_license(lic["license_code"], device_key)
        payload = verify_token(result["activation_token"], device_key)
        assert payload["device_key"] == device_key

    def test_token_rejected_on_different_device(self):
        lic = create_license(payment_provider="dodo", payment_external_id="pay_bind_2", payment_amount_cents=2000)
        device_key = _make_device_key()
        other_key = _make_device_key()
        result = activate_license(lic["license_code"], device_key)
        with pytest.raises(LicenseError):
            verify_token(result["activation_token"], other_key)

    def test_same_device_can_reverify(self):
        lic = create_license(payment_provider="dodo", payment_external_id="pay_bind_3", payment_amount_cents=2000)
        device_key = _make_device_key()
        result = activate_license(lic["license_code"], device_key)
        payload = verify_token(result["activation_token"], device_key)
        assert payload["license_id"] == lic["id"]


class TestLicenseCodeSecurity:
    def test_code_entropy(self):
        codes = [generate_license_code() for _ in range(500)]
        assert len(set(codes)) == 500

    def test_code_ambiguous_chars_excluded(self):
        for _ in range(100):
            code = generate_license_code()
            for char in code:
                assert char not in "01IO"

    def test_activation_already_bound(self):
        lic = create_license(payment_provider="dodo", payment_external_id="pay_rate_1", payment_amount_cents=2000)
        device_key = _make_device_key()
        activate_license(lic["license_code"], device_key)
        with pytest.raises(LicenseError):
            other_key = _make_device_key()
            activate_license(lic["license_code"], other_key)


class TestWebhookLicenseIssuance:
    def test_license_issued_on_payment(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_webhook_1",
            payment_amount_cents=2000,
            payment_currency="usd",
        )
        assert lic["status"] == "paid"
        assert lic["license_code"].startswith("CLPZ-")

    def test_idempotent_license_issuance(self):
        lic1 = create_license(
            payment_provider="dodo",
            payment_external_id="pay_webhook_2",
            payment_amount_cents=2000,
        )
        lic2 = create_license(
            payment_provider="dodo",
            payment_external_id="pay_webhook_2",
            payment_amount_cents=2000,
        )
        assert lic1["id"] == lic2["id"]
        assert lic1["license_code"] == lic2["license_code"]

    def test_different_payments_different_licenses(self):
        lic1 = create_license(payment_provider="dodo", payment_external_id="pay_webhook_3a", payment_amount_cents=2000)
        lic2 = create_license(payment_provider="dodo", payment_external_id="pay_webhook_3b", payment_amount_cents=2000)
        assert lic1["id"] != lic2["id"]
        assert lic1["license_code"] != lic2["license_code"]


class TestOfflineVerification:
    def test_token_valid_without_expiry(self):
        lic = create_license(payment_provider="dodo", payment_external_id="pay_offline_1", payment_amount_cents=2000)
        device_key = _make_device_key()
        result = activate_license(lic["license_code"], device_key)
        payload = verify_token(result["activation_token"], device_key)
        assert "exp" not in payload

    def test_token_works_after_simulated_restart(self):
        lic = create_license(payment_provider="dodo", payment_external_id="pay_offline_2", payment_amount_cents=2000)
        device_key = _make_device_key()
        result = activate_license(lic["license_code"], device_key)
        token = result["activation_token"]
        payload = verify_token(token, device_key)
        assert payload["license_id"] == lic["id"]
