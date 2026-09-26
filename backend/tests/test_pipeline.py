"""Pipeline unit tests and failure case tests for CLPZ."""
import os
import sys
import json
import shutil
import subprocess
import tempfile
import pytest
import requests
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


class TestSRTParser:
    def test_parse_simple_srt(self):
        from pipeline.srt_parser import parse_srt
        srt_content = "1\n00:00:01,000 --> 00:00:03,000\nHello world\n\n2\n00:00:03,500 --> 00:00:05,000\nThis is a test\n"
        srt_file = Path(tempfile.mktemp(suffix=".srt"))
        srt_file.write_text(srt_content, encoding="utf-8")
        try:
            result = parse_srt(srt_file)
            assert isinstance(result, dict)
            assert "segments" in result or "words" in result
        finally:
            srt_file.unlink(missing_ok=True)

    def test_parse_empty_srt_raises(self):
        from pipeline.srt_parser import parse_srt
        srt_file = Path(tempfile.mktemp(suffix=".srt"))
        srt_file.write_text("", encoding="utf-8")
        try:
            with pytest.raises(ValueError):
                parse_srt(srt_file)
        finally:
            srt_file.unlink(missing_ok=True)


class TestVideoValidation:
    def test_validate_real_video(self):
        from jobs import _validate_output
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            bin_dir = Path(__file__).resolve().parent.parent / "bin"
            name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
            if (bin_dir / name).exists(): ffmpeg = str(bin_dir / name)
            else: pytest.skip("ffmpeg not available")
        test_file = Path(tempfile.mktemp(suffix=".mp4"))
        try:
            subprocess.run([ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=blue:s=1080x1920:d=1",
                           "-f", "lavfi", "-i", "sine=frequency=300:duration=1",
                           "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
                           "-c:a", "aac", "-shortest", str(test_file)],
                          capture_output=True, timeout=10)
            result = _validate_output(test_file)
            assert result["valid"], f"Validation failed: {result.get('error')}"
        finally:
            test_file.unlink(missing_ok=True)

    def test_validate_nonexistent_file(self):
        from jobs import _validate_output
        result = _validate_output(Path("/nonexistent/file.mp4"))
        assert not result["valid"]

    def test_validate_empty_file(self):
        from jobs import _validate_output
        test_file = Path(tempfile.mktemp(suffix=".mp4"))
        test_file.touch()
        try:
            result = _validate_output(test_file)
            assert not result["valid"]
        finally:
            test_file.unlink(missing_ok=True)


def _ffmpeg_bin(name):
    found = shutil.which(name)
    if found:
        return found
    bin_dir = Path(__file__).resolve().parent.parent / "bin"
    cand = bin_dir / (f"{name}.exe" if os.name == "nt" else name)
    if cand.exists():
        return str(cand)
    pytest.skip(f"{name} not available")


