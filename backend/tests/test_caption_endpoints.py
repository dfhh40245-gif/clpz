"""Caption customization endpoints (style config + word corrections + restyle).

Regression coverage:
1. POST /caption-config persists a normalized config on the job.
2. Invalid caption configs return 400 and are not persisted.
3. POST /caption-corrections persists word edits; GET returns them.
4. Correction payload validation (bad timings/text) returns 400.
5. POST /clips/{i}/restyle re-renders from source with rebuilt ASS and
   records a clpz.caption.v1 edit version.
6. Restyle with missing source video returns 409.
7. The pipeline persists the detected transcript language on the job.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import config  # noqa: E402
import jobs  # noqa: E402
from tests.test_remediation import isolated_data  # noqa: F401  (fixture)


WORDS = [
    {"start": 0.0, "end": 0.4, "word": "This"},
    {"start": 0.4, "end": 0.8, "word": "changed"},
    {"start": 0.8, "end": 1.4, "word": "everything"},
]


@pytest.fixture
def client(isolated_data, monkeypatch):
    """In-process API client bound to an isolated data dir."""
    from fastapi.testclient import TestClient
    import main
    token = main._capability.new_token()
    c = TestClient(main.app, base_url="http://127.0.0.1:8000",
                   follow_redirects=True)
    c.headers.update({"X-CLPZ-Capability": token,
                      "Host": "127.0.0.1:8000"})
    return c


@pytest.fixture
def done_job(isolated_data):
    """A completed job with one done clip and persisted word timings."""
    job_id = "cafe01abc123"
    job_dir = config.DATA_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "words.json").write_text(json.dumps(WORDS), encoding="utf-8")
    src = job_dir / "source.mp4"
    src.write_bytes(b"fake source")
    clip = {
        "index": 0, "status": "done", "start": 0.0, "end": 1.4,
        "title": "Test Clip", "file": str(job_dir / "clip_0.mp4"),
        "render_plan": {"mode": "crop", "margin_v": 870},
        "caption_words": [{"start": 0.0, "end": 0.4, "word": "This"}],
    }
    job = {
        "id": job_id, "stage": "done", "progress": 1.0,
        "url": "https://example.test/v", "clips": [clip],
        "video": {"path": str(src), "title": "src"},
        "created_at": time.time(), "user_id": None,
        "completed_stages": ["download", "transcribe", "parse", "analyze", "render"],
    }
    with jobs._lock:
        jobs.JOBS[job_id] = job
    jobs._persist(job)
    yield job_id
    with jobs._lock:
        jobs.JOBS.pop(job_id, None)


def _hdr(client):
    return client


# ── caption-config ──────────────────────────────────────────────────────

def test_caption_config_roundtrip(client, done_job):
    r = client.post(f"/api/jobs/{done_job}/caption-config", json={
        "caption_config": {"preset": "bold", "font_size": 96,
                           "position": "top", "enabled": True},
    })
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True
    cfg = body["caption_config"]
    assert cfg["preset"] == "bold"
    assert cfg["font_size"] == 96
    assert cfg["alignment"] == 8  # top
    job = jobs.get_job(done_job)
    assert job["caption_config"]["preset"] == "bold"


def test_caption_config_invalid_rejected(client, done_job):
    r = client.post(f"/api/jobs/{done_job}/caption-config", json={
        "caption_config": {"font_size": 999},
    })
    assert r.status_code == 400
    job = jobs.get_job(done_job)
    assert "caption_config" not in job


def test_caption_config_disabled_is_flagged(client, done_job):
    r = client.post(f"/api/jobs/{done_job}/caption-config", json={
        "caption_config": {"enabled": False},
    })
    assert r.status_code == 200
    assert jobs.get_job(done_job)["caption_config"]["enabled"] is False


# ── caption-corrections ─────────────────────────────────────────────────

def test_corrections_roundtrip(client, done_job):
    r = client.post(f"/api/jobs/{done_job}/caption-corrections", json={
        "words": [{"start": 0.0, "end": 0.4, "word": "THIS"}],
    })
    assert r.status_code == 200, r.text
    assert r.json()["count"] == 1
    r = client.get(f"/api/jobs/{done_job}/caption-corrections")
    assert r.status_code == 200
    assert r.json()["words"] == [{"start": 0.0, "end": 0.4, "word": "THIS"}]
    assert jobs.get_job(done_job)["caption_words_corrected"] is True


def test_corrections_bad_word_rejected(client, done_job):
    r = client.post(f"/api/jobs/{done_job}/caption-corrections", json={
        "words": [{"start": 0.4, "end": 0.1, "word": "backwards"}],
    })
    assert r.status_code == 400
    r = client.get(f"/api/jobs/{done_job}/caption-corrections")
    assert r.json()["words"] == []


# ── restyle ─────────────────────────────────────────────────────────────

def _stub_render(monkeypatch, seen):
    def fake_render_clip(source, start, end, ass_path, out_path,
                         plan=None, job_id=""):
        seen["source"] = source
        seen["start"], seen["end"] = start, end
        seen["ass"] = ass_path
        Path(out_path).write_bytes(b"fake restyled mp4")
        return Path(out_path)

    monkeypatch.setattr("main._cutter.render_clip", fake_render_clip)
    monkeypatch.setattr(
        jobs, "_validate_output",
        lambda p, expect_audio=True, job_id="": {
            "valid": True, "duration": 1.4, "width": 1080, "height": 1920,
            "video_codec": "h264", "audio_codec": "aac",
        },
    )


def test_restyle_rerenders_from_source(client, done_job, monkeypatch, tmp_path):
    monkeypatch.setattr(config, "CLIPS_DIR", tmp_path)
    seen = {}
    _stub_render(monkeypatch, seen)

    # Enable captions with a style + set a correction first.
    client.post(f"/api/jobs/{done_job}/caption-config", json={
        "caption_config": {"preset": "bold"},
    })
    client.post(f"/api/jobs/{done_job}/caption-corrections", json={
        "words": WORDS[:2] + [{"start": 0.8, "end": 1.4, "word": "EVERYTHING"}],
    })

    r = client.post(f"/api/jobs/{done_job}/clips/0/restyle")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["filename"].replace(" (1)", "").replace(" (2)", "").endswith("_styled.mp4")
    assert Path(body["saved_to"]).exists()

    assert Path(seen["source"]).name == "source.mp4"  # re-render from SOURCE
    assert seen["start"] == 0.0 and seen["end"] == 1.4
    ass_text = Path(seen["ass"]).read_text(encoding="utf-8")
    assert "EVERYTHING" in ass_text  # correction applied
    # Style applied: bold preset => size 88 + bold=-1 on the Cap style line.
    assert "Style: Cap,Inter,88," in ass_text and ",-1,0,0,0" in ass_text

    versions = [v for v in jobs.get_job(done_job).get("edit_versions", [])
                if v["schema"] == "clpz.caption.v1"]
    assert len(versions) == 1
    assert versions[0]["kind"] == "caption_restyle"
    assert versions[0]["words_corrected"] is True


def test_restyle_disabled_captions_renders_without_ass(client, done_job, monkeypatch):
    client.post(f"/api/jobs/{done_job}/caption-config", json={
        "caption_config": {"enabled": False},
    })

    seen = {}
    _stub_render(monkeypatch, seen)
    r = client.post(f"/api/jobs/{done_job}/clips/0/restyle")
    assert r.status_code == 200, r.text
    assert seen["ass"] is None


def test_restyle_missing_source_409(client, done_job):
    with jobs._lock:
        jobs.JOBS[done_job]["video"]["path"] = str(config.DATA_DIR / "gone.mp4")
        jobs._persist(jobs.JOBS[done_job])
    r = client.post(f"/api/jobs/{done_job}/clips/0/restyle")
    assert r.status_code == 409


def test_restyle_unknown_clip_404(client, done_job):
    r = client.post(f"/api/jobs/{done_job}/clips/9/restyle")
    assert r.status_code == 404


# ── language persistence ────────────────────────────────────────────────

def test_pipeline_persists_detected_language(isolated_data, monkeypatch):
    """_run_pipeline stores the transcript language on the job record."""
    from tests.test_resume import _make_job, _fake_render
    from pipeline import transcriber

    state = _fake_render(monkeypatch, [])

    # Stub transcribe_supervised to write artifacts and report French
    # (as faster-whisper does via info.language).
    SRT = "1\n00:00:00,000 --> 00:00:01,000\nBonjour le monde\n"
    WORDS_FR = [{"start": 0.0, "end": 1.0, "word": "Bonjour"},
                {"start": 1.0, "end": 2.0, "word": "le monde"}]

    seen_lang = {}

    def fake_supervised(path, progress_cb=None, job_dir=None, job_id="",
                        language=None):
        from pipeline import srt_parser
        seen_lang["language"] = language
        if job_dir is not None:
            (Path(job_dir) / "transcript.srt").write_text(SRT, encoding="utf-8")
            (Path(job_dir) / "words.json").write_text(json.dumps(WORDS_FR), encoding="utf-8")
        return {"language": "fr",
                "segments": srt_parser.parse_srt(str(Path(job_dir) / "transcript.srt"))["segments"],
                "words": WORDS_FR}

    jid = _make_job(isolated_data, stages=["download"], srt=None, words=None)
    monkeypatch.setattr(transcriber, "transcribe_supervised", fake_supervised)
    jobs._run_pipeline(jid)

    job = jobs.get_job(jid)
    assert job.get("stage") in ("done", "error")
    # No forced source language -> the worker forwards None (Auto Detect).
    assert seen_lang["language"] is None
    # Language is persisted as soon as the transcript is known (before
    # render), regardless of whether later stubbed stages failed.
    if job.get("stage") == "done" or job.get("completed_stages"):
        assert job.get("language") == "fr"


def test_pipeline_forwards_source_language_override(isolated_data, monkeypatch):
    """A forced source_language on the job reaches transcription as ``language``."""
    from tests.test_resume import _make_job, _fake_render
    from pipeline import transcriber

    _fake_render(monkeypatch, [])
    SRT = "1\n00:00:00,000 --> 00:00:01,000\nالسلام عليكم\n"
    WORDS = [{"start": 0.0, "end": 1.0, "word": "السلام"},
             {"start": 1.0, "end": 2.0, "word": "عليكم"}]

    seen_lang = {}

    def fake_supervised(path, progress_cb=None, job_dir=None, job_id="",
                        language=None):
        from pipeline import srt_parser
        seen_lang["language"] = language
        if job_dir is not None:
            (Path(job_dir) / "transcript.srt").write_text(SRT, encoding="utf-8")
            (Path(job_dir) / "words.json").write_text(json.dumps(WORDS), encoding="utf-8")
        return {"language": language or "ar",
                "segments": srt_parser.parse_srt(str(Path(job_dir) / "transcript.srt"))["segments"],
                "words": WORDS}

    jid = _make_job(isolated_data, stages=["download"], srt=None, words=None)
    with jobs._lock:
        jobs.JOBS[jid]["source_language"] = "ar"
        jobs._persist(jobs.JOBS[jid])
    monkeypatch.setattr(transcriber, "transcribe_supervised", fake_supervised)
    jobs._run_pipeline(jid)

    # The forced code must arrive at the supervised boundary verbatim.
    assert seen_lang["language"] == "ar"
    # ...and survive a persistence round-trip.
    assert jobs.get_job(jid).get("source_language") == "ar"
