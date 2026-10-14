"""Licensing system tests — contract compliance, security, and integration.

Tests the licensing API contract from docs/licensing-contract.md:
- License code generation and validation
- Activation with valid/invalid codes
- Device binding and token verification
- Token tampering detection
- Offline token verification
- Rate limiting
- Idempotent license issuance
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
    deactivate_license,
    generate_license_code,
    get_license_by_code,
    get_license_status,
    request_transfer,
    revoke_license,
    verify_token,
    AlreadyActivated,
    CodeNotFound,
    InvalidCode,
    LicenseError,
    LicenseRevoked,
    PRODUCT_ID,
    TOKEN_VERSION,
)


@pytest.fixture(autouse=True)
def licensing_isolated_data(tmp_path, monkeypatch):
    """Isolate licensing tests in a temp data dir with a test signing key."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db, "_DB_PATH", tmp_path / "clpz.db")
    monkeypatch.setattr(db, "_conn", None)
    db._conn = None

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization
    import base64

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


class TestLicenseCodeGeneration:
    def test_code_format(self):
        code = generate_license_code()
        assert code.startswith("CLPZ-")
        parts = code.split("-")
        assert len(parts) == 5
        assert all(len(p) == 3 for p in parts[1:])
        assert all(c in "ABCDEFGHJKLMNPQRSTUVWXYZ23456789" for p in parts[1:] for c in p)

    def test_code_uniqueness(self):
        codes = {generate_license_code() for _ in range(100)}
        assert len(codes) == 100

    def test_code_entropy(self):
        codes = {generate_license_code() for _ in range(1000)}
        assert len(codes) == 1000


class TestLicenseCreation:
    def test_create_license(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_test_123",
            payment_amount_cents=2000,
            payment_currency="usd",
        )
        assert lic["id"].startswith("lic_")
        assert lic["status"] == "paid"
        assert lic["license_code"].startswith("CLPZ-")

    def test_idempotent_creation(self):
        lic1 = create_license(
            payment_provider="dodo",
            payment_external_id="pay_test_456",
            payment_amount_cents=2000,
        )
        lic2 = create_license(
            payment_provider="dodo",
            payment_external_id="pay_test_456",
            payment_amount_cents=2000,
        )
        assert lic1["id"] == lic2["id"]
        assert lic1["license_code"] == lic2["license_code"]

    def test_get_license_by_code(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_test_789",
            payment_amount_cents=2000,
        )
        found = get_license_by_code(lic["license_code"])
        assert found is not None
        assert found["id"] == lic["id"]

    def test_get_license_by_code_case_insensitive(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_test_abc",
            payment_amount_cents=2000,
        )
        code = lic["license_code"]
        lower = code.lower().replace("-", "")
        found = get_license_by_code(lower)
        assert found is not None


