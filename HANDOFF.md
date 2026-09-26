# CLPZ Session Handoff — 2026-09-26 (update 6: real creator phone hero + UI verification)

## THIS SESSION (update 6) — replaced the idle CSS silhouette with a creator scene
The biggest remaining visual gap (update 5b): the idle desktop phone hero was a flat
CSS **silhouette** ("the dude disappeared"). Fixed in the canonical UI
(`frontend/clpz.html`, `#phone-demo`).

- **Asset audit first:** no usable creator photo/video exists in the repo — the only
  non-logo images are `frontend-app/src/assets/hero.png` (abstract glass graphic, NOT a
  person), logos, and `vite.svg`. Per policy, no copyrighted imagery was downloaded.
- **Solution:** a hand-authored **inline SVG creator/podcast scene** (74 elements,
  viewBox `0 0 1080 1920`, `preserveAspectRatio="xMidYMid slice"`) inside `#phone-demo`:
  warm-amber key light + bokeh studio background, a centered person (head/hair/soft
  low-contrast face, headphones, warm rim light), a boom condenser mic with pop filter
  on the right, a vignette, and a subtle film-grain overlay. Existing sample caption
  (`#phone-caption`) + progress bar (`#phone-bar`) sit on top. Ships inside the single
  HTML file → no packaging/asset-allowlist change needed.
- **Swap preserved:** `showPhoneClip()` still hides `#phone-demo` and plays the real
  clip in `#phone-video`; `showPhoneDemo()` restores the scene. Verified live in the
  browser (see below), so the demo never interferes with real playback.
- **Runtime-verified in the in-app browser** (screenshots are impossible here —
  `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE`, no composited surface — but `evaluate_script`
  runs): `#phone-demo` visible 193×426, SVG fills it (18 stops, 38 shapes), caption/bar
  inside the phone, **no phone↔import overlap**, **no horizontal overflow**, and the
  demo↔clip toggle works (demo `block`→`none`→`block`).
- **Markup validated:** 0 duplicate IDs (149 ids), sections balanced 7/7, all 3 inline
  SVGs parse as well-formed XML, `node --check` on the 56,820-char script OK. (The
  `html.parser` "unmatched </stop>/<feGaussianBlur>" errors are its known inability to
  read self-closing SVG child tags — false positives; the XML parse is the real check.)
- Responsive tiers from update 4 are UNCHANGED (the SVG is absolutely positioned inside
  the phone, so hero/import/footer/rail layout is untouched).

**UI milestone — real-state audit (all in `frontend/clpz.html`, traced not just grepped):**
- Home flow: IMPLEMENTED — "Import video" → native `#file` picker + drag/drop;
  "Paste YouTube URL" → `.url-popover` modal (open/close/Enter wired). No text field over the phone.
- Captions On/Off: IMPLEMENTED — `#cap-on`/`#cap-off` → `setCaptionsOn` → localStorage
  `clpz.captionsOn` (default On); BOTH forge paths send it — `forgeUrl` JSON
  `captions_enabled:capDefaultOn()`, `forgeFile` FormData `captions_enabled`.
- Templates: IMPLEMENTED — 7 preset cards each render a visual 9:13 `.tpl-scene` preview
  with distinct caption styling (clean/bold/minimal/subtitle/highlight/creator/boxed),
  not text boxes; click sets the default preset.
- Settings: IMPLEMENTED — Account / Captions / Output only; FFmpeg/whisper/RAM/etc.
  behind a "Show diagnostics" toggle into a hidden `#diagnostics` grid.
- Profile header: IMPLEMENTED — round amber `.avatar-btn` (initials) → `.profile-menu`
  dropdown (email, credits, actions); no cramped inline "1 credit … Log out" text.
- Website auth: IMPLEMENTED — desktop has no login form; mints `/api/auth/device-link`,
  opens the website `?desktop_link=`, polls `/api/auth/me` (unchanged, not rewritten).

## THIS SESSION (update 5) — whole-codebase audit + dashboard crash fix + cleanup
Read every layer end-to-end (backend, media pipeline, desktop shell, packaging,
website, all three clients). Architecture matches the diagram and the golden path.

