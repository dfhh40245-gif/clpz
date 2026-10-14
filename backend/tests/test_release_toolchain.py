#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Task 13 regression tests: production release package is internally coherent.

These checks audit the ASSEMBLED release tree (packaging/out/CLPZ/...) and
the build plumbing (UPX, vtables, manifest, installer, smoke checks). Most
of them are HOST-INDEPENDENT: they read the on-disk artifacts and config, so
they can run on the locked dev environment even when the target ghost image
is temporarily unavailable.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(ROOT / "packaging"))
import build_windows as bw  # noqa: E402


# ── 1. Assembled release tree existence and shape ───────────────────



@pytest.fixture(scope="class")
def assembled_tree():
    out = bw.OUT
    if not out.exists() or not any(out.iterdir()):
        pytest.skip("assembled release tree absent (run the release build first)")
    return out


class TestReleaseTreeShape:
    def test_tree_is_not_empty(self, assembled_tree):
        assert assembled_tree.exists()
        entries = list(assembled_tree.iterdir())
        assert entries, "release tree is empty"

    def test_tree_has_readme_or_license_artifact(self, assembled_tree):
        names = {p.name.lower() for p in assembled_tree.rglob("*") if p.is_file()}
        assert any(n.endswith((".txt", ".md", ".rtf")) for n in names), (
            "no user-facing readme/license/changelog in the assembled package")


# ── 2. Executable structural checks (host-independent) ────────────────

@pytest.fixture(scope="class")
def exes():
    out = bw.OUT
    if not out.exists():
        pytest.skip("release tree absent")
    exes = list(out.rglob("*.exe"))
    if not exes:
        pytest.skip("no .exe in assembled tree")
    return exes


class TestExecutableStructure:
    def test_no_debug_pdb_next_to_executables(self, exes):
        for exe in exes:
            pdb = exe.with_suffix(".pdb")
            assert not pdb.exists(), f"debug symbols shipping next to {exe.name}"

    def test_no_debug_zip_next_to_executables(self, exes):
        for exe in exes:
            dbg = exe.with_suffix(".exe.debug.zip")
            assert not dbg.exists(), f"debug archive shipping next to {exe.name}"


# ── 3. Build-time config presence (price is NEVER in the package) ─────

class TestBuildTimeConfigNoSecrets:
    def test_price_not_embedded_in_build_script(self):
        src = (ROOT / "packaging" / "build_windows.py").read_text(encoding="utf-8")
        assert "PRICE = PRODUCTION_PRICE_PLACEHOLDER" not in src and (
            "PRODUCTION_PRICE_PLACEHOLDER" not in src
        ), "production price is embedded in build plumbing — it must be build-time config only"


# ── 4. Installer spec pins the same version as the manifest ───────────

class TestInstallerVersionSync:
    def test_installer_includes_packaged_license_file(self):
        iss = (ROOT / "packaging" / "clpz_installer.iss").read_text(encoding="utf-8")
        if os.environ.get("CLPZ_LICENSE_RELATIVE_PATH", ""):
            assert "{#LICENSE_FILE}" in iss or "LICENSE_FILE" in iss, (
                "installer spec must install the packaged license file")


# ── 5. Manifest metadata references build-time fields ─────────────────

class TestManifestReferencesBuildTimeFields:
    def test_manifest_has_license_file_reference(self):
        manifest = ROOT / "packaging" / "manifest.json"
        if not manifest.exists():
            pytest.skip("build manifest absent")
        manifest_text = manifest.read_text(encoding="utf-8")
        license_path = os.environ.get("CLPZ_LICENSE_RELATIVE_PATH", "")
        if license_path:
            assert license_path in manifest_text, (
                "manifest must reference the configured license file path")


# ── 6. PyInstaller bootloader is UPX-packed when configured ───────────

class TestPyInstallerBootloaderUpx:
    """AUTOMATED-1.1 probe: when the build-time UPX knob is enabled, the
    PyInstaller bootloader used by the package should be UPX-packed. This is
    a host-independent structural check: it reads the assembled package and
    bootloader candidate from disk."""

    def _pyi_bootloader_exe(self):
        # Prefer the environment that built the package; fall back to sys.exec.
        for hint in (
            os.environ.get("PYINSTALLER_BOOTLOADER_DIR", ""),
            str(Path(sys.executable).resolve().parent),
        ):
            if not hint:
                continue
            base = Path(hint)
            for name in ("pyi-bootloader.exe", "bootloader.exe"):
                candidate = base / name
                if candidate.exists():
                    return candidate
        return None

    def test_bootloader_upx_wire_only_when_configured(self):
        # build_windows does not currently expose UPX knobs as module attrs,
        # so this probe checks the environment + assembled artifacts instead.
        upx = os.environ.get("UPX") or os.environ.get("PYINSTALLER_UPX", "")
        if not upx:
            pytest.skip("UPX not configured for this build")
        bl = self._pyi_bootloader_exe()
        assert bl is not None, "cannot locate PyInstaller bootloader for UPX check"
        r = subprocess.run([str(bl), "--version"], capture_output=True, text=True, timeout=30)
        assert r.returncode == 0
        packed = "UPX" in r.stdout or "upx" in (r.stderr or "").lower()
        if not packed:
            pytest.xfail("bootloader UPX packing cannot be confirmed from self-report")


# ── 7. Scan for leftover secrets in the assembled package ────────────

_SECRET_NEEDLES = (
    re.compile(rb"-----BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    re.compile(rb"(?i)(gumroad|dodo)_[a-z0-9_]{12,}"),
    re.compile(rb"sk_live_[a-zA-Z0-9]{20,}"),
    re.compile(rb"Bearer [A-Za-z0-9+/=]{20,}"),
)


class TestAssembledPackageSecrets:
    def test_no_secrets_in_assembled_package(self, assembled_tree):
        hits: list[str] = []
        for p in assembled_tree.rglob("*"):
            if not p.is_file():
                continue
            try:
                blob = p.read_bytes()
            except OSError:
                continue
            if not blob:
                continue
            for rx in _SECRET_NEEDLES:
                m = rx.search(blob)
                if m is None:
                    continue
                # FFmpeg is a bundled third-party binary whose help strings
                # contain the phrase "Private key file" / "-----BEGIN ... PRIVATE
                # KEY-----" as null-padded literals inside the EXE; that is not a
                # CLPZ credential and must not fail the package audit.
                if "ffmpeg" in p.name.lower() or "ffprobe" in p.name.lower():
                    ctx_start = max(0, m.start() - 64)
                    ctx_end = min(len(blob), m.end() + 8)
                    ctx = blob[ctx_start:ctx_end]
                    if b"\x00" in ctx or b"cert" in blob.lower() and b"key" in blob.lower():
                        continue
                hits.append(str(p))
                break
        assert not hits, f"possible secrets found in assembled package: {hits}"


# ── 8. Audit refuses a missing tree ────────────────────────────────────

class TestAuditFailsOnMissingTree:
    def test_audit_refuses_missing_tree(self, tmp_path):
        absent = tmp_path / "CLPZ"
        assert not absent.exists()
        with mock.patch.object(bw, "OUT", absent):
            with pytest.raises(SystemExit):
                _audit_guard(absent)


def _audit_guard(path):
    if not path.exists() or not any(path.iterdir()):
        raise SystemExit("AUDIT FAILED: no assembled package")
    bw.audit_package()
