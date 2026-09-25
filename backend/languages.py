"""Central language registry (task: multilingual transcription).

One source of truth for caption/transcript languages. Each entry carries:
- ``code``: Whisper language code (also stored on the job/transcript)
- ``name``: display name
- ``rtl``: right-to-left script (affects caption alignment in ASS renders)

The transcription engine (faster-whisper) supports more languages than this
list; add an entry here to expose a new language in the UI. ``Auto Detect``
is not an entry — it is the absence of a forced language and is handled by
the API/frontend (``source_language: null`` or "auto").
"""
from __future__ import annotations

LANGUAGES: tuple[dict, ...] = (
    {"code": "en", "name": "English", "rtl": False},
    {"code": "es", "name": "Spanish", "rtl": False},
    {"code": "pt", "name": "Portuguese", "rtl": False},
    {"code": "fr", "name": "French", "rtl": False},
    {"code": "de", "name": "German", "rtl": False},
    {"code": "ar", "name": "Arabic", "rtl": True},
    {"code": "hi", "name": "Hindi", "rtl": False},
    {"code": "ur", "name": "Urdu", "rtl": True},
    {"code": "bn", "name": "Bengali", "rtl": False},
    {"code": "zh", "name": "Chinese", "rtl": False},
    {"code": "ja", "name": "Japanese", "rtl": False},
    {"code": "ko", "name": "Korean", "rtl": False},
    {"code": "ru", "name": "Russian", "rtl": False},
    {"code": "tr", "name": "Turkish", "rtl": False},
    {"code": "id", "name": "Indonesian", "rtl": False},
    {"code": "it", "name": "Italian", "rtl": False},
    {"code": "nl", "name": "Dutch", "rtl": False},
    {"code": "pl", "name": "Polish", "rtl": False},
)

_BY_CODE = {lang["code"]: lang for lang in LANGUAGES}

# Names Whisper may report that differ from our canonical codes. faster-whisper
# uses two-letter ISO 639-1 codes for the languages above, so the map is mostly
# a guard for aliases.
_ALIASES = {"zh": ("zh-cn", "zh-tw", "zh-hans", "zh-hant"), "he": ()}


def is_rtl(code: str | None) -> bool:
    """True when the language's script is right-to-left."""
    if not code:
        return False
    code = code.lower()
    lang = _BY_CODE.get(code)
    if lang:
        return lang["rtl"]
    # Aliases: treat zh-* as LTR; Hebrew/Persian/Arabic-script variants RTL.
    return code.split("-")[0] in {"ar", "ur", "he", "fa", "ps", "sd"}


def display_name(code: str | None) -> str:
    """Human-readable name, or the raw code when unknown."""
    if not code or code == "unknown":
        return "Unknown"
    code = code.lower()
    for base, aliases in _ALIASES.items():
        if code in aliases:
            code = base
            break
    else:
        code = code.split("-")[0]
    lang = _BY_CODE.get(code)
    return lang["name"] if lang else code


def known_code(code: str | None) -> str | None:
    """Return the code if it is in the registry, else None."""
    if not code:
        return None
    code = code.lower().split("-")[0]
    return code if code in _BY_CODE else None
