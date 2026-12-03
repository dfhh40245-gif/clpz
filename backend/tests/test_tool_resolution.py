"""Regression tests for bundled-tool resolution and launcher startup errors.

v1.0.15's installed build refused to start: the startup tool check looked for
``bin/`` next to the frozen server (inside the PyInstaller payload) while the
binaries ship at ``<install>/bin``. The launcher then turned that into an
``UnboundLocalError`` on ``closing``, hiding the real message.
"""
from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path

import pytest

import config

ROOT = Path(__file__).resolve().parents[2]


def _make_install(tmp_path):
    """Create the installed layout: <install>/clpz_server/exe + <install>/bin."""
    install = tmp_path / "CLPZ"
    (install / "bin").mkdir(parents=True)
    (install / "clpz_server").mkdir()
    exe = install / "clpz_server" / "clpz_server.exe"
    exe.write_bytes(b"")
    tool = "yt-dlp.exe" if sys.platform == "win32" else "yt-dlp"
    (install / "bin" / tool).write_bytes(b"")
    return install, exe, tool


def _simulate_frozen(monkeypatch, exe):
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)


def test_find_tool_reads_install_root_bin(tmp_path, monkeypatch):
    install, exe, tool = _make_install(tmp_path)
    _simulate_frozen(monkeypatch, exe)
    assert config.find_tool("yt-dlp") == str(install / "bin" / tool)


def test_tools_bin_dir_is_install_root_bin(tmp_path, monkeypatch):
    install, exe, _ = _make_install(tmp_path)
    _simulate_frozen(monkeypatch, exe)
    assert config.tools_bin_dir() == install / "bin"


def test_find_tool_falls_back_to_path(monkeypatch):
    # No bundled directory at all (the checkout ships backend/bin, so stub the
    # candidate list rather than relying on the machine's layout).
    monkeypatch.setattr(config, "_tools_bin_dirs", lambda: [])
    monkeypatch.setattr("shutil.which", lambda name: f"/usr/local/bin/{name}")
    assert config.find_tool("ffmpeg") == "/usr/local/bin/ffmpeg"


def _load_launcher():
    path = ROOT / "desktop" / "frozen_launcher.py"
    spec = importlib.util.spec_from_file_location("clpz_frozen_launcher", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_startup_failure_hint_quotes_backend_log(tmp_path):
    launcher = _load_launcher()
    (tmp_path / "launcher.log").write_text(
        "[launcher] starting ['clpz_server.exe']\n"
        "Missing required tools on this machine: yt-dlp.\n",
        encoding="utf-8",
    )
    hint = launcher._startup_failure_hint(tmp_path)
    assert "Missing required tools" in hint
    assert launcher._startup_failure_hint(tmp_path / "nope") == ""


def test_failed_startup_raises_runtime_error_not_unbound_local(tmp_path, monkeypatch):
    """The reported crash: RuntimeError masked by UnboundLocalError."""
    launcher = _load_launcher()
    monkeypatch.setitem(sys.modules, "webview", types.ModuleType("webview"))
    monkeypatch.setattr(launcher, "_data_dir", lambda base: tmp_path)
    monkeypatch.setattr(launcher, "_free_port", lambda preferred: 8765)
    monkeypatch.setattr(launcher, "_wait_ready", lambda port, timeout=60.0: False)
    monkeypatch.setattr(launcher, "_spawn_server", lambda base, port, env: None)
    monkeypatch.setattr(launcher, "_protocol_action", lambda argv: None)
    monkeypatch.setattr(sys, "argv", ["CLPZ.exe"])

    with pytest.raises(RuntimeError) as exc:
        launcher.main()
    assert "backend failed to start" in str(exc.value).lower()
