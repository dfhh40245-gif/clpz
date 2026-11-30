# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
import os

ROOT = Path(SPECPATH).resolve().parent
PKG = ROOT / "packaging" / "out" / "CLPZ"

hiddenimports = [
    "webview", "webview.platforms.edgechromium", "webview.platforms.winforms",
    "main", "config", "auth", "credits", "jobs", "database", "capability",
    "cloud_identity", "desktop_handoff", "website_authority",
    "pipeline", "pipeline.analyzer", "pipeline.cutter", "pipeline.transcriber",
    "pipeline.downloader", "pipeline.captions", "pipeline.srt_parser",
    "fastapi", "uvicorn", "sqlalchemy",
]

a = Analysis(
    [str(ROOT / "desktop" / "frozen_launcher.py")],
    pathex=[str(ROOT / "desktop"), str(ROOT / "backend")],
    binaries=[],
    datas=[],
    hiddenimports=hiddenimports,
    hookspath=[],
    runtime_hooks=[],
    excludes=["boto3", "botocore", "tkinter", "matplotlib", "pytest"],
    noarchive=False,
)

# Include the whole assembled package directory as data
from PyInstaller.building.build_main import Analysis as _A
# Use Tree to collect package files
from PyInstaller.building.api import COLLECT  # noqa
# PyInstaller provides Tree helper
from PyInstaller.utils.hooks import collect_all  # noqa

# Add package tree manually
import os as _os
for root, dirs, files in _os.walk(PKG):
    for f in files:
        src = Path(root) / f
        rel = src.relative_to(PKG)
        a.datas.append((str(rel).replace("\\", "/"), str(src), "DATA"))

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="CLPZ",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    onefile=True,
)
