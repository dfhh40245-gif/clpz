"""Step 4a — generate .ass captions for one clip.

Style: Inter Bold, lowercase white text, no background box, 1-2 words
per group (max 3), subtle shadow for readability, centered in lower third.

Design principles:
- Clean, modern, simple, professional
- Actual Inter Bold font, lowercase
- Static white text, no color animation
- No background box, no blur effects
- Subtle shadow for readability only
- Precise word timestamps from words.json (never invented)
"""
from __future__ import annotations

from pathlib import Path

import config
import languages


def _move_down(margin_v: int, alignment: int) -> int:
    """Shift a caption down by ``config.CAPTION_MARGIN_DOWN_PX``.

    ASS margins measure the distance to the nearest edge, so a bottom-anchored
    caption moves down by *decreasing* its margin and a top-anchored caption by
    *increasing* it. Middle alignments (4-6) are vertically centred and have no
    margin to shift.
    """
    shift = config.CAPTION_MARGIN_DOWN_PX
    if alignment in (1, 2, 3):
        return max(0, margin_v - shift)
    if alignment in (7, 8, 9):
        return margin_v + shift
    return margin_v


def _ts(seconds: float) -> str:
    """Format seconds as ASS timestamp H:MM:SS.cc"""
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _header(margin_v: int, rtl: bool = False, style: dict | None = None) -> str:
    """Build ASS header with Inter Bold font, no background, subtle shadow.

    BorderStyle 1 = outline + shadow (no box).
    Shadow gives subtle readability without any visible background.

    ``style`` (optional caption config) may override: font, font size,
    primary text colour, outline colour, alignment and margin_v. Colors are
    ASS &HAABBGGRR strings (validated by caption_config before reaching
    this point). RTL flips alignment 2 (bottom-center) -> 10
    (bottom-right visual flow reads naturally for RTL scripts while
    keeping centered short groups) — we keep centered alignment and rely
    on the renderer's Unicode bidi shaping; LibASS handles Arabic shaping
    with HarfBuzz.
    """
    st = style or {}
    # RTL text must name an Arabic-capable family: Inter has no Arabic glyphs,
    # and libass's Latin bold fallback renders Arabic in logical order (i.e.
    # visually reversed) instead of applying bidi. Everything else (size,
    # colours, alignment, margins) still comes from the configured style.
    font = config.CAPTION_ARABIC_FONT if rtl else st.get("font", config.CAPTION_FONT)
    top_font = config.CAPTION_ARABIC_FONT if rtl else config.CAPTION_FONT
    # libass positions each glyph individually once letter spacing is non-zero,
    # which bypasses its bidi reordering and renders Arabic back-to-front. RTL
    # lines therefore keep zero spacing; size/weight/colour are untouched.
    spacing = 0 if rtl else 1.5
    font_size = int(st.get("font_size", config.CAPTION_FONT_SIZE))
    primary = st.get("primary_colour", "&H00FFFFFF")
    outline = st.get("outline_colour", "&H80000000")
    alignment = int(st.get("alignment", 2))
    bold = st.get("bold", -1)
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {config.OUT_WIDTH}
PlayResY: {config.OUT_HEIGHT}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{font_size},{primary},{primary},{outline},&H00000000,{bold},0,0,0,100,100,{spacing},0,1,2,2,{alignment},0,0,{margin_v},1
Style: Top,{top_font},{config.TOP_TEXT_FONT_SIZE},&H00FFFFFF,&H00FFFFFF,&H80000000,&H00000000,-1,0,0,0,100,100,{spacing},0,1,2,0,8,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _group_words(words: list[dict]) -> list[list[dict]]:
    """Group words into caption pages for optimal readability.

    Target: 1-2 words normally, up to 3 for fast speech.
    Breaks at:
    - Natural pauses (>0.3s gap between words)
    - Sentence boundaries (periods, !, ?)
    - Phrase boundaries (commas) with 2+ words
    - Maximum word count (3 words)
    - Character limit (16 chars)

    The grouping adapts to speech timing — fast speech gets more words,
    slow speech gets fewer words.
    """
    pages = []
    cur = []

    for w in words:
        if not w["word"].strip():
            continue

        should_break = False
        if cur:
            # Break on natural pause (>0.3s gap)
            gap = w["start"] - cur[-1]["end"]
            if gap > 0.3:
                should_break = True
            # Break on sentence boundary
            elif cur[-1]["word"].rstrip().endswith((".", "!", "?")):
                should_break = True
            # Break on phrase boundary (comma) with 2+ words
            elif len(cur) >= 2 and cur[-1]["word"].rstrip().endswith(","):
                should_break = True
            # Break on max words (3)
            elif len(cur) >= config.CAPTION_MAX_WORDS:
                should_break = True
            # Break on character limit
            elif sum(len(p["word"]) for p in cur) + len(w["word"]) > config.CAPTION_MAX_CHARS:
                should_break = True

        if should_break and cur:
            pages.append(cur)
            cur = []

        cur.append(w)

    if cur:
        pages.append(cur)

    return pages


def _esc(text: str) -> str:
    """Escape text for ASS subtitle format.

    Text is preserved verbatim (no lowercasing): multilingual and
    RTL scripts (Arabic, Urdu) have no case, and lowercasing Latin
    text user-side was a silent content mutation. Only characters that
    could break the ASS format are stripped.
    """
    return text.replace("\\", "").replace("{", "").replace("}", "")


def build_ass(
    words: list[dict],
    clip_start: float,
    clip_end: float,
    out_path: Path,
    margin_v: int | None = None,
    top_text: str = "",
    language: str | None = None,
    style: dict | None = None,
) -> Path:
    """Build ASS captions — word-timed, verbatim text, no background.

    Groups words into 1-3 word caption groups, then creates non-overlapping
    dialogue lines. Text is never case-mutated (multilingual safe).

    If top_text is provided, adds a permanent subtitle at the top of the frame
    for the entire clip duration.

    ``language`` selects RTL alignment for right-to-left scripts.
    ``style`` is an optional caption config override (see caption_config).
    """
    # Filter words to only those within this clip's time range
    local = [
        {
            "start": w["start"] - clip_start,
            "end": w["end"] - clip_start,
            "word": w["word"],
        }
        for w in words
        if w["end"] > clip_start and w["start"] < clip_end and w["word"].strip()
    ]

    rtl = languages.is_rtl(language)
    eff_margin_v = margin_v if margin_v is not None else config.CAPTION_MARGIN_V
    if style:
        eff_margin_v = style.get("margin_v", eff_margin_v)
    alignment = int(style.get("alignment", 2)) if style else 2
    eff_margin_v = _move_down(eff_margin_v, alignment)
    lines = [_header(eff_margin_v, rtl=rtl, style=style)]

    # Add top text as a permanent subtitle (whole clip duration)
    if top_text:
        top_text_clean = top_text.replace("{", "").replace("}", "")
        clip_duration = clip_end - clip_start
        lines.append(
            f"Dialogue: 1,0:{_ts(0)[2:]},0:{_ts(clip_duration)[2:]},Top,,0,0,0,,{top_text_clean}\n"
        )

    for page in _group_words(local):
        if not page:
            continue

        page_start = page[0]["start"]
        page_end = page[-1]["end"]

        # One dialogue line per page — static white text, no animation
        text = " ".join(_esc(pw["word"]) for pw in page)
        lines.append(
            f"Dialogue: 0,{_ts(page_start)},{_ts(page_end)},Cap,,0,0,0,,{text}\n"
        )

    out_path.write_text("".join(lines), encoding="utf-8")
    return out_path
