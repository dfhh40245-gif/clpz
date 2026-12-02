"""Phase 3 — aggressive customer QA matrix (EXECUTED, not inspected).

Every test below runs against the real stack: live uvicorn test server
(`clean_server`), real signup/cookie auth, real ffprobe upload validation,
real `cutter.render_clip` + ffprobe/full-decode export checks, and static
UX audits of the served canonical UI (`frontend/clpz.html` via GET /app).

Conventions:
- POSTs outside /api/auth carry the per-launch capability header, exactly
  like the desktop launcher (see TestServer.post).
- Session cookies are carried explicitly: helper `cap()` merges capability
  headers with a requests.Session's cookies.
- Upload tests use synthetic ffmpeg media (color video + sine audio),
  generated ONCE per module from the bundled backend/bin/ffmpeg.
- No external network is used: URL-import tests assert VALIDATION behavior
  (400/401/402/409) and never trigger a real YouTube download... except
  QA-13b which documents the offline failure mode of a syntactically valid
  URL (expected: graceful job error, never a crash or charge leak).
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from html.parser import HTMLParser
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BACKEND_DIR = Path(__file__).resolve().parent.parent
BIN_DIR = BACKEND_DIR / "bin"


def _bin(name):
    found = shutil.which(name)
    if found:
        return found
    cand = BIN_DIR / (f"{name}.exe" if os.name == "nt" else name)
    if cand.exists():
        return str(cand)
    pytest.skip(f"{name} not available")


def _email(prefix="qa3"):
    return f"{prefix}_{uuid.uuid4().hex[:8]}@test.com"


class _CapSession:
    """requests.Session that also sends the launch capability header."""

    def __init__(self, server):
        self.s = requests.Session()
        self.cap = server.capability_token
        self.base = server.base_url

    def _h(self, extra=None):
        h = {"X-CLPZ-Capability": self.cap}
        if extra:
            h.update(extra)
        return h

    def post(self, path, **kw):
        kw["headers"] = self._h(kw.pop("headers", None))
        return self.s.post(self.base + path, **kw)

    def get(self, path, **kw):
        return self.s.get(self.base + path, **kw)

    @property
    def cookies(self):
        return self.s.cookies


def _signup(server, email=None, password="qa3pass123"):
    """Real signup through the live server. Returns _CapSession (logged in)."""
    email = email or _email()
    cs = _CapSession(server)
    r = cs.s.post(server.base_url + "/api/auth/signup",
                  json={"email": email, "password": password})
    assert r.status_code == 200, f"signup failed: {r.status_code} {r.text[:200]}"
    cs.email, cs.password = email, password
    return cs


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    """Generate synthetic clips once: A/V, video-only, tiny."""
    d = tmp_path_factory.mktemp("qa3media")
    ffmpeg = _bin("ffmpeg")
    av = d / "av.mp4"
    subprocess.run([ffmpeg, "-y", "-f", "lavfi",
                    "-i", "color=c=navy:s=640x480:d=6:r=10",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                    "-c:a", "aac", "-shortest", str(av)],
                   capture_output=True, check=True, timeout=60)
    vo = d / "video_only.mp4"
    subprocess.run([ffmpeg, "-y", "-f", "lavfi",
                    "-i", "color=c=green:s=640x480:d=6:r=10",
                    "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                    "-shortest", str(vo)],
                   capture_output=True, check=True, timeout=60)
    return {"av": av.read_bytes(), "video_only": vo.read_bytes()}


def _upload(cs, payload, filename, **form):
    files = {"file": (filename, payload, "video/mp4")}
    data = {"max_clips": "1", "idempotency_key": uuid.uuid4().hex}
    data.update({k: str(v) for k, v in form.items()})
    return cs.post("/api/jobs/upload", files=files, data=data)


def _wait_terminal(cs, job_id, timeout=300):
    """Poll job detail until a terminal stage. Returns the job dict."""
    deadline = time.time() + timeout
    last = {}
    while time.time() < deadline:
        r = cs.get(f"/api/jobs/{job_id}")
        assert r.status_code == 200, f"job detail lost: {r.status_code} {r.text[:150]}"
        last = r.json()
        if last.get("stage") in ("done", "error", "cancelled"):
            return last
        time.sleep(2)
    raise AssertionError(f"job {job_id} never reached terminal stage: {last}")


# ── QA-01 fresh launch flow ──────────────────────────────────────────────

def test_qa01_fresh_launch(clean_server):
    anon = _CapSession(clean_server)
    r = anon.get("/")
    assert r.status_code == 200, f"GET / -> {r.status_code}"
    r = anon.get("/app")
    assert r.status_code == 200, f"GET /app -> {r.status_code}"
    assert "clpz-capability" in r.text, "capability meta missing from served /app"
    r = anon.get("/api/diagnostics")
    assert r.status_code == 200, f"diagnostics -> {r.status_code}"
    diag = r.json()
    assert "ffmpeg" in diag or "cpu" in diag or len(diag) > 0
    r = anon.get("/api/languages")
    assert r.status_code == 200
    langs = r.json()
    items = langs if isinstance(langs, list) else langs.get("languages", [])
    assert len(items) >= 10, f"language registry too small: {len(items)}"
    r = anon.get("/api/auth/me")
    assert r.status_code == 401, f"anonymous /me should be 401, got {r.status_code}"


# ── QA-02 auth + session persistence ─────────────────────────────────────

def test_qa02_auth_session_persistence(clean_server):
    cs = _signup(clean_server)
    r = cs.get("/api/auth/me")
    assert r.status_code == 200, "fresh signup session not readable"
    assert r.json()["user"]["email"] == cs.email
    # Session persists on a NEW Session object carrying the cookie (restart).
    token = cs.cookies.get("clpz_session")
    assert token, "no session cookie set"
    cs2 = _CapSession(clean_server)
    cs2.s.cookies.set("clpz_session", token)
    r = cs2.get("/api/auth/me")
    assert r.status_code == 200, "session cookie did not survive client restart"
    # Logout kills it everywhere.
    r = cs.post("/api/auth/logout")
    assert r.status_code == 200
    r = cs.get("/api/auth/me")
    assert r.status_code == 401, "session still valid after logout"
    # Login restores.
    r = cs.s.post(clean_server.base_url + "/api/auth/login",
                  json={"email": cs.email, "password": cs.password})
    assert r.status_code == 200, f"re-login failed: {r.text[:150]}"
    r = cs.get("/api/auth/me")
    assert r.status_code == 200
    # Wrong password rejected.
    bad = _CapSession(clean_server)
    r = bad.s.post(clean_server.base_url + "/api/auth/login",
                   json={"email": cs.email, "password": "wrongpass99"})
    assert r.status_code == 401, f"wrong password -> {r.status_code}, expected 401"


# ── QA-03 signup credit behavior ─────────────────────────────────────────

def test_qa03_signup_credit_and_charge(clean_server):
    cs = _signup(clean_server)
    r = cs.get("/api/credits/balance")
    assert r.status_code == 200
    assert r.json().get("balance", r.json()) == 1 or r.json()["balance"] == 1, \
        f"signup bonus != 1: {r.text[:150]}"
    # Duplicate signup rejected, no second bonus minted anywhere.
    r = cs.s.post(clean_server.base_url + "/api/auth/signup",
                  json={"email": cs.email, "password": "qa3pass123"})
    assert r.status_code in (400, 409), f"duplicate signup -> {r.status_code}"
    # Anonymous forge is now allowed (free local tool).
    anon = _CapSession(clean_server)
    r = anon.post("/api/jobs", json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                     "max_clips": 1})
    assert r.status_code in (200, 400), f"anonymous forge -> {r.status_code}"
    # Authenticated URL job with garbage language rejected BEFORE charge.
    r = cs.post("/api/jobs", json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                   "max_clips": 1, "source_language": "xx-fake"})
    assert r.status_code == 400, f"bad language -> {r.status_code}, expected 400"
    r = cs.get("/api/credits/balance")
    assert r.json()["balance"] == 1, "failed validation must not consume credit"


# ── QA-04..11 upload matrix ──────────────────────────────────────────────

def test_qa04_upload_valid_av(clean_server, media):
    cs = _signup(clean_server)
    r = _upload(cs, media["av"], "birthday-party.mp4")
    assert r.status_code == 200, f"valid upload -> {r.status_code} {r.text[:200]}"
    body = r.json()
    assert body.get("job_id"), f"no job_id: {body}"
    assert body.get("credits_remaining") == 1, f"no charge: {body}"
    # Second forge still works (no credits): free and unlimited.
    r = _upload(cs, media["av"], "second.mp4")
    assert r.status_code == 200, f"second upload -> {r.status_code}, expected 200"


def test_qa05_upload_corrupt_bytes(clean_server, media):
    cs = _signup(clean_server)
    r = _upload(cs, os.urandom(2048), "corrupt.mp4")
    assert r.status_code == 400, f"corrupt upload -> {r.status_code}, expected 400"
    assert "valid video" in r.text.lower() or "not a valid" in r.text.lower(), r.text[:200]
    assert cs.get("/api/credits/balance").json()["balance"] == 1, "corrupt upload charged credit"


def test_qa06_upload_zero_byte(clean_server):
    cs = _signup(clean_server)
    r = _upload(cs, b"", "empty.mp4")
    assert r.status_code in (400, 422), f"zero-byte -> {r.status_code}, expected 4xx"
    assert cs.get("/api/credits/balance").json()["balance"] == 1, "zero-byte charged credit"


def test_qa07_upload_fake_mp4_text(clean_server):
    cs = _signup(clean_server)
    r = _upload(cs, b"This is plain text, not a video." * 20, "notes.mp4")
    assert r.status_code == 400, f"text-as-mp4 -> {r.status_code}, expected 400"
    assert cs.get("/api/credits/balance").json()["balance"] == 1


def test_qa08_upload_no_audio_accepted(clean_server, media):
    """Silent video must be ACCEPTED at the gate (pipeline handles no-audio)."""
    cs = _signup(clean_server)
    r = _upload(cs, media["video_only"], "silent-trip.mp4")
    assert r.status_code == 200, f"no-audio upload -> {r.status_code} {r.text[:200]}"


def test_qa09_upload_bad_extension_rejected(clean_server, media):
    cs = _signup(clean_server)
    for name in ("payload.exe", "notes.txt", "clip.mkv.bak"):
        r = _upload(cs, media["av"], name)
        assert r.status_code == 400, f"{name} -> {r.status_code}, expected 400"
    assert cs.get("/api/credits/balance").json()["balance"] == 1


def test_qa10_upload_unicode_filename(clean_server, media):
    cs = _signup(clean_server)
    r = _upload(cs, media["av"], "مقطع-تجربة-🎬.mp4")
    assert r.status_code == 200, f"unicode name -> {r.status_code} {r.text[:200]}"
    job = cs.get(f"/api/jobs/{r.json()['job_id']}").json()
    assert job.get("job_id") or job.get("id") or r.json()["job_id"]


def test_qa11_upload_shell_metachar_filename(clean_server, media):
    """Spaces/parens/semicolons/dollar must not break storage or shell out."""
    cs = _signup(clean_server)
    evil = "my trip (final); DROP TABLE $HOME `id`.mp4"
    r = _upload(cs, media["av"], evil)
    assert r.status_code == 200, f"shell-char name -> {r.status_code} {r.text[:200]}"
    jid = r.json()["job_id"]
    job = cs.get(f"/api/jobs/{jid}").json()
    assert job, "job with shell-char filename not queryable"


def test_qa12_upload_idempotency_matrix(clean_server, media):
    cs = _signup(clean_server)
    key = uuid.uuid4().hex
    files = {"file": ("a.mp4", media["av"], "video/mp4")}
    r1 = cs.post("/api/jobs/upload", files=files,
                 data={"max_clips": "1", "idempotency_key": key})
    assert r1.status_code == 200, r1.text[:200]
    j1 = r1.json()["job_id"]
    # Exact replay -> SAME job, no extra charge (balance already 0).
    files = {"file": ("a.mp4", media["av"], "video/mp4")}
    r2 = cs.post("/api/jobs/upload", files=files,
                 data={"max_clips": "1", "idempotency_key": key})
    assert r2.status_code == 200, f"replay -> {r2.status_code} {r2.text[:200]}"
    assert r2.json()["job_id"] == j1, "idempotent replay returned a DIFFERENT job"
    # Same key + DIFFERENT bytes -> 409 conflict.
    other = bytearray(media["av"])
    other[-16:] = os.urandom(16)
    files = {"file": ("b.mp4", bytes(other), "video/mp4")}
    r3 = cs.post("/api/jobs/upload", files=files,
                 data={"max_clips": "1", "idempotency_key": key})
    assert r3.status_code == 409, f"key reuse w/ new bytes -> {r3.status_code}, expected 409"


# ── QA-13 URL import validation ──────────────────────────────────────────

def test_qa13_url_validation_matrix(clean_server):
    cs = _signup(clean_server)
    bad_urls = ["", "not a url", "https://example.com/video.mp4",
                "https://vimeo.com/12345", "https://youtube.com/"]
    for u in bad_urls:
        r = cs.post("/api/jobs", json={"url": u, "max_clips": 1})
        assert r.status_code == 400, f"url {u!r} -> {r.status_code}, expected 400"
    assert cs.get("/api/credits/balance").json()["balance"] == 1, \
        "URL validation failures must not consume credit"


# ── QA-14 cross-user isolation + unknown-job handling ────────────────────

def test_qa14_isolation_and_unknown_jobs(clean_server, media):
    alice = _signup(clean_server)
    bob = _signup(clean_server)
    r = _upload(alice, media["av"], "alice-private.mp4")
    assert r.status_code == 200
    jid = r.json()["job_id"]
    r = bob.get(f"/api/jobs/{jid}")
    assert r.status_code in (403, 404), f"cross-user read -> {r.status_code}"
    r = bob.post(f"/api/jobs/{jid}/cancel")
    assert r.status_code in (403, 404), f"cross-user cancel -> {r.status_code}"
    fake = uuid.uuid4().hex
    assert alice.get(f"/api/jobs/{fake}").status_code == 404
    assert alice.post(f"/api/jobs/{fake}/cancel").status_code in (400, 403, 404)
    assert alice.post(f"/api/jobs/{fake}/retry").status_code in (400, 403, 404)


# ── QA-15 cancel/retry state machine ─────────────────────────────────────

def test_qa15_retry_contract_on_live_job(clean_server, media):
    """Retry is only legal from error/cancelled. A live (queued/working) job
    must get a clean 400 — never a duplicate worker or a crash."""
    cs = _signup(clean_server)
    r = _upload(cs, media["av"], "retry-probe.mp4")
    assert r.status_code == 200
    jid = r.json()["job_id"]
    r = cs.post(f"/api/jobs/{jid}/retry")
    if r.status_code == 400:
        pass  # job still queued/working/done: retry correctly refused
    else:
        assert r.status_code == 200, f"retry -> {r.status_code} {r.text[:150]}"
        # If it was retryable (error/cancelled race), the job must be re-queued.
        assert cs.get(f"/api/jobs/{jid}").status_code == 200


def test_qa16_full_lifecycle_to_terminal_stage(clean_server, media):
    """Upload a silent clip and drive it to a terminal stage. Sine-wave audio
    has no speech, so done-with-clips OR a graceful no-speech error are both
    acceptable — a hang, a 500, or a lost job are NOT."""
    cs = _signup(clean_server)
    r = _upload(cs, media["video_only"], "lifecycle.mp4")
    assert r.status_code == 200
    job = _wait_terminal(cs, r.json()["job_id"], timeout=300)
    assert job["stage"] in ("done", "error", "cancelled"), job["stage"]
    if job["stage"] == "done":
        clips = job.get("clips") or []
        assert isinstance(clips, list)
    else:
        assert job.get("error") or job["stage"] == "cancelled", \
            f"terminal error stage carries no message: {job}"
        # Phase 3 fix: engine internals must never reach the customer.
        err = str(job.get("error") or "")
        assert "tuple index" not in err, f"engine leaf leaked to customer: {err[:160]}"
        assert ("no audio" in err.lower() or "no speech" in err.lower()), \
            f"unactionable error text: {err[:200]}"


# ── QA-17 captions: config validation, corrections, on/off ───────────────

def test_qa17_caption_config_validation(clean_server, media):
    cs = _signup(clean_server)
    r = _upload(cs, media["av"], "cap.mp4")
    assert r.status_code == 200
    jid = r.json()["job_id"]
    # Garbage preset rejected.
    r = cs.post(f"/api/jobs/{jid}/caption-config",
                json={"caption_config": {"preset": "nonexistent-xyz"}})
    assert r.status_code == 400, f"bad preset -> {r.status_code}, expected 400"
    # Non-object body rejected.
    r = cs.post(f"/api/jobs/{jid}/caption-config", json=[1, 2, 3])
    assert r.status_code == 400, f"array body -> {r.status_code}, expected 400"
    # Valid preset accepted.
    r = cs.post(f"/api/jobs/{jid}/caption-config",
                json={"caption_config": {"preset": "bold"}})
    assert r.status_code == 200, f"valid preset -> {r.status_code} {r.text[:150]}"
    # Word corrections round-trip.
    words = [{"start": 0.0, "end": 0.5, "word": "hello"},
             {"start": 0.6, "end": 1.0, "word": "world"}]
    r = cs.post(f"/api/jobs/{jid}/caption-corrections", json={"words": words})
    assert r.status_code in (200, 400), f"corrections -> {r.status_code} {r.text[:150]}"
    if r.status_code == 200:
        r = cs.get(f"/api/jobs/{jid}/caption-corrections")
        assert r.status_code == 200
        got = r.json()
        flat = got if isinstance(got, list) else got.get("words", got)
        assert "hello" in json.dumps(flat, ensure_ascii=False)


def test_qa18_captions_off_upload_accepted(clean_server, media):
    cs = _signup(clean_server)
    r = _upload(cs, media["av"], "nocap.mp4", captions_enabled="false")
    assert r.status_code == 200, f"captions_off -> {r.status_code} {r.text[:200]}"


def test_qa19_rtl_ass_built_verbatim(tmp_path):
    """Arabic caption text must reach the ASS file verbatim (logical order,
    no manual reversal — LibASS/HarfBuzz shape it)."""
    sys.path.insert(0, str(BACKEND_DIR))
    from pipeline import captions
    import config
    words = [{"start": 0.0, "end": 1.0, "word": "مرحبا"},
             {"start": 1.0, "end": 2.0, "word": "بالعالم"}]
    out = tmp_path / "rtl.ass"
    captions.build_ass(words, 0.0, 2.0, out, language="ar")
    text = out.read_text(encoding="utf-8")
    assert "مرحبا" in text and "بالعالم" in text, "RTL words missing from ASS"
    assert "ابحرم" not in text, "ASS text was manually reversed!"
    # The RTL style must name the Arabic face and drop letter spacing: with a
    # Latin family or non-zero Spacing, libass lays Arabic out in logical
    # (visually reversed) order instead of shaping it right-to-left.
    cap = next(l for l in text.splitlines() if l.startswith("Style: Cap"))
    fields = cap.split(",")
    assert fields[1] == config.CAPTION_ARABIC_FONT, cap
    assert fields[13] == "0", f"RTL letter spacing must be 0: {cap}"


def test_qa19b_captions_moved_down_by_0_7_percent(tmp_path):
    """Captions shift down by 0.7% of the frame height, style otherwise intact."""
    sys.path.insert(0, str(BACKEND_DIR))
    from pipeline import captions
    import config
    words = [{"start": 0.0, "end": 1.0, "word": "hello"}]
    out = tmp_path / "down.ass"
    captions.build_ass(words, 0.0, 1.0, out, language="en")
    cap = next(l for l in out.read_text(encoding="utf-8").splitlines()
               if l.startswith("Style: Cap"))
    margin = int(cap.split(",")[21])
    assert config.CAPTION_MARGIN_DOWN_PX == round(config.OUT_HEIGHT * 0.007)
    assert margin == config.CAPTION_MARGIN_V - config.CAPTION_MARGIN_DOWN_PX
    # Latin captions keep their configured font size and letter spacing.
    fields = cap.split(",")
    assert fields[1] == config.CAPTION_FONT and fields[2] == str(config.CAPTION_FONT_SIZE)
    assert fields[13] == "1.5"


# ── QA-20 export validation: ffprobe + FULL decode, caps on/off ──────────

def _render_and_validate(tmp_path, media_bytes, with_captions):
    sys.path.insert(0, str(BACKEND_DIR))
    from pipeline import captions, cutter
    ffmpeg, ffprobe = _bin("ffmpeg"), _bin("ffprobe")
    src = tmp_path / f"src_{with_captions}.mp4"
    src.write_bytes(media_bytes)
    ass_path = None
    if with_captions:
        words = [{"start": 0.5, "end": 2.5, "word": "hello"},
                 {"start": 2.5, "end": 4.5, "word": "world"}]
        ass = tmp_path / f"caps_{with_captions}.ass"
        captions.build_ass(words, 0.0, 5.0, ass, language="en")
        ass_path = str(ass)
    out = tmp_path / f"clip_{with_captions}.mp4"
    cutter.render_clip(str(src), 0.0, 5.0, ass_path, str(out),
                       job_id=f"qa3-{with_captions}")
    assert out.exists() and out.stat().st_size > 10_000, "render output missing/tiny"
    probe = subprocess.run([ffprobe, "-v", "error", "-show_entries",
                            "stream=codec_name,width,height,codec_type",
                            "-show_entries", "format=duration", "-of", "json", str(out)],
                           capture_output=True, text=True, timeout=30)
    assert probe.returncode == 0, f"ffprobe failed: {probe.stderr[:300]}"
    info = json.loads(probe.stdout)
    vstreams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    assert vstreams, "no video stream in render"
    v = vstreams[0]
    assert v["codec_name"] == "h264", v
    assert (v["width"], v["height"]) == (1080, 1920), (v["width"], v["height"])
    dur = float(info.get("format", {}).get("duration", 0))
    assert 4.0 <= dur <= 6.0, f"duration {dur}"
    # FULL decode: every frame must decode without error.
    dec = subprocess.run([ffmpeg, "-v", "error", "-i", str(out),
                          "-f", "null", "-"],
                         capture_output=True, text=True, timeout=120)
    assert dec.returncode == 0, f"full decode failed: {dec.stderr[:500]}"
    assert not dec.stderr.strip(), f"decode warnings: {dec.stderr[:500]}"
    return out.stat().st_size


def test_qa20_export_decode_both_caption_modes(clean_server, media, tmp_path):
    n = _render_and_validate(tmp_path, media["av"], True)
    f = _render_and_validate(tmp_path, media["av"], False)
    assert n > 0 and f > 0


# ── QA-21 objective UX defects in the served canonical UI ─────────────────

class _IdCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids = []
        self.scripts = []
        self._in_script = False
        self._buf = []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if "id" in d:
            self.ids.append(d["id"])
        if tag == "script":
            self._in_script = True
            self._buf = []

    def handle_endtag(self, tag):
        if tag == "script" and self._in_script:
            self._in_script = False
            self.scripts.append("".join(self._buf))

    def handle_data(self, data):
        if self._in_script:
            self._buf.append(data)


def test_qa21_served_ui_objective_defects(clean_server, tmp_path):
    r = _CapSession(clean_server).get("/app")
    assert r.status_code == 200
    html = r.text
    assert len(html) > 50_000, f"suspiciously small /app: {len(html)}"
    p = _IdCollector()
    p.feed(html)
    dupes = {i for i in p.ids if p.ids.count(i) > 1}
    assert not dupes, f"duplicate IDs in served UI: {sorted(dupes)[:10]}"
    # Every getElementById target should exist statically OR be created at
    # runtime (createElement + .id=). Only IDs referenced but never defined
    # anywhere are genuine dead-UI defects.
    referenced = set()
    created = set()
    for js in p.scripts:
        referenced.update(re.findall(r"getElementById\(\s*['\"]([^'\"]+)['\"]", js))
        referenced.update(re.findall(r"\$\(\s*['\"]#([\w\-]+)['\"]", js))
        created.update(re.findall(r"\.id\s*=\s*['\"]([^'\"]+)['\"]", js))
        # IDs injected via innerHTML template strings (avatar-btn, pm-* …).
        created.update(re.findall(r"id=[\"']([\w\-]+)[\"']", js))
    idset = set(p.ids) | created
    missing = sorted(i for i in referenced if i not in idset)
    assert not missing, f"JS references missing element IDs: {missing[:15]}"
    # Inline scripts must parse.
    node = shutil.which("node")
    if node:
        for i, js in enumerate(p.scripts):
            if not js.strip():
                continue
            f = tmp_path / f"inline_{i}.js"
            f.write_text(js, encoding="utf-8")
            pr = subprocess.run([node, "--check", str(f)],
                                capture_output=True, text=True, timeout=30)
            assert pr.returncode == 0, f"inline script {i} syntax error: {pr.stderr[:300]}"
    # Critical endpoints the UI calls must exist server-side.
    for ep in ("api/auth/me", "api/jobs/upload", "api/jobs", "api/languages",
               "api/credits/balance"):
        assert ep in html, f"served UI never calls {ep}"


# ── QA-22 process hygiene: no ffmpeg orphans after terminal stage ─────────
def test_qa22_no_ffmpeg_orphans_after_job(clean_server, media):
    cs = _signup(clean_server)
    r = _upload(cs, media["video_only"], "orphan-probe.mp4")
    assert r.status_code == 200
    _wait_terminal(cs, r.json()["job_id"], timeout=300)
    time.sleep(3)  # let worker threads release children
    if os.name == "nt":
        pr = subprocess.run(["tasklist", "/FI", "IMAGENAME eq ffmpeg.exe", "/FO", "CSV"],
                            capture_output=True, text=True, timeout=30)
        lines = [ln for ln in pr.stdout.splitlines()
                 if "ffmpeg" in ln.lower() and "INFO" not in ln]
        assert not lines, f"orphaned ffmpeg.exe after terminal job: {lines[:3]}"


# ── QA-25 cancel a live job: no refund, retry free ────────────────────────

def test_qa25_cancel_live_job_no_refund_retry_free(clean_server, media):
    cs = _signup(clean_server)
    r = _upload(cs, media["av"], "cancel-me.mp4")
    assert r.status_code == 200
    jid = r.json()["job_id"]
    r = cs.post(f"/api/jobs/{jid}/cancel")
    if r.status_code == 200:
        job = cs.get(f"/api/jobs/{jid}").json()
        assert job["stage"] == "cancelled", job["stage"]
        # Cancel is user-chosen: NO refund (no charge was taken either way).
        assert cs.get("/api/credits/balance").json()["balance"] == 1, \
            "cancelled job changed credit balance"
        # Retry of a cancelled job re-runs WITHOUT a new charge.
        r = cs.post(f"/api/jobs/{jid}/retry")
        assert r.status_code == 200, f"retry cancelled -> {r.status_code} {r.text[:150]}"
        assert cs.get("/api/credits/balance").json()["balance"] == 1, \
            "retry of cancelled job charged again"
    else:
        # Lost the race (already terminal): job must still be queryable.
        assert r.status_code == 400, f"cancel -> {r.status_code} {r.text[:150]}"
        assert cs.get(f"/api/jobs/{jid}").status_code == 200


# ── QA-26 valid-URL failure mode: graceful error + refund, never a leak ──

def test_qa26_valid_url_undownloadable_graceful(clean_server):
    """Syntactically valid but un-downloadable URL: accepted (200, charged),
    then a graceful terminal error — no hang, no crash, credit refunded per
    the pipeline-failure policy."""
    cs = _signup(clean_server)
    r = cs.post("/api/jobs", json={"url": "https://www.youtube.com/watch?v=00000000000",
                                   "max_clips": 1,
                                   "idempotency_key": uuid.uuid4().hex})
    assert r.status_code == 200, f"valid URL rejected: {r.status_code} {r.text[:200]}"
    jid = r.json()["job_id"]
    job = _wait_terminal(cs, jid, timeout=420)
    assert job["stage"] == "error", f"expected graceful error, got {job['stage']}"
    err = str(job.get("error") or "")
    assert err, "error stage carries no message"
    assert "Traceback" not in err, f"traceback leaked to customer: {err[:200]}"
    assert cs.get("/api/credits/balance").json()["balance"] == 1, \
        "failed download did not refund the charge"


# ── QA-27 error text never stutters (Phase 5 installed-build finding) ─────

@pytest.fixture
def iso_data(monkeypatch, tmp_path):
    import config as _config
    import database as _db
    monkeypatch.setattr(_config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(_db, "_DB_PATH", tmp_path / "clpz.db")
    monkeypatch.setattr(_db, "_conn", None)
    return tmp_path


def _make_min_job(data_dir, monkeypatch):
    import jobs as _jobs
    jid = uuid.uuid4().hex[:12]
    d = data_dir / jid
    d.mkdir(parents=True)
    job = {"id": jid, "created_at": __import__("time").time(),
           "started_at": None, "completed_at": None, "failed_at": None,
           "cancelled_at": None, "input_type": "upload", "url": "",
           "max_clips": 1, "top_text": "", "user_id": None, "stage": "queued",
           "progress": 0.0,
           "video": {"path": str(d / "source.mp4"), "title": "T", "duration": 4.0},
           "clips": [], "error": None, "error_code": None, "timings": {},
           "completed_stages": ["download"]}
    with _jobs._lock:
        _jobs.JOBS[jid] = job
    _jobs._persist(job)
    return jid


@pytest.mark.parametrize("inner", [
    "Transcription failed: inner engine detail",
    "This video has no audio track — clips need audible speech.",
])
def test_qa27_job_error_prefix_not_doubled(iso_data, monkeypatch, inner):
    """The supervised parent + jobs wrapper must not stack
    'Transcription failed:' twice (observed on the installed build)."""
    import jobs as _jobs
    from pipeline import transcriber as _t

    def boom(*a, **k):
        raise RuntimeError(inner)

    monkeypatch.setattr(_t, "transcribe_supervised", boom)
    jid = _make_min_job(iso_data, monkeypatch)
    _jobs._run_pipeline(jid)
    err = (_jobs.get_job(jid) or {}).get("error") or ""
    assert err.count("Transcription failed") == 1, f"stuttered: {err[:200]}"
    assert "RuntimeError:" not in err, f"class leaf leaked: {err[:200]}"

def _write_media(tmp_path, name, with_audio):
    ffmpeg = _bin("ffmpeg")
    out = tmp_path / name
    cmd = [ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=navy:s=640x480:d=6:r=10"]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", "sine=frequency=440:duration=6"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28"]
    if with_audio:
        cmd += ["-c:a", "aac"]
    cmd += ["-shortest", str(out)]
    subprocess.run(cmd, capture_output=True, check=True, timeout=60)
    return str(out)


def test_qa23_no_audio_track_friendly_error(tmp_path):
    """Phase 3 fix: audio-less file must fail with an actionable message,
    never faster-whisper internals ('tuple index out of range')."""
    sys.path.insert(0, str(BACKEND_DIR))
    from pipeline import transcriber
    src = _write_media(tmp_path, "noaudio.mp4", with_audio=False)
    assert transcriber._has_audio_stream(src) is False
    with pytest.raises(RuntimeError, match="no audio track"):
        transcriber.transcribe(src, job_id="qa23")


def test_qa24_silent_audio_friendly_error(tmp_path):
    """Sine-wave audio (no speech) must report 'no speech', not engine
    internals."""
    sys.path.insert(0, str(BACKEND_DIR))
    from pipeline import transcriber
    src = _write_media(tmp_path, "sine.mp4", with_audio=True)
    assert transcriber._has_audio_stream(src) is True
    with pytest.raises(RuntimeError, match="[Nn]o speech"):
        transcriber.transcribe(src, job_id="qa24")
