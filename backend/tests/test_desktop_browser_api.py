"""Desktop system-browser bridge (owner-found 'browser does not open' fix).

window.open() inside the packaged webview never leaves the app, so the UI
must call window.pywebview.api.open_external_browser(url). These tests pin
the native side: allowlisted https URLs open via webbrowser.open, everything
else is refused, and failures return False (the UI shows its copyable-link
fallback) instead of raising.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1].parent))

from desktop.browser_api import DesktopBrowserApi  # noqa: E402


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("CLPZ_ACCOUNT_URL", "https://clpzit.vercel.app")
    return DesktopBrowserApi()


def test_allowlisted_account_url_opens(api, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    url = "https://clpzit.vercel.app/account?desktop_link=abc123"
    assert api.open_external_browser(url) is True
    assert opened == [url]


def test_env_account_host_honored(monkeypatch):
    import desktop.browser_api as mod
    monkeypatch.setenv("CLPZ_ACCOUNT_URL", "https://example.test")
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    assert mod.DesktopBrowserApi().open_external_browser("https://example.test/a") is True
    assert mod.DesktopBrowserApi().open_external_browser("https://clpzit.vercel.app/a") is False
    assert opened == ["https://example.test/a"]


@pytest.mark.parametrize("evil", [
    "http://clpzit.vercel.app/account",          # plain http
    "https://evil.example/account",              # foreign host
    "https://clpzit.vercel.app.evil.example/",  # suffix trick
    "https://evil-clpzit.vercel.app/",           # lookalike subdomain host
    "javascript:alert(1)",
    "file:///etc/passwd",
    "https://user:pass@clpzit.vercel.app/",      # embedded credentials
    "",
    None,
    12345,
])
def test_refused_urls_never_open(api, monkeypatch, evil):
    def boom(url):
        raise AssertionError(f"must not open {url!r}")

    monkeypatch.setattr("webbrowser.open", boom)
    assert api.open_external_browser(evil) is False


def test_browser_failure_returns_false(api, monkeypatch):
    def boom(url):
        raise RuntimeError("no browser")

    monkeypatch.setattr("webbrowser.open", boom)
    assert api.open_external_browser("https://clpzit.vercel.app/a") is False


def test_launchers_wire_js_api():
    """Both shells expose the bridge (dev app + frozen launcher)."""
    import inspect
    import desktop.app as app_mod
    import desktop.frozen_launcher as fz_mod
    from desktop.browser_api import DesktopBrowserApi
    assert "js_api" in inspect.getsource(app_mod.run)
    assert "js_api" in inspect.getsource(fz_mod.main)
    assert isinstance(fz_mod._browser_api(), DesktopBrowserApi)
