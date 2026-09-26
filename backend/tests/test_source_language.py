"""Manual source-language override (Phase 1.2).

Covers the three contracts the feature depends on:
1. ``_validated_source_language`` maps auto/empty to "no forced language",
   resolves registry codes (including region aliases), and rejects unknown
   codes with HTTP 400 — the UI cannot request an unsupported transcription.
2. ``jobs.create_job`` stores the forced code and it survives a DB
   round-trip (schema v7), so a restart replays the same forced language.
3. Idempotency fingerprints include the source language, so the SAME key
   resubmitted with a DIFFERENT language conflicts (409) instead of being
   silently deduplicated into the original job.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import jobs  # noqa: E402
import main  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from tests.test_remediation import isolated_data  # noqa: F401  (fixture)


# ── validation helper ────────────────────────────────────────────────────

@pytest.mark.parametrize("raw", ["", None, "auto", "AUTO", "Auto Detect", "  ", "detect"])
def test_auto_forms_normalize_to_empty(raw):
    assert main._validated_source_language(raw) == ""


@pytest.mark.parametrize("raw,expected", [
    ("en", "en"), ("ar", "ar"), ("ur", "ur"), ("zh", "zh"),
    ("zh-tw", "zh"), ("ZH", "zh"), (" es ", "es"),
    # Region-qualified variants collapse to the registry base code.
    ("ar-XX-YY", "ar"), ("pt-br", "pt"),
])
def test_supported_codes_resolve(raw, expected):
    assert main._validated_source_language(raw) == expected


@pytest.mark.parametrize("raw", ["xx", "klingon", "english", "🗿", "-ar", "german"])
def test_unknown_codes_reject_400(raw):
    with pytest.raises(HTTPException) as exc:
        main._validated_source_language(raw)
    assert exc.value.status_code == 400


# ── persistence round-trip (schema v7) ───────────────────────────────────

def test_source_language_persists_across_restart(isolated_data):
    jid = jobs.create_job("https://youtu.be/abc", 5, "", user_id=None,
                          captions_enabled=True, source_language="ar")
    assert jobs.get_job(jid).get("source_language") == "ar"
    # Re-read strictly from the database, not the in-memory JOBS cache.
    import database as db
    assert db.get_job(jid)["source_language"] == "ar"
    assert db.schema_version() == 7


def test_default_is_auto_detect(isolated_data):
    jid = jobs.create_job("https://youtu.be/def", 5, "", user_id=None)
    assert jobs.get_job(jid).get("source_language") == ""


# ── idempotency fingerprint includes the language ─────────────────────────

def test_same_key_different_language_conflicts(isolated_data):
    import uuid
    import database as db
    key = "reuse-me-0001"
    uid = uuid.uuid4().hex
    db.create_user(uid, f"lang_{uid[:8]}@test.com", "h", "s")
    db.add_credits(uid, 5, txn_type="purchase")

    jid, is_new, _ = jobs.create_job_idempotent(
        "https://youtu.be/xyz", 5, "", user_id=uid,
        idempotency_key=key, source_language="ar")
    assert is_new and jid

    # Reuse the SAME key with a DIFFERENT forced language -> 409 conflict.
    with pytest.raises(jobs.IdempotencyConflict):
        jobs.create_job_idempotent(
            "https://youtu.be/xyz", 5, "", user_id=uid,
            idempotency_key=key, source_language="ur")

    # Same key + SAME language -> deduplicated, returns original job, no error.
    jid2, is_new2, _ = jobs.create_job_idempotent(
        "https://youtu.be/xyz", 5, "", user_id=uid,
        idempotency_key=key, source_language="ar")
    assert jid2 == jid
    assert is_new2 is False