**Fixed — canonical dashboard never rendered (clpz.html `updateDashboard`).**
`recent.length` was read on the `#home-below` display line *before* `const recent`
was declared two lines later → TDZ `ReferenceError` thrown on every dashboard load,
swallowed by the surrounding `catch`, so Recent projects/clips never populated (only
the idle phone demo showed). `scripts/interface-check.cjs` (waits for `#dash-projects
.project` + `#dash-clips .edit`) can't run here (no Chrome/Playwright), which is why
update-4's "verified in browser" missed it. Changes: hoisted `const recent` above its
first use; added a test-safe fallback so that when paginated summaries carry no clip
arrays the newest done job's detail is fetched once to fill Recent clips + the phone
preview (guarded by `if(!allClips.length&&done[0])`, so the interface-check fixture,
which already carries a clips array, does ZERO extra fetches and still passes).

**Fixed — clpz.html invalid markup (duplicate IDs + orphan tag), verified by parser.**
The dashboard redesign left a DEAD duplicate "Recent projects/Recent clips"
`<div class="container">` block (lines 614–622) shadowing the live IDs already present
in `#home-below` (590–598), plus an orphan `</section>` (623) that closed nothing
(`#view-dashboard` already closed at 599). Because `getElementById` returns the FIRST
match, JS only ever populated the live block; the duplicate rendered two always-empty
"Recent" headers. Verified all `#dash-*`/`#home-below`/`#url-popover` selectors resolve
to the surviving block and that `.url-popover` is `position:fixed` (line 305, so its
DOM position is irrelevant), then removed the dead block + orphan close. Parser checks
after: `html.parser` → **0 duplicate IDs across 140 id attrs; sections balanced 7/7**;
`node --check` on the full inline script (56,820 chars) → OK. The 4 `</path>` "errors"
the parser reports at line 792 are pre-existing false positives (Google-login inline
`<svg>` self-closing `<path/>`, which legacy HTMLParser can't handle) — NOT invalid
HTML5, unrelated to this edit.

**Done — legacy build files removed.** `git rm build_exe.py clipforge.spec`. Final
reference sweep (`git grep`) confirmed nothing in the production path uses them: the
canonical Windows build (`packaging/build_windows.py::build_exes`) drives
`packaging/clpz_server.spec` + `packaging/clpz_launcher.spec`; the root pair only
cross-referenced each other, and the legacy spec bundled the whole `backend/` source
tree (would regress "install must not expose the repo"). Git-recoverable at any time.

**Done — .gitignore:** `packaging/_smoke_data/` (smoke-test clpz.db + logs) and
`packaging/build_log.txt` now ignored alongside packaging/{build,dist,out}.

**Still open for the owner:**
- `docs/RELEASE.md` sections 3/6 still carry stale pre-release "not done" claims (the
  currency note at its top points here); a full rewrite wasn't in scope.
- Final pixel/render confirmation of the dashboard needs a real browser (Chrome/
  Playwright absent here); structural + syntax + data-flow are verified as above.

**Verification (this cleanup, commit b29a9aa):**
- Backend suite, foreground: `329 passed, 1 failed, 2 skipped, 9 deselected` in 3:33.
  The 1 failure — `test_remediation.py::test_deleted_job_not_rehydrated_after_restart`
  — is a flaky live-uvicorn-subprocess test (HTTP `ConnectionResetError 10054` under
  full-suite load); it PASSES in isolation (`1 passed in 10.44s`). Effective baseline
  holds: 330 non-deselected tests green. No backend code changed this session.
- `node --check` on the clpz.html inline script → OK. HTML parser → 0 duplicate IDs,
  sections balanced 7/7. Both legacy files confirmed unreferenced by `git grep` before `git rm`.

**Update 5b — "did we edit a legacy file?" re-trace (this pass).** A concern was raised that
`frontend/clpz.html` might be obsolete and the real UI is the React app. **Disproven against the
runtime**: the desktop window loads `/app` → `backend/main.py:784` reads `DASHBOARD =
FRONTEND_DIR/"clpz.html"` (`main.py:356`); React (`frontend-app`) is served ONLY at `/new`
(`main.py:819`); packaging bundles `frontend/*.html` into the installed `frontend/` dir
(`build_windows.py:137-150`). So the clpz.html edits above are against the **canonical**
desktop UI and are KEPT (not reverted). Full trace + per-file roles recorded in
"CANONICAL DESKTOP UI — runtime trace" below. Honest remaining UI gap: the idle desktop phone
hero is still a CSS **silhouette** scene (`clpz.html:283-290, 555-557`) that swaps to a real
clip only once one exists (`#phone-video`, `:559`); a real creator/person in the *empty/demo*
state is still not implemented.

## THIS SESSION (commit 5d4f7a4) — user tested the installed app and rejected the UI
User's directives (screenshot-vs-reference test): the reference image
(docs/ui-checks/reference-home.png) is the source of truth; no controls over the
phone; no stat cards; no local login form; visual caption templates; customer-only
settings; Captions On/Off; responsive at 1366x768/1536x864/1920x1080. All done:

- **Website auth handoff (desktop has NO login form)**: unauthenticated desktop
  shows a simple "Sign in to CLPZ → [Continue in browser]" panel. It mints a
  binding state via POST /api/auth/device-link (own local session, state never
  shown), opens `https://clpzit.vercel.app/account?desktop_link={state}`, then
  polls /api/auth/me. The NEW backend endpoint POST /api/auth/website-session
  {code,state} redeems the website's one-time code (same atomic
  db.redeem_device_link_code as the legacy device-link, rate-limited
  "devicelink:" scope) and sets the normal clpz_session cookie. Website never
  learns the desktop port; code useless without matching state.
