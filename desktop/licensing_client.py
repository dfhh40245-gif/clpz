"""Desktop licensing client — handles activation, local token verification,
and DPAPI-protected private key storage.

Runs inside the PyWebView desktop app. Communicates with the local FastAPI
backend for activation, then verifies tokens locally for offline use.
"""
from __future__ import annotations

import base64
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import requests
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives import serialization

log = logging.getLogger(__name__)

EMBEDDED_PUBLIC_KEY = ""

TOKEN_VERSION = 1
PRODUCT_ID = "clpz-desktop"


class LicenseError(Exception):
    def __init__(self, code: str, message: str):
        self.error_code = code
        self.user_message = message
        super().__init__(message)


class DeviceKeyManager:
    """Manages the device key pair with DPAPI protection on Windows."""

    def __init__(self, data_dir: Path):
        self._data_dir = data_dir
        self._key_path = data_dir / "device_key.bin"
        self._private_key: Ed25519PrivateKey | None = None
        self._public_key_b64: str | None = None

    def load_or_create(self) -> str:
        """Load existing device key or create a new one. Returns public key b64."""
        if self._key_path.exists():
            self._load_key()
        else:
            self._create_key()
        return self._public_key_b64

    def _create_key(self) -> None:
        self._private_key = Ed25519PrivateKey.generate()
        private_bytes = self._private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        public_bytes = self._private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        self._public_key_b64 = base64.b64encode(public_bytes).decode("ascii")
        encrypted = self._protect_key(private_bytes)
        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._key_path.write_bytes(encrypted)
        os.chmod(self._key_path, 0o600)

    def _load_key(self) -> None:
        encrypted = self._key_path.read_bytes()
        private_bytes = self._unprotect_key(encrypted)
        self._private_key = Ed25519PrivateKey.from_private_bytes(private_bytes)
        public_bytes = self._private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        self._public_key_b64 = base64.b64encode(public_bytes).decode("ascii")

    def _protect_key(self, data: bytes) -> bytes:
        if os.name == "nt":
            return self._dpapi_protect(data)
        return data

    def _unprotect_key(self, data: bytes) -> bytes:
        if os.name == "nt":
            return self._dpapi_unprotect(data)
        return data

    @staticmethod
    def _dpapi_protect(data: bytes) -> bytes:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char)),
            ]

        blob_in = DATA_BLOB(len(data), ctypes.create_string_buffer(data))
        blob_out = DATA_BLOB()

        if not ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(blob_in), None, None, None, None, 0,
            ctypes.byref(blob_out),
        ):
            raise LicenseError("DPAPI_ERROR", "Failed to protect device key.")

        result = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)
        return result

    @staticmethod
    def _dpapi_unprotect(data: bytes) -> bytes:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char)),
            ]

        blob_in = DATA_BLOB(len(data), ctypes.create_string_buffer(data))
        blob_out = DATA_BLOB()

        if not ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, 0,
            ctypes.byref(blob_out),
        ):
            raise LicenseError("DPAPI_ERROR", "Failed to unprotect device key.")

        result = ctypes.string_at(blob_out.pbData, blob_out.cbData)
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)
        return result

    @property
    def public_key_b64(self) -> str:
        if not self._public_key_b64:
            raise LicenseError("KEY_ERROR", "Device key not loaded.")
        return self._public_key_b64


class TokenStore:
    """Stores and verifies activation tokens."""

    def __init__(self, data_dir: Path, public_key_b64: str):
        self._token_path = data_dir / "license_token.txt"
        self._public_key_b64 = public_key_b64

    def save_token(self, token: str) -> None:
        self._token_path.write_text(token, encoding="utf-8")
        os.chmod(self._token_path, 0o600)

    def load_token(self) -> str | None:
        if not self._token_path.exists():
            return None
        return self._token_path.read_text(encoding="utf-8").strip()

    def verify_token(self, expected_device_key: str | None = None) -> dict[str, Any] | None:
        token = self.load_token()
        if not token:
            return None
        try:
            payload = verify_token_locally(token, self._public_key_b64)
            if expected_device_key and payload.get("device_key") != expected_device_key:
                return None
            return payload
        except Exception:
            return None

    def clear(self) -> None:
        if self._token_path.exists():
            self._token_path.unlink()


