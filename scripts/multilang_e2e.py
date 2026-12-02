"""Multilingual end-to-end check against real YouTube videos.

For every language in backend/languages.py this script:
  1. searches YouTube for a short podcast/interview in that language,
  2. runs the full CLPZ pipeline twice on it through the real HTTP API with
     different clip budgets (2 and 4), and
  3. requires both runs to finish with rendered clips AND with different
     clip selections (different start times).

Results are checkpointed to ``multilang-results.json`` in the working
directory so an interrupted run can resume without repeating finished
languages. Usage::

    python scripts/multilang_e2e.py [--language es] [--only-missing]

The server is started on a free loopback port with an isolated data dir.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

import languages  # noqa: E402

RESULTS_PATH = Path("multilang-results.json")
CLIP_BUDGETS = (2, 4)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def wait_ready(base: str, timeout: float = 120) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(base + "/api/auth/me", timeout=2) as resp:
                if resp.status in (200, 401):
                    return
        except urllib.error.HTTPError as exc:
            if exc.code in (200, 401):  # unauthenticated probe is expected
                return
            time.sleep(0.5)
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("server did not become ready")


def probe_available(url: str) -> bool:
    """True when yt-dlp can still extract video formats for the URL.

    Search results are full of videos that were removed, made private or
    region-locked; submitting those to the pipeline burns a whole run.
    """
    import yt_dlp

    opts = {"quiet": True, "no_warnings": True, "skip_download": True,
            "noprogress": True}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception:  # noqa: BLE001 - unavailable videos simply fail here
        return False
    if not info:
        return False
    return any(f.get("vcodec") != "none" for f in info.get("formats") or [])


def search_video(name: str, code: str, exclude: set[str] | None = None) -> dict | None:
    """Find a short (60-720 s) downloadable video in the language."""
    exclude = exclude or set()
    import yt_dlp

    queries = [f"{name} podcast", f"{name} interview podcast", f"{name} podcast episode",
               f"{name} listening practice", f"{name} conversation", f"learn {name}"]
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True,
            "skip_download": True, "noprogress": True}
    candidates: list[dict] = []
    seen: set[str] = set()
    with yt_dlp.YoutubeDL(opts) as ydl:
        for query in queries:
            try:
                info = ydl.extract_info(f"ytsearch10:{query}", download=False)
            except Exception as exc:  # noqa: BLE001
                log(f"  search failed for {query!r}: {exc}")
                continue
            for entry in (info or {}).get("entries") or []:
                if not entry or entry.get("ie_key") != "Youtube":
                    continue
                duration = entry.get("duration")
                vid = entry.get("id")
                if not vid or not duration or duration < 60:
                    continue
                if duration > 720:
                    continue
                url = f"https://www.youtube.com/watch?v={vid}"
                if url in exclude or vid in seen:
                    continue
                seen.add(vid)
                candidates.append({"url": url, "title": entry.get("title") or vid,
                                   "duration": duration, "query": query})
    # Prefer videos with enough material that a 2-clip and a 4-clip budget
    # select different moments; short clips often collapse to one set.
    candidates.sort(key=lambda c: (c["duration"] < 180, c["duration"]))
    for candidate in candidates[:8]:
        if probe_available(candidate["url"]):
            return candidate
        log(f"  skipping unavailable video: {candidate['title'][:60]!r}")
    return None


def submit(base: str, url: str, max_clips: int, source_language: str) -> str:
    body = json.dumps({"url": url, "max_clips": max_clips,
                       "source_language": source_language,
                       "idempotency_key": f"ml-{time.time_ns()}-{max_clips}"}).encode()
    req = urllib.request.Request(base + "/api/jobs", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read())["job_id"]


def poll(base: str, job_id: str, timeout: float) -> dict:
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        with urllib.request.urlopen(f"{base}/api/jobs/{job_id}", timeout=30) as resp:
            job = json.loads(resp.read())
        stage = job.get("stage")
        if stage != last:
            log(f"    job {job_id}: {stage} ({round(float(job.get('progress') or 0) * 100)}%)")
            last = stage
        if stage in ("done", "error", "cancelled"):
            return job
        time.sleep(2)
    raise TimeoutError(f"job {job_id} exceeded {timeout:.0f}s (last stage {last})")


def clip_signature(job: dict) -> list[tuple]:
    return sorted((round(float(c["start"]), 1), round(float(c["end"]), 1))
                  for c in job.get("clips", []) if c.get("status") == "done")


def run_language(base: str, lang: dict, timeout: float,
                 exclude: set[str] | None = None) -> dict:
    code, name = lang["code"], lang["name"]
    log(f"== {name} ({code}) ==")
    video = search_video(name, code, exclude)
    if video is None:
        return {"code": code, "name": name, "status": "no-video"}
    log(f"  video: {video['title'][:70]!r} ({video['duration']}s) {video['url']}")

    runs = []
    for budget in CLIP_BUDGETS:
        if runs:
            # Back-to-back downloads of the same video trip YouTube's throttle.
            time.sleep(20)
        try:
            jid = submit(base, video["url"], budget, code)
            job = poll(base, jid, timeout)
        except Exception as exc:  # noqa: BLE001
            return {"code": code, "name": name, "status": "error", "video": video,
                    "error": f"run max_clips={budget}: {exc}"}
        if job.get("stage") != "done":
            return {"code": code, "name": name, "status": "error", "video": video,
                    "error": f"run max_clips={budget}: stage={job.get('stage')} "
                             f"{job.get('error') or ''}"}
        sig = clip_signature(job)
        if not sig:
            return {"code": code, "name": name, "status": "error", "video": video,
                    "error": f"run max_clips={budget}: no rendered clips"}
        runs.append({"max_clips": budget, "job_id": jid, "clips": sig,
                     "language": job.get("language"),
                     "timings": job.get("timings")})

    if len(runs) != 2:
        return {"code": code, "name": name, "status": "error", "video": video,
                "error": "expected two runs"}
    if runs[0]["clips"] == runs[1]["clips"]:
        return {"code": code, "name": name, "status": "identical", "video": video,
                "runs": runs,
                "error": "both runs selected the same clips"}
    return {"code": code, "name": name, "status": "ok", "video": video, "runs": runs}


def main() -> int:
    try:  # YouTube titles are arbitrary Unicode; never crash on cp1252.
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument("--language", action="append", default=None,
                        help="limit to a language code (repeatable)")
    parser.add_argument("--only-missing", action="store_true",
                        help="skip languages already marked ok in the results file")
    parser.add_argument("--timeout", type=float, default=1800)
    parser.add_argument("--keep-server", action="store_true")
    args = parser.parse_args()

    results: dict[str, dict] = {}
    if RESULTS_PATH.exists():
        results = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))

    selected = [l for l in languages.LANGUAGES
                if not args.language or l["code"] in args.language]
    if args.only_missing:
        selected = [l for l in selected
                    if results.get(l["code"], {}).get("status") != "ok"]

    data_dir = Path(tempfile.mkdtemp(prefix="clpz-multilang-"))
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ,
               CLIPFORGE_DATA=str(data_dir),
               CLPZ_DEBUG="1",
               WHISPER_MODEL=os.environ.get("WHISPER_MODEL", "tiny"),
               MAX_QUEUE_DEPTH="8",
               RENDER_WORKERS="1",
               PYTHONIOENCODING="utf-8")
    log(f"starting server on {base} (data {data_dir})")
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1",
         "--port", str(port), "--log-level", "warning"],
        cwd=str(BACKEND), env=env,
    )
    try:
        wait_ready(base)
        for lang in selected:
            excluded: set[str] = set()
            prev_url = (results.get(lang["code"], {}).get("video") or {}).get("url")
            if prev_url:
                excluded.add(prev_url)
            for attempt in (1, 2, 3, 4, 5):
                try:
                    result = run_language(base, lang, args.timeout, excluded)
                except Exception as exc:  # noqa: BLE001
                    result = {"code": lang["code"], "name": lang["name"],
                              "status": "error", "error": str(exc)}
                retryable = result.get("status") in ("error", "identical")
                if not retryable or attempt == 3:
                    break
                # A dead video, a throttled download or two identical runs:
                # use another video rather than hammering the same one.
                bad = (result.get("video") or {}).get("url")
                if bad:
                    excluded.add(bad)
                log(f"  retrying {lang['code']} after error: {result.get('error')}")
                time.sleep(90)
            results[lang["code"]] = result
            RESULTS_PATH.write_text(json.dumps(results, indent=2, ensure_ascii=False),
                                    encoding="utf-8")
            log(f"  -> {result['status']}: {result.get('error', '')}")
            time.sleep(60)
    finally:
        if not args.keep_server:
            server.terminate()
            try:
                server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                server.kill()
            shutil.rmtree(data_dir, ignore_errors=True)

    ok = sum(1 for r in results.values() if r.get("status") == "ok")
    log(f"done: {ok}/{len(results)} languages ok")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
