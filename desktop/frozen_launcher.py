"""CLPZ Desktop — frozen-application launcher (packaged build).

Starts the packaged backend (clpz_server.exe) as a child process, waits for
it to answer, then opens the PyWebView window. All paths resolve relative to
the installation directory; nothing is hard-coded.

Development still uses run_desktop.py; this launcher is for the frozen app.
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _free_port(preferred: int) -> int:
    """Return preferred if free, else an OS-assigned free port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", preferred))
            return preferred
        except OSError:
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait_ready(port: int, timeout: float = 60.0) -> bool:
    """Wait for OUR backend to become ready (task 12).

    Readiness = the child process answering /api/diagnostics with JSON
    containing our app marker — an unrelated listener that happens to own
    the port will not answer with the expected payload and cannot masquerade
    as readiness.
    """
    import json
    import urllib.request

    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/api/diagnostics"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    try:
                        payload = json.loads(r.read().decode("utf-8", "replace"))
                        if isinstance(payload, dict) and payload.get("platform"):
                            return True  # JSON diagnostics = our backend shape
                    except (ValueError, UnicodeDecodeError):
                        pass  # some other server answered; keep waiting
        except Exception:
            pass
        time.sleep(0.4)
    return False


def _stop_process(proc) -> None:
    """Terminate a child and its tree; escalate to kill. Never raises.

    On Windows the tree kill goes through ``taskkill /T /F`` — terminate()
    alone can leave the server alive when the close event races webview's
    teardown (observed as an orphaned clpz_server.exe still listening after
    the window was gone).
    """
    if proc is None or proc.poll() is not None:
        return
    if sys.platform == "win32":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True, timeout=10,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return
        except Exception:
            pass
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _data_dir(base: Path) -> Path:
    """User-data dir — never inside Program Files (not writable without admin).

    Order: CLIPFORGE_DATA env > %LOCALAPPDATA%/CLPZ/data > base/data.
    Must stay in sync with backend/clpz_server.py::_data_dir.
    """
    env = os.environ.get("CLIPFORGE_DATA")
    if env:
        p = Path(env)
        p.mkdir(parents=True, exist_ok=True)
        return p
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        p = Path(local_app) / "CLPZ" / "data"
        try:
            p.mkdir(parents=True, exist_ok=True)
            probe = p / ".write_test"
            probe.touch(); probe.unlink()
            return p
        except OSError:
            pass
    p = base / "data"
    p.mkdir(parents=True, exist_ok=True)
    return p


def _spawn_server(base, port, env):
    """Spawn the packaged server. Package-layout contract (task 12): the
    installed build places the server at clpz_server/clpz_server.exe under
    the install root. The dev fallback runs the backend entry from source; a
    frozen launcher never falls back to running itself as a Python
    interpreter. Startup errors go to user-accessible launcher.log.
    """
    candidates = [
        base / "clpz_server" / "clpz_server.exe",  # installed assembly layout
        base / "clpz_server.exe",                    # flat layout (older builds)
    ]
    server_exe = next((p for p in candidates if p.exists()), None)
    if server_exe is not None:
        cmd = [str(server_exe), "serve", "--port", str(port)]
    elif not getattr(sys, "frozen", False):
        # Dev fallback: run via python (unfrozen debugging of this launcher)
        cmd = [sys.executable, str(base / "backend" / "clpz_server.py"),
               "serve", "--port", str(port)]
    else:
        raise RuntimeError(
            f"CLPZ server executable not found (looked for "
            f"{candidates[0]} and {candidates[1]}). The installation appears "
            "to be incomplete — reinstall CLPZ."
        )
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    # Route child output into a user-accessible log next to the data dir so
    # startup failures are diagnosable (task 12); the server additionally
    # logs to data/logs/clpz_server.log itself.
    log_path = Path(env.get("CLIPFORGE_DATA", str(base))) / "launcher.log"
    log_file = open(log_path, "ab", buffering=0)
    try:
        log_file.write(f"[launcher] starting {cmd}\n".encode("utf-8"))
    except Exception:
        pass
    return subprocess.Popen(
        cmd, cwd=str(base), env=env,
        stdout=log_file, stderr=subprocess.STDOUT,
        creationflags=creationflags,
    )


