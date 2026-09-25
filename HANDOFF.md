# CLPZ Session Handoff — 2026-09-26

## Where we are

All priority work from the release-beta directive is implemented and committed on `main`:

- `efd3eee` — frozen-exe transcription child routing fix (launch loop / RAM storm)
- `70cb3cd` — caption customization + language system (presets, word correction, restyle re-render, schema v5, watchdog test fix)
- `ad57925` — neutral dark visual pass on app + truthful website copy

**Test status: full backend suite green — 330 passed, 2 skipped, 9 deselected, in ~2:52.**
Baseline was 312/2/9; +18 tests added this session (caption endpoints, frozen child routing).

## The suite "hang" mystery — SOLVED, do not re-investigate

The full suite never hung. `tests/test_launcher_lifecycle.py::test_watchdog_transfers_replacement_ownership`
called `_run_watchdog` without ever setting `closing`. Commit efd3eee changed the watchdog from
single-replacement-then-return into a bounded supervision loop, so the test supervised a mock
forever. Fixed by setting `closing` via a `_wait_ready` side effect (real close-path simulation).
If the suite ever seems to hang again: run `pytest tests/test_launcher_lifecycle.py -v` first.

Run the suite ONLY in foreground SYNC calls: `cd backend && ../.venv/Scripts/python.exe -m pytest tests -m "not slow" -q --tb=line` (timeout 400+). Never launch pytest in background — past sessions piled up 4 concurrent runs that starved each other.

## P4 caption customization (done)

- `backend/caption_config.py` — 7 presets (clean/bold/minimal/subtitle/highlight/creator/boxed),
  5 positions, web→ASS colors, `normalize()` validation.
- `backend/languages.py` — 18-language registry with RTL flags; `GET /api/languages`.
- Endpoints in `main.py`: POST `/api/jobs/{id}/caption-config`, caption-words correction,
  `/restyle` (re-render from source with rebuilt ASS — captions are burned at render time, so
  restyle can't run on the already-rendered clip).
- `jobs.py` persists detected language + caption_config on the job (DB schema v5 migration,
  columns `jobs.language`, `jobs.caption_config`); renders honor corrected words.
- `pipeline/captions.py` — `_esc()` no longer lowercases (was corrupting Arabic/Urdu); `build_ass()`
  takes `language=`/`style=`; RTL-safe, no string reversal.
- `pipeline/srt_parser.py` + `jobs.py`: Whisper's detected language now survives SRT re-parse
  (was hardcoded `"language": "unknown"`).
- Frontend `clpz.html`: Captions tool panel wired (preset/size/color/position/detected-language),
  posts caption-config; drafts saved to localStorage. Word-correction UI posts to the backend.
- Tests: `backend/tests/test_caption_endpoints.py` (in-process TestClient, base_url must be
  `http://127.0.0.1:8000`, job ids must be hex).

## Visual identity — FINAL DECISION (user-corrected twice)

Neutral dark, NOT amber/gold, NOT lime/neon:

- bg `#09090a`–`#0a0a0b`, surfaces `#141416`/`#1b1b1e`, lines `#232327`/`#28282c`
- text `#f2f1ee`, muted `#a2a2a8`, quiet `#6d6d74`
- "accent" (`--gold` var name retained everywhere to minimize diff) = `#e9e7e2` off-white
- Primary buttons: plain off-white fill, dark text. Active nav: lighter neutral fill.
- No lime, no neon, no amber rgba tints remaining (verified by grep).
- Follow the reference image for layout only: floating upper-left icon rail, avatar top-right,
  phone-centered composition, calm premium dark atmosphere.

## P6 website truthfulness (done)

`frontend/index.html`: meta description no longer claims "a real editor"; workflow step 03 is now
"Customize captions"; editor section rewritten to caption customization only; timeline mock
replaced with caption-panel mock (preset chips + words row); nav label Editor→Captions;
"Font, size, emphasis & animation" claim reduced to what exists (font/size/color/position).
No remaining "timeline/split/overlays" claims (grep-verified).

## Not done / honest gaps

- No real E2E with actual transcription (needs whisper model download; never ran this session).
- Manual source-language override UI not added (registry + detection + persistence all done;
  only a source-language selector in the UI is missing if wanted).
- Translation captions: NOT implemented (correctly — no fake claims anywhere).
- Animation presets (fade/pop/karaoke) not implemented — only via ASS preset styling.
- Payment work untouched (Dodo later; Gumroad obsolete) — per directive.
- Release build/installer verification not started.

## Environment notes

- Windows machine, repo `C:\Users\RepairTest\Desktop\clpz-actual`, branch `main`.
- Portable Node at `/tmp/clpz-node/...` is wiped on restart; system Node v24 exists and works
  (`node --check` for JS syntax validation).
- A stray `python -m http.server 8791` (frontend preview) may still be running — kill if port
  conflicts arise: `tasklist | grep -i python`, then kill the PID (use `MSYS_NO_PATHCONV=1`
  with taskkill on Git Bash).
- Browser-panel screenshots fail in this environment ("no frames composited") — verify pages
  via `preview_evaluate` computed styles / DOM instead.
