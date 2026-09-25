"""Caption customization config (the clip-engine's one "editor").

A caption config is a small validated dict stored on the job record as
``caption_config``. It is applied at render time by
``pipeline.captions.build_ass`` and can be updated without retranscribing:
corrected words and style choices flow through the existing word data and
the next render picks them up.

Presets are data-driven: adding a style = adding an entry to ``PRESETS``.
"""
from __future__ import annotations

import re

# ASS alignment (numpad convention): 2 = bottom-center, 5 = middle-center,
# 8 = top-center.
POSITIONS: dict[str, int] = {
    "top": 8,
    "upper-middle": 8,
    "center": 5,
    "lower-middle": 2,
    "bottom": 2,
}

# margin_v presets for 1080x1920 output. Position presets that map to the
# same alignment still differ via margin (distance from the edge).
MARGIN_BY_POSITION: dict[str, int] = {
    "top": 260,
    "upper-middle": 760,
    "center": 870,
    "lower-middle": 1150,
    "bottom": 1500,
}

PRESETS: dict[str, dict] = {
    "clean": {
        "font": "Inter", "font_size": 72, "primary_colour": "&H00FFFFFF",
        "outline_colour": "&H80000000", "bold": -1, "alignment": 2,
    },
    "bold": {
        "font": "Inter", "font_size": 88, "primary_colour": "&H00FFFFFF",
        "outline_colour": "&H00403418", "bold": -1, "alignment": 2,
    },
    "minimal": {
        "font": "Inter", "font_size": 60, "primary_colour": "&H00E8E4DC",
        "outline_colour": "&H96000000", "bold": 0, "alignment": 2,
    },
    "subtitle": {
        "font": "Inter", "font_size": 56, "primary_colour": "&H00FFFFFF",
        "outline_colour": "&H00000000", "bold": 0, "alignment": 2,
    },
    "highlight": {
        "font": "Inter", "font_size": 80, "primary_colour": "&H0034D2FF",
        "outline_colour": "&H00301E0A", "bold": -1, "alignment": 2,
    },
    "creator": {
        "font": "Inter", "font_size": 84, "primary_colour": "&H00F5EFE5",
        "outline_colour": "&H00403418", "bold": -1, "alignment": 2,
    },
    "boxed": {
        "font": "Inter", "font_size": 68, "primary_colour": "&H00FFFFFF",
        "outline_colour": "&HA0000000", "bold": -1, "alignment": 2,
    },
}

VALID_KEYS = {
    "preset", "font", "font_size", "primary_colour", "outline_colour",
    "bold", "position", "margin_v", "enabled",
}

_HEX_ASS = re.compile(r"^&H[0-9A-Fa-f]{8}$")
_HEX_WEB = re.compile(r"^#[0-9A-Fa-f]{6}$")


def web_to_ass(color: str, alpha: str = "00") -> str:
    """Convert #RRGGBB to ASS &HAABBGGRR (alpha 00 = opaque)."""
    if _HEX_ASS.match(color or ""):
        return color
    m = _HEX_WEB.match(color or "")
    if not m:
        raise ValueError(f"invalid colour: {color!r}")
    r, g, b = m.group(0)[1:3], m.group(0)[3:5], m.group(0)[5:7]
    return f"&H{alpha}{b}{g}{r}".upper()


def normalize(raw: dict | None) -> dict | None:
    """Validate + normalize a client caption config.

    Returns None when nothing was supplied (render uses built-in defaults).
    Raises ValueError on invalid values so the API can return 400 instead of
    producing a broken ASS file.
    """
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise ValueError("caption_config must be an object")
    unknown = set(raw) - VALID_KEYS
    if unknown:
        raise ValueError(f"unknown caption_config keys: {sorted(unknown)}")

    out: dict = {}
    preset = raw.get("preset")
    if preset is not None:
        if preset != "custom" and preset not in PRESETS:
            raise ValueError(f"unknown preset: {preset!r}")
        if preset in PRESETS:
            out.update(PRESETS[preset])
        out["preset"] = preset

    style_src = PRESETS.get(preset, {}) if preset else {}
    font = raw.get("font", style_src.get("font"))
    if font is not None:
        if not isinstance(font, str) or not re.match(r"^[A-Za-z0-9 _-]{1,64}$", font):
            raise ValueError("invalid font name")
        out["font"] = font

    size = raw.get("font_size", style_src.get("font_size"))
    if size is not None:
        try:
            size = int(size)
        except (TypeError, ValueError):
            raise ValueError("font_size must be an integer")
        if not 24 <= size <= 200:
            raise ValueError("font_size must be 24-200")
        out["font_size"] = size

    for key in ("primary_colour", "outline_colour"):
        val = raw.get(key, style_src.get(key))
        if val is not None:
            if not isinstance(val, str) or not (_HEX_ASS.match(val) or _HEX_WEB.match(val)):
                raise ValueError(f"{key} must be #RRGGBB or ASS &HAABBGGRR")
            out[key] = web_to_ass(val)

    bold = raw.get("bold", style_src.get("bold"))
    if bold is not None:
        out["bold"] = -1 if bold in (-1, True, "true") else 0

    position = raw.get("position")
    if position is not None:
        if position not in POSITIONS:
            raise ValueError(f"position must be one of {sorted(POSITIONS)}")
        out["alignment"] = POSITIONS[position]
        out["position"] = position
        out.setdefault("margin_v", MARGIN_BY_POSITION[position])
    elif preset or "alignment" not in out:
        out.setdefault("alignment", style_src.get("alignment", 2))

    margin = raw.get("margin_v")
    if margin is not None:
        try:
            margin = int(margin)
        except (TypeError, ValueError):
            raise ValueError("margin_v must be an integer")
        if not 40 <= margin <= 1700:
            raise ValueError("margin_v must be 40-1700")
        out["margin_v"] = margin

    enabled = raw.get("enabled")
    if enabled is not None:
        out["enabled"] = bool(enabled)

    if out.get("enabled") is False:
        # Disabled captions: keep the config for later re-enable.
        return {"enabled": False, "preset": out.get("preset", "custom")}

    return out or None
