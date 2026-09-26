"""clpz:// protocol activation (website post-login return path).

The website fires clpz://signin after approving a desktop login. The URL
carries NO credentials — desktop auth completes through the polling
handoff. A protocol launch must NEVER boot a second backend: it focuses
the running app window and exits (or boots normally when no app runs).
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from desktop import frozen_launcher as fz  # noqa: E402


@pytest.mark.parametrize("argv,expected", [
    (["CLPZ.exe", "clpz://signin"], "signin"),
    (["CLPZ.exe", "CLPZ://SIGNIN"], "signin"),
    (["CLPZ.exe", "clpz://signin?x=1"], "signin"),
    (["CLPZ.exe", "clpz://other"], None),
    (["CLPZ.exe"], None),
    (["CLPZ.exe", "--clpz-debug"], None),
    (["CLPZ.exe", "https://clpzit.vercel.app/account"], None),
])
def test_protocol_action_parsing(argv, expected):
    assert fz._protocol_action(argv) is expected


def test_focus_never_raises_off_windows(monkeypatch):
    monkeypatch.setattr(fz.sys, "platform", "linux")
    assert fz._focus_running_app() is False


def test_focus_hwnd_lifecycle(monkeypatch):
    import ctypes as _real_ctypes
    monkeypatch.setattr(fz.sys, "platform", "win32")
    calls = {}

    class FakeUser32:
        def FindWindowW(self, cls, title):
            calls["title"] = title
            return 4242

        def ShowWindow(self, hwnd, cmd):
            calls["show"] = (hwnd, cmd)
            return True

        def SetForegroundWindow(self, hwnd):
            calls["fg"] = hwnd
            return True

    monkeypatch.setattr(_real_ctypes, "WinDLL", lambda *a, **k: FakeUser32())
    assert fz._focus_running_app() is True
    assert calls["title"] == "CLPZ" and calls["fg"] == 4242


def test_focus_no_window_is_false(monkeypatch):
    import ctypes as _real_ctypes
    monkeypatch.setattr(fz.sys, "platform", "win32")

    class FakeUser32:
        def FindWindowW(self, cls, title):
            return 0

    monkeypatch.setattr(_real_ctypes, "WinDLL", lambda *a, **k: FakeUser32())
    assert fz._focus_running_app() is False


def test_main_references_protocol_gate():
    import inspect
    src = inspect.getsource(fz.main)
    assert "_protocol_action" in src and "_focus_running_app" in src