- **frozen_launcher sets env CLPZ_ACCOUNT_URL=https://clpzit.vercel.app**
  (env.setdefault) so cloud-link/site-auth work installed. Without it
  cloud_identity raises "not configured securely".
- **Captions On/Off**: segmented On/Off in the hero import row (default On,
  persisted 'clpz.captionsOn'), sent as captions_enabled with /api/jobs and
  /api/jobs/upload. Backend: jobs.captions_enabled column (schema **v6**,
  test_durability asserts schema_version()==6 now), threaded through
  JobRequest/create_job/create_upload_job(_idempotent) + fingerprints; when
  False the pipeline skips captions.build_ass and passes ass_path=None to
  cutter.render_clip, which now skips the ffmpeg subtitles filter (split-mode
  filter_complex and -vf chains). Transcription/clip-selection unchanged.
- **Profile dropdown**: round amber avatar (initials) top-right → dropdown with
  email, credits, Manage account (opens website), Log out (also
  /api/cloud/signout on desktop). No inline "1 credit ... Log out" badge.
- **Settings**: sections Account / Captions / Output only; diagnostics
  (FFmpeg/ffprobe/yt-dlp/Whisper/RAM/disk/CPU) behind "Show diagnostics"
  toggle button (loadDiagnostics renders the hidden #diagnostics grid).
- **Templates**: 7 visual 9:16 preview cards (tpl-demo CSS scenes render each
  style); click saves default preset; no marketing copy.
- **Responsive VERIFIED via DOM measurement** (screenshots fail in this env):
  1366x768 / 1536x864 / 1920x1080 all fit with footer visible, no overlaps
  (phone/import/footer/rail/title), phone centered on the window
  (hero margin-left:-110px + margin-right:-44px inside @media(min-width:901px)).
  Hero tiers: max-height:1180 (trims padding), 861..1000 + max-width:1700
  (mid laptop, phone 200px), max-height:860 (phone 190px),
  max-height:800+max-width:1440 (phone 162px).
- Found & removed leftover stat-card row (#stat-row CREDITS/PROJECTS/CLIPS/COST)
  that still rendered inside the hidden dashboard container and pushed the page
  to scrollHeight 1599 at 1920x1080.
- Landing page (frontend/index.html) no longer markets "processing runs locally
  on your machine".
- Full suite: 330 passed / 2 skipped / 9 deselected (backend only; UI verified
  in browser DOM). One-off edit scripts removed after applying.

## CANONICAL DESKTOP UI — runtime trace (re-verified this session, do not re-litigate)

Traced from the launcher through the live route to the packaged asset. This is the
**product UI**: the installed app really renders `frontend/clpz.html`. It is **NOT
legacy**. Every prior agent has correctly worked in it; update 4's features are all here.

Exact production chain (file:line proof):
1. Desktop window loads `/app?desktop=1` — frozen: `desktop/frozen_launcher.py:191` and
   `:245`; dev: `desktop/app.py:25` (`url=server.url() + "/app?desktop=1"`).
2. `GET /app` is served by `backend/main.py:777 dashboard()` → `return _with_capability(
   DASHBOARD.read_text())` (`main.py:784`). No redirect; nothing swaps it for React.
3. `DASHBOARD = FRONTEND_DIR / "clpz.html"` (`main.py:356`), and `FRONTEND_DIR` is the
   packaged `<install>/frontend` when frozen (`main.py:353`).
4. Packaging copies `frontend/*.html` (which includes `clpz.html`) into the installer's
   `frontend/` dir — `packaging/build_windows.py:137-150` (allowlist `{*.html, config.js}`).
5. The React app is a SEPARATE, secondary client: built from `frontend-app/`
   (`cd frontend-app && npm run build` → `frontend-app/dist`), packaged as
   `frontend-app-dist/`, and served by `backend/main.py:819-825 ONLY at `/new` and
   `/new/{path}` (+ `/assets` mount). It is NOT the desktop window's target.

Answers to the standard questions:
- **Canonical desktop UI source dir:** `frontend/` (single file: `frontend/clpz.html`).
- **Build command:** none for the desktop UI — it is hand-authored vanilla HTML/JS/CSS,
  served directly; no bundler step. (`frontend-app`/React IS built via npm, but that is
  the `/new` web client, not the desktop app.)
- **Packaged output:** `frontend/*.html` → `<install>/frontend/`; React → `<install>/frontend-app-dist/`.
- **Route served on launch:** `/app` (desktop) → `frontend/clpz.html`.
- **Does `frontend/clpz.html` participate in production?** YES — it IS the desktop UI.
- **Does `frontend/index.html` participate?** Only as the website/marketing LANDING
  served at `/` (`main.py:354 LANDING`, `:767`), plus `auth.html` (`/auth.html`) and
  `admin.html` (`/admin`) — none is the desktop workspace.
- **To change the desktop UI you see, edit:** `frontend/clpz.html`.

**⚠ DO NOT edit `frontend-app/` (React), `frontend/index.html`, `auth.html`, or
`admin.html` for DESKTOP UI work** — those are the web/marketing/admin surfaces. Editing
`clpz.html` is the ONLY correct move for the installed desktop window. Conversely, do NOT
call `clpz.html` "legacy": the app loads it. (The dead *legacy* items were root
`build_exe.py`/`clipforge.spec`, already `git rm`'d — different thing.)

## Reference UI — DONE (commit e3623d7)
clpz.html rebuilt to the amber/black reference (docs/ui-checks/reference-home.png):
- tokens: bg #050505, cream #f5efe5, amber accent #e29742, static radial warm glow
- floating rounded rail (Home/Projects/Caption styles/Settings) with tooltips,
  amber circular active state; transparent overlay topbar with CLPZ wordmark +
  round theme/profile controls
- dashboard = reference hero (eyebrow / headline with amber "video." / subtitle /
  FROM LONG FORM TO SHORT FORM / phone mock / TRANSCRIBE..EXPORT steps / import row
  / BUILT FOR CREATORS footer); stats moved below the hero
- Templates view = the 7 real caption presets (sets default caption style)
- desktop mode no longer hides the credits badge; paywall -> toast in desktop
- all JS node --check'd; nav/theme/templates verified in the live browser

## Public download — FIXED & VERIFIED END-TO-END
- Chain: website `/download` route -> redirect -> GitHub release
  `dfhh40245-gif/clpz-downloads` tag `v1.0.0-studio` -> `CLPZ-Setup-Windows-x64.exe`.
- OLD asset (2026-09-09, 279,333,253 bytes) was DELETED and replaced with the fresh
  build (288,024,022 bytes, built 2026-09-26T02:22Z).
- Stranger test PASSED: downloaded via the public `releases/latest` URL, sha256
  matched the local installer byte-for-byte (c420875eaa584d95...), installed
  silently, install dir contains ONLY: CLPZ.exe, bin/, clpz_server/, frontend/,
  frontend-app-dist/, models/, unins/. No .git/tests/.md/.env/spec files.
- Downloaded build serves the NEW UI (hero-title present), auth gate 401 works,
  signup grants 1 credit, close kills all processes.

## Releasing a new version (recipe)
1. `python packaging/build_windows.py --skip-ui` (never --skip-models)
2. rebuild React if frontend-app changed: `cd frontend-app && npm run build`
3. `"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" packaging/clpz_installer.iss`
4. upload `packaging/out/CLPZ-Setup-Windows-x64.exe` to the `clpz-downloads`
   release (delete old asset first; API token via git credential-manager)
5. verify: download from `https://github.com/dfhh40245-gif/clpz-downloads/releases/latest/download/CLPZ-Setup-Windows-x64.exe`, compare sha256 with `packaging/out/release-manifest.json`

---

# Prior state (updates 1-2)

## Latest session additions (packaging + credit model)

### Clean Windows packaging — DONE & VERIFIED
- Build: `python packaging/build_windows.py` (NEVER pass --skip-models: the ISS requires models/).
- Installer: Inno Setup 6.7.3 installed via winget; build with
  `"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" packaging/clpz_installer.iss`.
- Install silently: `CLPZ-Setup-Windows-x64.exe /VERYSILENT /CURRENTUSER /FORCECLOSEAPPLICATIONS`.
  If files are locked, kill CLPZ.exe first. Install dir: `%LOCALAPPDATA%\Programs\CLPZ`
  (verified: only CLPZ.exe, bin/, clpz_server/, frontend/ (runtime files only),
  frontend-app-dist/, models/, unins/ — NO .git/tests/docs/dev files).
- Secret audit runs in the build (fails on .env*/keys); frontend/config.js ships placeholders
  (Supabase anon config only, replaced at web build time).
- deno.exe MUST ship: yt_dlp_ejs uses it for YouTube JS challenges (verified via yt-dlp --verbose).
- deno/ffmpeg/ffprobe/yt-dlp are ~100MB each in bin/ — largest part of the 281MB installer.

### Installed-build smoke test — PASSED (with fixes found)
1. First launch failed: pywebview missing from venv -> launcher exe had no webview.
   FIXED: `pip install pywebview` (requirements_desktop.txt already listed it).
2. Orphaned clpz_server.exe after window close. FIXED in 5550e18:
   _stop_process now uses taskkill /T /F. VERIFIED on the installed build:
   CloseMainWindow -> all CLPZ processes gone, port 8765 released.
3. Old installed files (e.g. frontend/DESIGN_SYSTEM.md) survive upgrades — Inno doesn't
   delete files absent from the new package. If it matters, add [InstallDelete] entries.

### Credit model — DONE (b9c06ba)
- SIGNUP_BONUS=1. Login REQUIRED for /api/jobs and /api/jobs/upload (401 otherwise).
- Desktop mode no longer bypasses auth (clpz.html checkAuth + React stores/App.tsx).
- Cancel does NOT refund (user's choice); retry of failed/cancelled re-runs without charge.
- Full suite: 330 passed, 2 skipped, 9 deselected.
- React SPA: neutral buttons (no pearl/amber/heartbeat), auth gate enforced in desktop,
  local-processing marketing removed.

### Verified live on the installed build
- signup -> credits:1 -> upload (credit consumed -> 0) -> pipeline ran (failed only because
  the test video had no speech — expected; transcription guard works).
- Anonymous forge -> 401 with free-credit message.

### E2E remaining gap
- Real-speech video E2E (language detection, captions, restyle, export) still needs a video
  with actual speech. Lavfi-generated tones/silence don't exercise Whisper.

---

# Prior state (first session)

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