def verify_token_locally(token: str, public_key_b64: str) -> dict[str, Any]:
    """Verify an activation token locally using the embedded public key."""
    parts = token.split(".")
    if len(parts) != 3:
        raise LicenseError("TOKEN_INVALID", "License verification failed. Please reactivate.")

    header_b64, payload_b64, signature_b64 = parts

    header = json.loads(base64.urlsafe_b64decode(header_b64 + "=="))
    if header.get("alg") != "EdDSA" or header.get("typ") != "CLPZ-License":
        raise LicenseError("TOKEN_INVALID", "License verification failed. Please reactivate.")

    key_bytes = base64.urlsafe_b64decode(public_key_b64 + "==")
    public_key = Ed25519PublicKey.from_public_bytes(key_bytes)

    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    signature = base64.urlsafe_b64decode(signature_b64 + "==")
    public_key.verify(signature, signing_input)

    payload = json.loads(base64.urlsafe_b64decode(payload_b64 + "=="))

    for field in ("version", "license_id", "product", "device_key", "issued_at", "nonce"):
        if field not in payload:
            raise LicenseError("TOKEN_INVALID", "License verification failed. Please reactivate.")

    if payload["version"] != TOKEN_VERSION:
        raise LicenseError("TOKEN_INVALID", "License verification failed. Please reactivate.")
    if payload["product"] != PRODUCT_ID:
        raise LicenseError("TOKEN_INVALID", "License verification failed. Please reactivate.")

    return payload


class LicenseClient:
    """High-level licensing client for the desktop app."""

    def __init__(self, api_base: str, data_dir: Path, public_key_b64: str = EMBEDDED_PUBLIC_KEY):
        self._api_base = api_base.rstrip("/")
        self._device_keys = DeviceKeyManager(data_dir)
        self._token_store = TokenStore(data_dir, public_key_b64)
        self._session = requests.Session()

    def is_activated(self) -> bool:
        """Check if this device has a valid activation."""
        try:
            pub_key = self._device_keys.load_or_create()
            payload = self._token_store.verify_token(pub_key)
            return payload is not None
        except Exception:
            return False

    def activate(self, license_code: str) -> dict[str, Any]:
        """Activate with a license code."""
        pub_key = self._device_keys.load_or_create()
        try:
            resp = self._session.post(
                f"{self._api_base}/api/license/activate",
                json={"license_code": license_code, "device_public_key": pub_key},
                timeout=30,
            )
        except requests.RequestException as exc:
            raise LicenseError("NETWORK_ERROR", "Cannot reach activation server. Check your connection.") from exc

        if resp.status_code == 200:
            data = resp.json()
            token = data.get("activation_token", "")
            if token:
                self._token_store.save_token(token)
            return data

        try:
            error = resp.json().get("error", {})
            code = error.get("code", "SERVER_ERROR")
            message = error.get("message", "Activation failed.")
        except Exception:
            code = "SERVER_ERROR"
            message = f"Activation failed (HTTP {resp.status_code})."

        raise LicenseError(code, message)

    def deactivate(self, license_code: str) -> dict[str, Any]:
        """Deactivate this device."""
        try:
            resp = self._session.post(
                f"{self._api_base}/api/license/deactivate",
                json={"license_code": license_code},
                timeout=30,
            )
        except requests.RequestException as exc:
            raise LicenseError("NETWORK_ERROR", "Cannot reach server.") from exc

        if resp.status_code == 200:
            self._token_store.clear()
            return resp.json()

        try:
            error = resp.json().get("error", {})
            code = error.get("code", "SERVER_ERROR")
            message = error.get("message", "Deactivation failed.")
        except Exception:
            code = "SERVER_ERROR"
            message = f"Deactivation failed (HTTP {resp.status_code})."

        raise LicenseError(code, message)

    def get_license_info(self) -> dict[str, Any] | None:
        """Get license info if activated."""
        try:
            pub_key = self._device_keys.load_or_create()
            return self._token_store.verify_token(pub_key)
        except Exception:
            return None