def _run_watchdog(current, window, base, port, env, closing):
    """Detect unexpected backend death and restart it (bounded: at most two
    replacements, with a backoff between attempts — never an unbounded
    respawn loop).

    Task 12 ownership contract: the replacement handle replaces the original
    in the shared holder, so a window close tears down the REPLACEMENT (the
    previously running child died — there is nothing else to stop). The
    holder is shared with the closer thread via the ``closing``/holder
    pattern in ``main``.
    """
    import time as _time

    holder = current
    restarts = 0
    while not closing.is_set():
        proc = holder[0]
        if proc.poll() is not None:
            if restarts >= 2:
                # Repeated crash-and-restart means this install is broken —
                # give up instead of burning RAM in a spawn loop.
                return
            restarts += 1
            _time.sleep(2 * restarts)  # 2s, then 4s — survive transient OOM
            new_proc = _spawn_server(base, port, env)
            if _wait_ready(port):
                holder[0] = new_proc  # ownership transfers to the holder
                window.load_url(f"http://127.0.0.1:{port}/app?desktop=1")
                continue  # keep supervising the replacement
            _stop_process(new_proc)
            return
        _time.sleep(2)


def _browser_api():
    """System-browser bridge for the webview (desktop/browser_api.py).

    Import is function-local and tolerant: the frozen exe bundles desktop/
    itself on sys.path (top-level ``browser_api``), while dev runs resolve
    the ``desktop`` package from the repo root.
    """
    try:
        from desktop.browser_api import DesktopBrowserApi
    except ImportError:
        try:
            from browser_api import DesktopBrowserApi
        except ImportError:
            return None
    return DesktopBrowserApi()


def _protocol_action(argv: list[str]) -> str | None:
    """Return 'signin' when launched via the clpz:// protocol for sign-in.

    The website fires ``clpz://signin`` after approving a desktop login so
    the running app comes forward. The URL carries NO credentials — desktop
    auth completes through the polling handoff. Unknown actions return None.
    """
    for arg in argv[1:]:
        low = arg.strip().lower()
        if low.startswith("clpz://"):
            return "signin" if low.startswith("clpz://signin") else None
    return None


def _focus_running_app(title: str = "CLPZ") -> bool:
    """Bring the already-running app window forward. Best-effort, never raises."""
    try:
        if sys.platform != "win32":
            return False
        import ctypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        hwnd = user32.FindWindowW(None, title)
        if not hwnd:
            return False
        SW_RESTORE = 9
        user32.ShowWindow(hwnd, SW_RESTORE)
        return bool(user32.SetForegroundWindow(hwnd))
    except Exception:
        return False


def _startup_failure_hint(data_dir: Path, max_lines: int = 12) -> str:
    """Last lines of the backend log, appended to a startup failure.

    The launcher only knows the backend never answered; the reason (a
    missing tool, a port clash) is in launcher.log, so quote it in the
    error instead of hiding it behind "check this file".
    """
    try:
        log_path = Path(data_dir) / "launcher.log"
        if not log_path.exists():
            return ""
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        tail = [ln for ln in lines if ln.strip()][-max_lines:]
        if not tail:
            return ""
        return "\n\nBackend log (last lines):\n" + "\n".join(tail)
    except Exception:
        return ""


