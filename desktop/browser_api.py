"""Desktop JS bridge: open allowlisted https URLs in the DEFAULT SYSTEM BROWSER.

window.open(url, '_blank') inside the packaged pywebview window does NOT open
a system browser (it silently does nothing), which broke "Continue in
browser" — the desktop showed "Preparing secure sign-in..." forever. The UI
must call window.pywebview.api.open_external_browser(url) instead, with a
window.open() fallback for plain-browser contexts.

Only https URLs on the configured account host are opened; everything else
is refused (a page that could navigate the shell must not turn it into an
open redirector). Never raises — returns False on any failure so the UI can
show its manual-link fallback.
"""
from __future__ import annotations

import os
import webbrowser
from urllib.parse import urlparse

DEFAULT_ACCOUNT_HOST = "clpzit.vercel.app"


def _allowed_host() -> str:
    configured = os.getenv("CLPZ_ACCOUNT_URL", "").strip() or f"https://{DEFAULT_ACCOUNT_HOST}"
    try:
        return (urlparse(configured).hostname or "").lower()
    except ValueError:
        return DEFAULT_ACCOUNT_HOST


class DesktopBrowserApi:
    """Exposed to the webview as js_api (window.pywebview.api)."""

    def open_external_browser(self, url: object) -> bool:
        try:
            if not isinstance(url, str):
                return False
            parsed = urlparse(url.strip())
            if parsed.scheme != "https":
                return False
            if (parsed.hostname or "").lower() != _allowed_host():
                return False
            if parsed.username or parsed.password:
                return False
            return bool(webbrowser.open(url.strip()))
        except Exception:
            return False
