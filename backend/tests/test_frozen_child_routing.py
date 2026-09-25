"""R09 — frozen-build transcription child routing (regression).

Bug: in the frozen server (clpz_server.exe) ``sys.executable`` IS the server
exe. The supervised-transcription parent spawned
``[sys.executable, transcriber.py, ...]``, so every transcription attempt
re-launched the ENTIRE backend (PyInstaller re-extraction + full boot) instead
of a lightweight transcription child: a spawn loop with console windows
popping open and runaway RAM usage.

Contract under test:
1. Development builds keep the documented child command
   ``[python, transcriber.py, --payload ...]``.
2. Frozen builds route through ``clpz_server.py --clpz-transcribe-child``,
   which runs exactly one transcription and NEVER boots the server.
3. ``clpz_server.py`` handles ``--clpz-transcribe-child --check`` with exit 0
   (the parent's one-time route probe).
4. ``transcribe_supervised`` in a simulated frozen build fails fast with a
   reinstall hint when the entry point lacks the route (instead of spawning
   a second server per job).

All child processes here are plain ``python`` interpreters — no PyInstaller
build is required: the real ``clpz_server.py`` entry point executes the same
code path as the frozen exe's embedded __main__.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import config
from pipeline import transcriber as t

BACKEND_DIR = Path(__file__).resolve().parent.parent
SERVER_ENTRY = BACKEND_DIR / "clpz_server.py"


def _write_payload(dir: Path) -> tuple[Path, Path, Path]:
    payload = {
        "video_path": "unused.mp4",
        "job_dir": None,
        "job_id": "r09",
        "progress_path": str(dir / "progress.json"),
    }
    p = dir / "payload.json"
    p.write_text(json.dumps(payload), encoding="utf-8")
    return p, dir / "result.json", dir / "err.txt"


def _stub_sitecustomize(dir: Path) -> Path:
    """A sitecustomize that stubs ``transcriber.transcribe`` in the child.

    Importing pipeline.transcriber is safe (config/numpy only); the real
    faster-whisper model is never loaded. The stub returns one segment so
    _child_main can serialize a result.
    """
    stub_dir = dir / "sitecustom"
    stub_dir.mkdir(exist_ok=True)
    (stub_dir / "sitecustomize.py").write_text(
        "import pipeline.transcriber as _t\n"
        "_t.transcribe = lambda *a, **k: {'language': 'en', 'segments': "
        "[{'start': 0.0, 'end': 1.0, 'text': 'r09'}], 'words': []}\n",
        encoding="utf-8",
    )
    return stub_dir


def _run_child(args: list[str], tmp: Path, timeout: float = 60) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONPATH"] = (
        str(_stub_sitecustomize(tmp)) + os.pathsep + str(BACKEND_DIR)
    )
    return subprocess.run(
        [sys.executable, *args],
        capture_output=True, text=True, timeout=timeout, env=env,
        cwd=str(BACKEND_DIR),
    )


# ---------------------------------------------------------------- command shape


def test_dev_child_command_unchanged():
    """Unfrozen builds spawn the documented [python, transcriber.py, ...]."""
    cmd = t._child_command("transcriber.py", Path("p.json"), Path("r.json"), Path("e.txt"))
    assert cmd[0] == sys.executable
    assert cmd[1] == "transcriber.py"
    assert "--payload" in cmd and "--result" in cmd and "--err" in cmd


def test_frozen_child_command_uses_passthrough_flag(monkeypatch):
    """Frozen builds re-launch the exe with the passthrough flag — never
    with transcriber.py as a 'script' (that booted a second full server)."""
    monkeypatch.setattr(t, "_FROZEN", True)
    cmd = t._child_command("ignored.py", Path("p.json"), Path("r.json"), Path("e.txt"))
    assert cmd[0] == sys.executable
    assert cmd[1] == t._CHILD_PASSTHROUGH_FLAG
    assert "ignored.py" not in cmd


# ------------------------------------------------------- real entry-point route


def test_clpz_server_child_route_runs_one_transcription(tmp_path):
    """``clpz_server.py --clpz-transcribe-child --payload ...`` runs exactly
    one (stubbed) transcription and exits 0 — the server never boots."""
    payload, result, err = _write_payload(tmp_path)
    proc = _run_child(
        [str(SERVER_ENTRY), t._CHILD_PASSTHROUGH_FLAG,
         "--payload", str(payload), "--result", str(result), "--err", str(err)],
        tmp_path,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    data = json.loads(result.read_text(encoding="utf-8"))
    assert data["segments"][0]["text"] == "r09"
    # The child must not have produced any server startup output.
    assert "CLPZ server" not in (proc.stdout + proc.stderr)


def test_clpz_server_child_route_check_exits_zero(tmp_path):
    """``--clpz-transcribe-child --check`` exits 0 (parent route probe)."""
    proc = _run_child(
        [str(SERVER_ENTRY), t._CHILD_PASSTHROUGH_FLAG, "--check"], tmp_path)
    assert proc.returncode == 0, proc.stderr[-2000:]


def test_clpz_server_normal_subcommands_still_parse(tmp_path):
    """The route interception must not break the normal CLI surface."""
    proc = _run_child([str(SERVER_ENTRY), "--help"], tmp_path)
    assert proc.returncode == 0
    assert "serve" in proc.stdout and "freeze-bootstrap" in proc.stdout


# --------------------------------------------------------------- fail-fast probe


def test_frozen_transcribe_supervised_fails_fast_without_route(monkeypatch, tmp_path):
    """A frozen build whose entry point lacks the route must fail with a
    clear reinstall hint instead of spawning a second full server per job."""
    # sys.executable (real python) does not implement the route → probe fails.
    monkeypatch.setattr(config, "TRANSCRIBE_SUPERVISED", True)
    monkeypatch.setattr(t, "_FROZEN", True)
    monkeypatch.setattr(t, "_child_route_ok", None)  # reset the one-time cache
    with pytest.raises(RuntimeError, match="reinstall"):
        t.transcribe_supervised("unused.mp4", job_id="r09-probe")
    assert t._child_route_ok is False


def test_frozen_transcribe_supervised_skips_probe_in_dev(monkeypatch, tmp_path):
    """Unfrozen builds never run the route probe (dev path is unchanged)."""
    monkeypatch.setattr(config, "TRANSCRIBE_SUPERVISED", True)
    monkeypatch.setattr(t, "_child_route_ok", None)
    called = []
    monkeypatch.setattr(t, "_supervised_transcribe",
                        lambda *a, **k: called.append(a) or {})
    t.transcribe_supervised("unused.mp4", job_id="r09-dev")
    assert called, "dev builds must go straight to supervision"


# ------------------------------------------------------- no-server-boot negative


def test_route_without_flag_boots_server_not_child(tmp_path):
    """The negative control: the SAME entry point without the flag behaves as
    the server CLI (parse error for missing subcommand) — proving the flag is
    what prevents the frozen spawn loop."""
    proc = _run_child([str(SERVER_ENTRY)], tmp_path)
    assert proc.returncode != 0
    assert "clpz_server" in (proc.stdout + proc.stderr)