def main() -> None:
    import sys as _sys
    if "--clpz-transcribe-child" in _sys.argv:
        base = _base_dir()
        _sys.path.insert(0, str(base))
        _sys.path.insert(0, str(base / "backend"))
        import clpz_server
        raise SystemExit(clpz_server._run_transcribe_child())
    import threading
    import webview

    # Protocol activation (clpz://signin from the website handoff): never
    # boot a second backend — focus the running app and exit. If no app is
    # running, fall through to a normal launch (the user lands on the login
    # screen and can start the handoff again).
    if _protocol_action(sys.argv) is not None:
        _focus_running_app()
        return

    base = _base_dir()
    port = _free_port(8765)
    data_dir = _data_dir(base)

    env = os.environ.copy()
    env["CLIPFORGE_DATA"] = str(data_dir)
    # Frozen app: FORCE production security settings. A developer can opt in
    # to debug explicitly with --clpz-debug; inherited CLPZ_DEBUG=1 from the
    # shell must never expose development endpoints in the installed app.
    env["CLPZ_DEBUG"] = "0"
    env.pop("CLPZ_REQUIRE_CAPABILITY", None)  # always keep the gate on
    if "--clpz-debug" in sys.argv:
        env["CLPZ_DEBUG"] = "1"

    # Per-launch capability (task 03): rotate a fresh token for this launch
    # and hand it ONLY to this launch's server process. The UI receives it via
    # the /app page injection, never via URL or logs.
    import secrets
    capability_token = secrets.token_urlsafe(32)
    env["CLPZ_CAPABILITY_TOKEN"] = capability_token

    # Website is the authentication interface for the desktop app: the
    # cloud-link handoff (Sign in -> Continue in browser) points at the
    # production site. cloud_identity refuses to run without it.
    env.setdefault("CLPZ_ACCOUNT_URL", "https://clpzit.vercel.app")

    # Frozen single-file build: run the backend in-process instead of spawning
    # a separate clpz_server.exe, so the app ships as one .exe.
    if getattr(sys, "frozen", False):
        def _run_backend():
            os.environ.update(env)
            sys.path.insert(0, str(base / "backend"))
            sys.path.insert(0, str(base / "_internal"))
            import clpz_server  # noqa
            clpz_server._prepare_env(port)
        threading.Thread(target=_run_backend, daemon=True, name="clpz-backend").start()
        proc_holder = [None]
    else:
        proc = _spawn_server(base, port, env)
        proc_holder = [proc]

    # Created before the readiness wait: a startup failure raises inside the
    # try, and the finally block below must not touch an unbound local (that
    # turned "backend failed to start" into an opaque UnboundLocalError).
    closing = threading.Event()
    try:
        if not _wait_ready(port):
            raise RuntimeError(
                "CLPZ backend failed to start. "
                f"Check {data_dir / 'launcher.log'} and "
                f"{data_dir / 'logs' / 'clpz_server.log'}"
                + _startup_failure_hint(data_dir)
            )

        window = webview.create_window(
            title="CLPZ",
            # Desktop workspace (sign-in happens on the CLPZ website via
            # the in-app "Continue in browser" handoff).
            url=f"http://127.0.0.1:{port}/app?desktop=1",
            width=1280,
            height=840,
            min_size=(900, 620),
            text_select=True,
            # System-browser bridge (desktop/browser_api.py): the webview
            # cannot open the OS browser itself; the UI calls
            # api.open_external_browser for account/download links.
            js_api=_browser_api(),
        )

        def on_closed():
            closing.set()
            # Tear down whichever child handle is CURRENT (the watchdog may
            # have replaced the original after a crash — task 12).
            _stop_process(proc_holder[0])

        window.events.closed += on_closed
        # Watchdog only for spawned-server builds.
        if not getattr(sys, "frozen", False):
            threading.Thread(
                target=_run_watchdog,
                args=(proc_holder, window, base, port, env, closing),
                daemon=True,
                name="clpz-watchdog",
            ).start()
        webview.start(debug=("--debug" in sys.argv))
    finally:
        closing.set()
        _stop_process(proc_holder[0])


if __name__ == "__main__":
    main()
