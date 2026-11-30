"""Auto camera director (CPU-only, optional OpenCV).

Produces a simple cut plan from a video file: face boxes sampled at ~2 fps
on a downscaled copy. Speaker-aware switching is not implemented without
audio alignment; this is a best-effort director plan.
"""
from __future__ import annotations

import os
from typing import Any


def analyze(video_path: str, sample_fps: float = 2.0) -> list[dict[str, Any]]:
    try:
        import cv2
    except Exception:
        return []
    if not os.path.exists(video_path):
        return []
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return []
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    step = max(1, int(fps / sample_fps))
    cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    plan = []
    idx = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if idx % step == 0:
            small = cv2.resize(frame, (320, 180))
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            faces = cascade.detectMultiScale(gray, 1.1, 4, minSize=(20, 20))
            t = idx / fps
            if len(faces) > 0:
                # pick largest face
                x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
                plan.append({"time": round(t, 2), "face": [int(x), int(y), int(w), int(h)], "action": "track"})
            else:
                plan.append({"time": round(t, 2), "face": None, "action": "wide"})
        idx += 1
    cap.release()
    return plan