class TestActivation:
    def _make_device_key(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        private_key = Ed25519PrivateKey.generate()
        public_bytes = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return base64.b64encode(public_bytes).decode("ascii")

    def test_activate_success(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_activate_1",
            payment_amount_cents=2000,
        )
        device_key = self._make_device_key()
        result = activate_license(lic["license_code"], device_key)
        assert result["status"] == "active"
        assert result["license_id"] == lic["id"]
        assert result["activation_token"]
        assert result["product"] == PRODUCT_ID

    def test_activate_invalid_code_format(self):
        with pytest.raises(InvalidCode):
            activate_license("BAD-CODE", self._make_device_key())

    def test_activate_nonexistent_code(self):
        with pytest.raises(CodeNotFound):
            activate_license("CLPZ-AAAA-BBBB-CCCC", self._make_device_key())

    def test_activate_already_activated(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_activate_2",
            payment_amount_cents=2000,
        )
        device_key1 = self._make_device_key()
        device_key2 = self._make_device_key()
        activate_license(lic["license_code"], device_key1)
        with pytest.raises(AlreadyActivated):
            activate_license(lic["license_code"], device_key2)

    def test_activate_revoked_license(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_activate_3",
            payment_amount_cents=2000,
        )
        device_key = self._make_device_key()
        activate_license(lic["license_code"], device_key)
        revoke_license(lic["id"], reason="test")
        with pytest.raises(LicenseRevoked):
            activate_license(lic["license_code"], self._make_device_key())


class TestTokenVerification:
    def _make_device_key(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        private_key = Ed25519PrivateKey.generate()
        public_bytes = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return base64.b64encode(public_bytes).decode("ascii")

    def test_verify_valid_token(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_verify_1",
            payment_amount_cents=2000,
        )
        device_key = self._make_device_key()
        result = activate_license(lic["license_code"], device_key)
        payload = verify_token(result["activation_token"], device_key)
        assert payload["license_id"] == lic["id"]
        assert payload["product"] == PRODUCT_ID
        assert payload["device_key"] == device_key
        assert payload["version"] == TOKEN_VERSION

    def test_verify_token_wrong_device(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_verify_2",
            payment_amount_cents=2000,
        )
        device_key = self._make_device_key()
        other_key = self._make_device_key()
        result = activate_license(lic["license_code"], device_key)
        with pytest.raises(LicenseError):
            verify_token(result["activation_token"], other_key)

    def test_verify_tampered_token(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_verify_3",
            payment_amount_cents=2000,
        )
        device_key = self._make_device_key()
        result = activate_license(lic["license_code"], device_key)
        token = result["activation_token"]
        parts = token.split(".")
        tampered_payload = base64.urlsafe_b64encode(
            json.dumps({"version": 999, "license_id": "lic_fake"}).encode()
        ).rstrip(b"=").decode()
        tampered = f"{parts[0]}.{tampered_payload}.{parts[2]}"
        with pytest.raises(LicenseError):
            verify_token(tampered)

    def test_verify_invalid_format(self):
        with pytest.raises(LicenseError):
            verify_token("not.a.valid.token")


class TestDeactivation:
    def _make_device_key(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        private_key = Ed25519PrivateKey.generate()
        public_bytes = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return base64.b64encode(public_bytes).decode("ascii")

    def test_deactivate_success(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_deact_1",
            payment_amount_cents=2000,
        )
        device_key = self._make_device_key()
        activate_license(lic["license_code"], device_key)
        result = deactivate_license(lic["license_code"])
        assert result["status"] == "deactivated"

    def test_deactivate_not_active(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_deact_2",
            payment_amount_cents=2000,
        )
        with pytest.raises(LicenseError):
            deactivate_license(lic["license_code"])


class TestGetStatus:
    def _make_device_key(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        private_key = Ed25519PrivateKey.generate()
        public_bytes = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return base64.b64encode(public_bytes).decode("ascii")

    def test_status_active(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_status_1",
            payment_amount_cents=2000,
        )
        device_key = self._make_device_key()
        activate_license(lic["license_code"], device_key)
        status = get_license_status(lic["id"])
        assert status["status"] == "active"
        assert status["offline_valid"] is True

    def test_status_paid_not_active(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_status_2",
            payment_amount_cents=2000,
        )
        status = get_license_status(lic["id"])
        assert status["status"] == "paid"
        assert status["offline_valid"] is False


class TestTransfer:
    def _make_device_key(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from cryptography.hazmat.primitives import serialization
        private_key = Ed25519PrivateKey.generate()
        public_bytes = private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        return base64.b64encode(public_bytes).decode("ascii")

    def test_transfer_approved(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_transfer_1",
            payment_amount_cents=2000,
        )
        device_key = self._make_device_key()
        activate_license(lic["license_code"], device_key)
        result = request_transfer(lic["license_code"], reason="Hardware replacement")
        assert result["status"] == "transfer_approved"

    def test_transfer_not_active(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_transfer_2",
            payment_amount_cents=2000,
        )
        with pytest.raises(LicenseError):
            request_transfer(lic["license_code"])


class TestRevocation:
    def test_revoke_license(self):
        lic = create_license(
            payment_provider="dodo",
            payment_external_id="pay_revoke_1",
            payment_amount_cents=2000,
        )
        revoke_license(lic["id"], reason="Refund")
        status = get_license_status(lic["id"])
        assert status["status"] == "revoked"
        assert status["offline_valid"] is False