class TestBinaryStdoutPipes:
    """Regression: proc.run defaults to text=True; every ffmpeg call that
    pipes BINARY on stdout must pass text=False.  A text-decoded pipe once
    raised TypeError inside _extract_audio_chunk (killing every >2-min
    transcription) and inside _grab_frames (swallowed by the bare except in
    _face_keyframes, silently disabling face tracking)."""

    def _make_clip(self, tmp_path, with_audio=True):
        out = tmp_path / "clip.mp4"
        cmd = [_ffmpeg_bin("ffmpeg"), "-y", "-f", "lavfi",
               "-i", "color=c=blue:s=1280x720:d=4:r=10"]
        if with_audio:
            cmd += ["-f", "lavfi", "-i", "sine=frequency=300:duration=4"]
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "28"]
        if with_audio:
            cmd += ["-c:a", "aac"]
        cmd += ["-shortest", str(out)]
        subprocess.run(cmd, capture_output=True, check=True, timeout=30)
        return str(out)

    def test_extract_audio_chunk_returns_float32_pcm(self, tmp_path):
        from pipeline import transcriber
        src = self._make_clip(tmp_path, with_audio=True)
        audio = transcriber._extract_audio_chunk(src, 0.0, 3.0)
        assert audio.dtype.name == "float32"
        # 3s at 16 kHz, ±10% for container duration rounding
        assert 3 * 16000 * 0.9 <= len(audio) <= 3 * 16000 * 1.1

    def test_grab_frames_batch_decodes_every_sample(self, tmp_path):
        from pipeline import cutter
        src = self._make_clip(tmp_path, with_audio=False)
        samples = cutter._grab_frames(src, 0.0, 4.0, 8)
        assert len(samples) == 8
        frames = [f for _, f in samples]
        assert all(isinstance(fr, __import__("numpy").ndarray) for fr in frames), \
            "some samples lost — binary pipe likely text-decoded again"
        h, w = frames[0].shape[:2]
        assert w == 640 and h > 0  # scaled for Haar detection

    def test_face_keyframes_survive_real_sampling(self, tmp_path):
        """_face_keyframes must return a usable plan even for a faceless
        synthetic clip, and must NOT mask a broken binary pipe: with the
        text=True regression its try/except would still 'succeed' with the
        fallback, so the decode assertions above are the real guard."""
        from pipeline import cutter
        src = self._make_clip(tmp_path, with_audio=False)
        keyframes, _boxes = cutter._face_keyframes(src, 0.0, 4.0)
        assert keyframes and all(0.0 <= t for t, _x in keyframes)


class TestDatabaseOperations:
    def test_user_crud(self):
        import database as db
        import hashlib
        pwd_hash = hashlib.pbkdf2_hmac("sha256", b"test", b"salt", 100000).hex()
        db.create_user("dbtest1", "dbtest@test.com", pwd_hash, "salt", "DB Test")
        user = db.get_user_by_email("dbtest@test.com")
        assert user is not None
        assert user["email"] == "dbtest@test.com"
        user2 = db.get_user_by_id(user["id"])
        assert user2 is not None
        conn = db._get_conn()
        conn.execute("DELETE FROM users WHERE id = ?", (user["id"],))
        conn.commit()
        assert db.get_user_by_id(user["id"]) is None

    def test_credit_operations(self):
        import database as db
        import hashlib
        pwd_hash = hashlib.pbkdf2_hmac("sha256", b"test", b"salt", 100000).hex()
        db.create_user("credtest1", "cred@test.com", pwd_hash, "salt")
        user = db.get_user_by_email("cred@test.com")
        uid = user["id"]
        try:
            assert db.get_credit_balance(uid) == 0
            db.set_credit_balance(uid, 10)
            assert db.get_credit_balance(uid) == 10
            ok, remaining = db.check_and_charge(uid, 3)
            assert ok and remaining == 7
            ok, remaining = db.check_and_charge(uid, 100)
            assert not ok and remaining == 7
            new_bal = db.refund_credits(uid, 2, reason="test")
            assert new_bal == 9
        finally:
            conn = db._get_conn()
            conn.execute("DELETE FROM credit_transactions WHERE user_id = ?", (uid,))
            conn.execute("DELETE FROM credits WHERE user_id = ?", (uid,))
            conn.execute("DELETE FROM users WHERE id = ?", (uid,))
            conn.commit()


class TestFailureCases:
    def test_invalid_video_format(self, clean_server):
        s = requests.Session()
        s.post(f"{clean_server.base_url}/api/auth/signup",
               json={"email": "format@test.com", "password": "pass123456"})
        r = s.post(f"{clean_server.base_url}/api/jobs/upload",
                   files={"file": ("test.exe", b"MZ\x90\x00", "application/octet-stream")})
        assert r.status_code == 400

    def test_unauthorized_credit_access(self, clean_server):
        r = requests.get(f"{clean_server.base_url}/api/credits/balance")
        assert r.status_code == 401
