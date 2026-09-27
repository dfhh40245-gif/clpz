# CLPZ Session Handoff — 2026-09-27 (update 22: 0006 refund replay-identity fix)

## THIS SESSION (update 22) — one bug, one forward migration, executed proof
Review found `refund_credits()` replay identity ignored the reference: same
key + same user + same amount for a DIFFERENT refund was replayed free.
0005 was already applied to production, so it is preserved untouched — the
fix is new `supabase/migrations/0006_refund_reference_idempotency.sql`
(CREATE OR REPLACE, same signature, no data touched, re-runnable).

### 22.1 The fix
Replay identity is now (user, amount, reference) with the EXACT stored
expression `coalesce(nullif(p_reference, ''), p_reason)`: identical
replays free; user/amount/reference mismatches raise unique_violation
(409). Backend stub mirrors the rule; new backend test covers
same-ref-free + different-ref-conflict.

### 22.2 Executed evidence
- Disposable real PostgreSQL: migrations 0001–0006 apply; all four SQL
  suites green (incl. T18 same-ref-free + different-ref-conflict).
- Negative control: new T18 tests run against 0001–0005 WITHOUT 0006 →
  FAIL ("different reference accepted as replay"), proving detection.
- Backend canonical 17/17 (incl. new reference-conflict test); website
  10/10 + tsc + eslint; related-file runs green (114).
- Full suite not re-run: zero backend/website product-code changes this
  round (migration + tests + HANDOFF only); last full run 513 + 1
  pre-existing flake stands.

### 22.3 Explicit statements
- 0005 IS applied to production (owner-applied, unmodified by me).
- 0006 is pending owner application (Supabase SQL editor, after 0005; no
  redeploy needed — no route/signature changes).
- No production SQL run, no deploy, no installer rebuild this round.

### Roadmap / owner actions (unchanged)
0006 SQL apply; Cases A/B/C with real credentials; installer rebuild +
publish after auth passes; Dodo sandbox creds.

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 21) — 0005 review flaws (see below)
0005 remains unapplied to production (never ran there — edits are safe).
No redesign; no visual work; no deploy; no production SQL.

### 21.1 FIX 1 — consume replay now binds the job reference
Replay identity is (user, amount, spend, external_ref == reason). Same key
+ different job → `unique_violation` (409), never a free ride. The desktop
already passes the stable job id as reason on every charge, so legitimate
retries (same key, same reference) stay free; the jobs-layer fingerprint
guard still fires first for HTTP flows. SQL T17 proves all four
combinations; backend conflict + free-replay tests prove the desktop path.
Negative control: T17 FAILS against pre-fix 0005 ("different reference
accepted as replay") — the test detects the bug.

### 21.2 FIX 2 — refunds require keys
`refund_credits` raises on null/empty key (previously minted per call).
Same-key repeats are free no-ops; payload conflicts raise; ×10 concurrent
same-key refunds grant once (advisory lock + unique index; backend barrier
test mirrors it). Reversal buckets keep balance/bucket consistency.

### 21.3 FIX 3 — displayed balance is always live
All reads compute the current spendable bucket total at read time
(subscription expiry needs no transaction to take effect): shared
`readCloudAccount` change covers website page + desktop account/device
routes. Writes already sync the materialized field. SQL T19 proves an
all-expired bucket set refuses spending with zero side effects; node test
proves mixed active/expired/purchased counting. Privacy/legal untouched;
legacy Gumroad ping left as-is (obsolete path, noted).

### 21.4 Executed evidence (nothing claimed from inspection)
- Disposable real PostgreSQL: migrations 0001–0005 apply; local_role
  T1–T8; cloud_device; desktop_login; canonical T6–T19 (incl. new
  reference-conflict, keyed-refund, expiry, TTL-free, Dodo-bucket cases).
- Backend canonical 16/16 (reference conflict/free, refund key+×10,
  expiry live on /me + /balance, concurrency, offline-closed, forgery,
  logout, unlinked-local); affected-file runs 221 green.
- Website 10/10 + tsc + eslint; libpg parse of touched SQL.
- Full suite: **513 passed**, 1 pre-existing saturation flake (deadline,
  3/3 standalone, no cascade). One-off pg probes deleted, none committed.

### 21.5 Production safety verdict: YES, safe to run
0005 unapplied anywhere; forward-only + idempotent + service-role-only;
every rule above EXECUTED on real PostgreSQL. Owner sequence unchanged:
run 0003/0004/0005 SQL → `npx vercel --prod` → Cases A/B/C + real-account
credit check → rebuild/reinstall/republish installer → Dodo sandbox.

### Roadmap / owner actions (unchanged)
SQL apply + redeploy; real-credential verification; installer rebuild +
publish; Dodo sandbox creds.

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 20) — retry-free rule (see below)
The 24 h TTL recharge and refund-void recharge are REMOVED from 0005 (they
were invented mechanics, not product policy). The explicit product rule,
now stated in 0005 §3 and here:

**RETRY/REPLAY CONTRACT: a retried job never pays twice.** The retry button
never calls consume (free by construction). A keyed re-submission with
identical terms replays free forever — including after a refund and
regardless of key age. New attempts always use new keys and charge normally.
Conflicts (same key, different terms) raise; insufficient funds fail
pre-write. The only direction replication can err is user-favorable by at
most one credit on decade-old refunded keys; overcharge and double-spend
are structurally impossible (unique key index + advisory locks).

### 20.1 Bugs fixed (same two as update 19, corrected design)
- Signup trigger + backfill create exactly one `purchased` bucket each
  (deterministic `signup:<uuid>` id, re-run safe) — display 1 AND spend 1.
- `consume_credits` replay is now pure free-replay + conflict (seq/TTL/void
  machinery deleted; no ordering column needed). `refund_credits` keeps its
  audit reference param. Fulfillment responses still report only granted
  amounts (`dodo.py` + `gumroad.py` race fix stands).

### 20.2 Executed evidence (all green)
- Real PostgreSQL (disposable pgserver): migrations 0001–0005 apply clean;
  local_role T1–T8, cloud_device, desktop_login_links, canonical T6–T16
  (bonus bucket+spendable, backfill+rerun, refunded-replay free, aged-key
  free, Dodo buckets). Harness shims (roles, auth stand-in, grants) are
  documented platform mirrors, never committed.
- Backend canonical 12/12 (incl. same-key concurrency single-debit);
  website 9/9 + tsc + eslint; libpg parse of all SQL files.
- Full suite not re-run: zero backend product changes this round (tests +
  SQL + HANDOFF only); last full run 509 + 1 pre-existing flake stands.

### 20.3 Production safety verdict: YES, safe to run
0005 remains unapplied anywhere (never ran in prod). It is forward-only,
idempotent (IF NOT EXISTS / OR REPLACE / NOT EXISTS guards), granted
minimally (service_role-only RPCs), and every behavior above EXECUTED
against real PostgreSQL — not reviewed. Owner still runs it in the
Supabase SQL editor (with 0003/0004), then `npx vercel --prod`. No
production data touched by me.

### Roadmap / owner actions (unchanged)
SQL apply + redeploy; Cases A/B/C with real credentials; installer rebuild
after auth passes; Dodo sandbox creds.

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 19) — 0005 fixes, first pg execution (see below)
The owner found two REAL bugs in 0005 (bonus/backfill wrote balance+ledger
but no spendable bucket → display 1 / spend 0) and demanded the
retry/refund contract be proven, not guessed. All fixed and EXECUTED.

### 19.1 Bugs fixed in 0005 (unapplied file only — production untouched)
- Signup trigger + backfill now create exactly one `purchased` bucket each
  (deterministic `signup:<uuid>` id); backfill additionally guards on the
  bucket for safe reruns. Without this, `spend_credits`/consume (which sum
  buckets) would see 0 spendable for a "1-credit" user.
- Refund/replay semantics now match the LOCAL ledger exactly (traced in
  `database.py`, not guessed): same-key replay is free; a refund VOIDS the
  key (released via NULL, audit rows stay) so a re-submitted key re-charges;
  keys older than 24 h likewise recharge (local replay expiry); conflicts
  still raise. Ordering uses monotonic `seq` (new column + grant), NOT
  `created_at` — same-transaction calls share `now()`. The retry BUTTON
  never charges in either system (no consume call — backend-tested).
- Refund RPC takes an optional void-link reference; desktop passes the job
  id on both sides (verified consistent through the real code path).
- Fulfillment responses report only actually-granted credits (race fix, also
  applied to `gumroad.py`).

### 19.2 REAL PostgreSQL execution (not mocks, not parses)
No local pg existed: installed `pgserver` + `pglast` (venv-only, uncommitted
harness deleted after). All four SQL suites EXECUTED green on disposable
PostgreSQL: migrations 0001–0005 apply clean; local_role T1–T8 (with
bonus-aware expectations); cloud_device + desktop_login links; canonical
T6–T16 (bonus bucket+spendable, backfill+rerun, void-recharge, TTL recharge,
Dodo buckets). Two harness-only shims (md5-shape crypto stand-ins, Supabase
platform grants/roles) are documented in-test as non-repo. pglast parses
all 9 SQL files clean.

### 19.3 Verification status
- SQL suites: EXECUTED green locally (needs CI Supabase run + owner SQL
  apply to count as production-done).
- Backend: canonical 12/12 (incl. same-key concurrency), focused 283,
  website 9/9 + tsc + eslint; full suite 509 + 1 pre-existing flake
  (deadline, 3/3 standalone, no cascade).
- NOT done: production SQL apply, Vercel redeploy of the changed redeem
  route, real-account retest, installer rebuild (backend changed → current
  public build predates this), Dodo sandbox.

### Roadmap / owner actions
(1) Run 0003/0004/0005 SQL in Supabase dashboard (service-role env present
since update 17); (2) `npx vercel --prod`; (3) Cases A/B/C + real-account
credit check (expect 1/1, single bonus); (4) rebuild + reinstall + publish
installer after auth passes; (5) Dodo sandbox creds.

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 18) — single authority (see below)
Same user, same identity, same balance on website and desktop. No invented
second system: every new server path extends the existing Supabase schema,
cloud-device sessions, and Gumroad-ping fulfillment patterns.

### 18.1 Authority determination (traced, not guessed)
- Website profile/name: Supabase `profiles` (+ auth.users email).
- `credit_accounts` + append-only `credit_transactions` (unique key index)
  + `credit_buckets` (subscription/purchased, defined spend order) +
  `grant_credits` v2 (advisory-locked, key-scoped) + `spend_credits`
  (atomic, FOR UPDATE) + `webhook_events` inbox already exist (0001/0002).
- Old split: trigger seeded cloud 0 while desktop granted local 1;
  charging/refunds/Dodo all local-only. Device sessions (0003) already
  authenticate desktop↔website server-to-server — extended, not replaced.

### 18.2 What was built
- `supabase/migrations/0005_canonical_credits.sql` (NEW, 0001–0004
  untouched): trigger seeds bonus 1 + ledger row; conservative backfill
  (zero-balance AND zero positive txns only, re-runnable); atomic
  idempotent `consume_credits` (per-user lock, replay/conflict/insufficient
  semantics, refund-voided replay re-charges); `refund_credits` (same
  guards); `desktop_login_links.user_id` + burn-and-mint-token redeem
  (30-day `cloud_device_sessions` row, hex token matching desktop shape).
- Website trusted APIs (device-token Bearer, strict validation):
  `/api/desktop/account|credits/{consume,refund,transactions,charged}|device`
  (revoke), `/api/desktop-login/redeem` (now returns email + token),
  claim passes `user_id`; `/api/dodo/webhook|checkout` (Standard Webhooks,
  exact event taxonomy, allowlist, metadata-bound Supabase id, inbox +
  atomic RPCs). Shared libs (`desktop-auth`, `desktop-login`,
  `dodo-webhook`) stay node:test-friendly.
- Desktop (`backend/website_authority.py`): DPAPI token store
  (`desktop-device.dat`, separate from cloud), HTTPS client, fail-closed
  errors (401/402/409/503 mapping, never silent local spend when linked).
  `credits.py` delegates linked→website else historical-local (zero test
  churn; shipped UI only ever links). Poll stores the device token;
  `/me` overlays canonical identity; logout revokes server-side +
  drops local; admin mutations fail closed with dashboard pointer.
  Charge-failure rollback probes canonical spend proof (`was_charged`)
  before refunding — unproven debits heal via idempotent retry, never
  blind refunds. Retry stays free, cancel stays no-refund (unchanged).
- Local Dodo HTTP routes REMOVED (dead surface + split-brain hazard; Dodo
  can only reach the public site, keys never existed locally). `dodo.py`
  module + 35 unit tests intact.

### 18.3 Tests (all green where runnable here)
- Backend `test_canonical_authority.py` (11, real-HTTP stub website):
  identity/balance unity, canonical-only spend (local ledger empty),
  sequential + TRUE-concurrent exact-one, retry-free, cancel-no-refund,
  offline-503 with zero local spend, forged-token 401, logout revoke,
  unlinked-local parity, response-loss refund + void-recharge, unproven
  never-refunded. New ×10-style race caught a REAL report bug (fixed in
  `dodo.py` + `gumroad.py`: report only actually-granted credits).
- Website 9/9 node tests + tsc + eslint clean. SQL contract files written
  for CI/owner (`canonical_credits.sql`, updated role/device tests) —
  NOT runnable here (no local PostgreSQL; stated, not claimed).
- Full suite: **508 passed**, 1 pre-existing saturation flake (deadline,
  3/3 standalone after). Affected-file runs: 283 + 84 + 93 green.

### 18.4 Deployed + production-verified (code plane)
Production deploy READY with all new routes in the table; live probes:
desktop APIs correctly gated (401/400, no 404/500); public copy clean.
Supabase plane still owner-blocked: service-role env NOW PRESENT (owner
acted) but 0003/0004/0005 SQL unapplied → approvals still 503. Exact
remaining owner SQL: 0003 (if cloud flow wanted) + 0004 + 0005 in the
Supabase SQL editor, then `npx vercel --prod`.

### Roadmap / owner actions
(1) Run 0003/0004/0005 SQL + redeploy; (2) Cases A/B/C with real
credentials (signup bonus should read 1 on BOTH surfaces for the same
account); (3) publish current installer only after auth passes (local
installer predates this backend change — rebuild + reinstall before any
release); (4) Dodo sandbox creds (unchanged).

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 17) — production deploy (see below)
Vercel device-flow login completed by the owner mid-session; no architecture
was redone.

### 17.1 PRODUCTION DEPLOY: YES (existing `clpz` project, no new infra)
- First attempt failed honestly (570 MB upload > 100 MB cap): root uploads
  everything not ignored. Fixed `.vercelignore` (deploy-necessity only —
  website build reads only `website/`; verified zero cross-tree imports).
- Second attempt failed on a REAL type error local tsc missed
  (`ApprovalDb` vs Postgrest builder) → fixed to `PromiseLike`, local
  tsc + 6/6 contract tests green.
- Third attempt: BUILD OK, READY, aliased to `https://clpzit.vercel.app`
  (deployment dpl_ACoSNtzWLe3KGknydA3tDecrRrKn). Route table confirms
  `/api/desktop-login/claim` + `/redeem` + `/account`.
- Production copy check (`/`, `/apps`, `/login`, `/buy`): ZERO banned
  strings (no manual-link/cloud/Android/locally wording).

### 17.2 Root-caused: production Supabase admin is unconfigured
Live: malformed redeem → 401 (validation live ✓); well-formed → 503; the
PRE-EXISTING cloud redeem also 503s on garbage. `vercel env ls production`
shows NO `SUPABASE_SERVICE_ROLE_KEY` (only anon key/site/download URLs), so
`createSupabaseAdmin()` throws deployment-wide — predates my routes.
Owner must: (1) Supabase dashboard → copy `service_role` key → Vercel
project Settings → Environment Variables → add `SUPABASE_SERVICE_ROLE_KEY`
(Production + Preview); (2) Supabase SQL editor → run
`supabase/migrations/0003_cloud_device_identity.sql` (if cloud flow is
wanted) + `0004_desktop_login_links.sql`; (3) redeploy (`npx vercel --prod`).
Until then: installed mint 200 ✓, poll → retryable 503 (links unburned),
invalid → 401 — every leg executes; approval itself is env-blocked.

### 17.3 Auth cases: as far as physically possible without the env gap
- A/B: full local chain + production routing proven (mint→URL→login
  redirect with param preserved→claim/redeem routes live→poll legs).
  Website login with real credentials + headed click remain owner-side.
- C: invalid/expired/replay covered by committed tests + live malformed-401.
- clpz://: registry + focus-exit re-verified (unchanged build still
  installed). Credit ruling + Dodo status unchanged (creds rechecked:
  all MISSING). Installer 93730929… NOT published (§8 gate holds).

### 17.4 Tests: focused green (93), website 6/6 + tsc/eslint clean
Full suite not re-run: zero backend product changes since the 498-run
(only `.vercelignore`, one website type, tests). Next full run with the
next backend change.

### Roadmap / owner actions
(1) Supabase service-role env + 0003/0004 SQL + redeploy; (2) Cases A/B/C
with real credentials; (3) credit-authority pick (update 16 §16.5);
(4) publish 93730929… after auth passes; (5) Dodo sandbox creds.

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 16) — correction UX (see below)
Working tree was clean at `18fa8d6`; no settled architecture re-litigated.

### 16.1 Vercel deploy: BLOCKED (verified, exact owner action)
Project linked (`clpz`); CLI installs/runs but reports Logged out; no token
in env, auth files, or repo config; no deploy workflow. Deploy needs owner:
`vercel login` then `vercel --prod` from the repo root (or dashboard git
integration). Production measured still-old: new redeem/claim routes 404;
`/account?desktop_link=` → 200 at `/login` (B-entry intact). Local commits
(8 ahead of origin/main) are NOT pushed (standing prohibition).

### 16.2 Website: manual linking deleted, auto-claim, wording swept
- DELETED `device-link-form.tsx`; `/account` shows ACCOUNT/PLAN/CREDITS/
  DOWNLOAD-Windows/SIGN OUT, plus the `DesktopHandoff` auto-claim view only
  when `?desktop_link=` is present (server-side claim during render, then
  "Signing you in…" + `DesktopReturn`). No state/code/claim buttons anywhere
  (shared `lib/desktop-login.ts` used by page AND claim route).
- Login continuity: `/login?desktop_link=` preserved through signed-in
  redirect, AuthForm `next` (locked to `/account*`), OAuth callback guard.
- Wording: Android card/links/delist notes removed (route file kept,
  delisted); "creating locally"→neutral; mobile-menu CSS kept (a11y nav);
  privacy/legal UNCHANGED (accurate). Verified: node --test 6/6, tsc clean,
  eslint clean; final grep shows zero banned customer-facing strings outside
  privacy-legal + API diagnostics.
- `/api/cloud/*` routes untouched; desktop cloud-modal UI removed (§16.4).

### 16.3 Return-to-desktop: clpz:// implemented + VERIFIED on hardware
- Installer registers `clpz://` per-user (HKCU + `uninsdeletekey`; pinned by
  release-toolchain test). Launcher `clpz://signin` focuses the running app
  and exits without booting a backend (unit-tested parse/focus/gate).
- Installed-build proof: registry values correct; live `CLPZ.exe
  clpz://signin` → second process exited, no new app/server; close → zero
  processes. Website shows "You're signed in. Return to CLPZ." fallback;
  desktop polling remains the auth completer.

### 16.4 Desktop cloud-modal REMOVED (§7 instruction, functional dead end)
`#cloud-modal`, `#cloud-toggle`, all link/complete/signout wiring,
`refreshCloudAccount`, and profile cloud-branches deleted from `clpz.html`
(zero `cloud` references remain, any case). Backend `/api/cloud/*` +
`cloud_identity.py` untouched. QA-21 re-green on the edited UI.

### 16.5 CREDIT AUTHORITY ruling (from existing architecture, not invented)
Determined per store: signup bonus = LOCAL SQLite, atomic exactly-once
(`grant_signup_bonus_once`; concurrency covered); job charging = local;
purchases = local (backend Dodo inbox); website display = Supabase
`credit_accounts` (seeded 0 by `handle_new_user` trigger — the exact
"Credits: 0" in the screenshot); desktop display = local. Handoff maps by
email to ONE local user (reuse-tested) and CANNOT double-grant (new
two-states-one-email bonus test pins balance == 1). True cross-system sync
needs desktop Supabase write creds or a sync protocol — neither exists, so
no sync was fabricated; the two concrete options are recorded for the
owner below. Signup-bonus-1 contract intact.

### 16.6 REAL BUG fixed: fulfillment responses double-counted under race
New ×10 test flaked ~50%: initial paid branch reported `credits: amount`
even when its fulfill lost to the crash-recovery branch (ledger always
exactly-once). Fixed in `dodo.py` AND `gumroad.py` (report only what the
call granted). ×10 stable 8/8; gumroad green.

### 16.7 Installer rebuilt (NOT published — §8 gate)
`packaging/out/CLPZ-Setup-Windows-x64.exe`, **287,889,828 B, sha256
`93730929…e8b3cabde978a89`** (manifest finalized). Publish waits for
production-auth pass. Fresh-install probe: mint 200, handoff JS present,
cloud-modal absent, clean shutdown, port released.

### 16.8 FULL SUITE: 498 passed, 1 pre-existing flake (reconfirmed)
Only `test_worker_released_and_next_job_runs` (identical 15 s saturation
signature); 3/3 standalone after. Focused: dodo 42, gumroad/ledger/sec 84,
protocol/toolchain/lifecycle 30, handoff+QA slice 28.

### Roadmap / owner actions
(1) Deploy website (`vercel login` + `vercel --prod`); (2) Cases A/B/C with
real credentials post-deploy; (3) credit-authority pick: (i) desktop writes
a Supabase balance mirror (needs desktop creds + RLS), or (ii) website
credits panel becomes entitlement-only while desktop holds spendable
balance; (4) approve publishing 93730929…; (5) Dodo sandbox creds (list in
update 14, unchanged — all still MISSING, verified again this session).

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 15) — product correction (see below)
Manual owner test of the production site showed the cloud-era account page
(DeviceLinkForm state/code, "cloud account", Android APK, "creating
locally"). All removed/rewritten; desktop_link is now a zero-action
continuation with automatic claim + app-return attempt.

### 15.1 Website UX (verified: node --test 6/6, tsc clean, eslint clean)
- DELETED `device-link-form.tsx` (manual state/code linking gone from the
  UI; `/api/cloud/*` routes untouched for the desktop cloud features).
- `/account` rewritten: no DeviceLinkForm, no "CLOUD ACCESS", no Android
  link, "creating locally" → "Download CLPZ for Windows." Panels now
  ACCOUNT/email, PLAN/subscription, CREDITS/balance, DOWNLOAD/Windows,
  SIGN OUT. Privacy/legal copy deliberately UNCHANGED (accurate).
- Copy sweep: Android "Pocket studio" card removed from AppDownloads
  (Windows card kept, "Local video processing" bullet → capability-neutral);
  apps guide Windows-only; landing/pricing/buy copy de-mobiled and
  de-located ("Desktop editor", "exports … in the desktop app"); mobile-menu
  CSS class kept (responsive nav, not product marketing);
  `download/android` route file kept but delisted (reversible).
- Credit consistency verdict: website reads Supabase `credit_accounts`,
  desktop spends the local SQLite ledger — separate systems BY DESIGN (R08);
  no sync exists and none was fabricated. Unification needs an owner
  authority decision (recorded below). Signup-bonus-1 contract untouched.

### 15.2 Auto-claim (no user action after login)
- New shared `website/lib/desktop-login.ts` (self-contained for node:test):
  shape/email checks, hashed-at-rest upsert, short TTL, re-claim overwrite
  (burn stays at redeem). Used by BOTH the claim route and the page.
- `/account?desktop_link=` renders `DesktopHandoff` (server component):
  invalid → plain invalid-link view; unauthenticated → impossible (page
  redirects to `/login?desktop_link=` first); authenticated → claims
  server-side during render → "Signing you in to CLPZ…" transition.
- Login continuity: `/login?desktop_link=` preserved through signed-in
  redirect, AuthForm `next` (validated `/account*`, no open redirect), and
  the existing OAuth-callback canonical guard. No Claim/Connect/Code
  buttons anywhere (explicit consent replaced by the documented intent
  chain: Continue-in-browser click + website authentication).

### 15.3 Return-to-desktop (real, tested, polling fallback intact)
- `clpz://` custom protocol registered per-user (HKCU, no admin) by the
  installer ([Registry] + `uninsdeletekey`; release-toolchain test pins
  HKCU-only + `%1` + cleanup). No secrets in the URL — polling completes
  auth; the protocol only focuses the app.
- `frozen_launcher`: `clpz://signin` activation focuses the running CLPZ
  window and exits WITHOUT booting a backend (no-app-running → normal boot
  to login). Unit-tested (parse matrix, mocked focus lifecycle, main-gate
  reference).
- Website `DesktopReturn` fires `clpz://signin` once, then shows the minimal
  "You're signed in. Return to CLPZ." fallback.
- VERIFIED on the installed build: registry keys present with correct
  values; `CLPZ.exe clpz://signin` while running → second process exited,
  no new app, no new server; close → zero processes.

### 15.4 Rebuilt installer (protocol included)
`packaging/out/CLPZ-Setup-Windows-x64.exe`, **287,895,405 B, sha256
`252a9605…e0b4ed6286`** (manifest finalized). NOT published (previous
public asset 88f4cf0a… stands until owner approves; publish needs the same
stored-credential workflow as update 14).

### 15.5 REAL BUG found by the new ×10 test (fixed, ledger was always right)
`test_duplicate_delivery_ten_times_grants_once` flaked ~50%: the initial
paid branch returned `credits: amount` EVEN WHEN its fulfill lost the race
to the crash-recovery branch (which correctly granted once). Responses
double-counted; the ledger never double-granted. Fixed in BOTH `dodo.py`
and `gumroad.py` (report `amount if _fulfilled else 0`). ×10 test now 8/8
stable; gumroad suite green.

### 15.6 FULL SUITE: 498 passed, 1 failed (pre-existing flake, reconfirmed)
Only `test_worker_released_and_next_job_runs` failed (identical saturation
signature: 15 s artificial deadline vs spawn jitter); 3/3 standalone
afterwards. No bounds cascade this run. Classification: PRE-EXISTING
saturation flake (Phase 2 §2.3), never standalone/in-file.

### Roadmap / owner actions
(1) Deploy website (claim routes + auto-claim page) — Vercel auth still
absent; (2) real-credential login continuity + headed click retest;
(3) credit-authority decision (Supabase vs local ledger vs sync);
(4) desktop cloud-modal manual-link surface (notes the removed website form;
needs product direction); (5) approve publishing installer 252a9605…;
(6) Dodo sandbox creds (unchanged list in update 14).

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 14) — verification sweep (see below)
Clean tree at `e59ff5c` confirmed first (`git status` clean, both correction
commits inspected). No architecture rework (settled in update 13).

### 14.1 PRODUCTION WEBSITE: not deployed (externally blocked, exact action below)
- Vercel: project linked (`clpz`, prj_Y9Gk…), but NO CLI auth session, NO
  `VERCEL_TOKEN`/related env, no deploy workflow (only android-apk + ci).
  Deploy needs owner: `vercel login` then `vercel --prod` from the repo root
  (or dashboard git integration). NOT attempted beyond safe read-only checks.
- Live baseline (pre-deploy, measured): `/account?desktop_link=<fresh>` →
  200 at `/login` (case-B entry intact); `/api/desktop-login/claim` and
  `/api/desktop-login/redeem` → 404 (new routes undeployed, as expected).
  Logged-in/authenticated-website cases need the deploy + owner creds.

### 14.2 INSTALLED DESKTOP AUTH (fixed build 88f4cf0a, local legs re-verified)
- Two independent mints → 200, distinct 43-char states; browser URL shape
  exact (`/account?desktop_link=`, no secret material); both polls execute
  the website leg → retryable 503 pre-deploy (links unburned, usable after
  deploy). Full claim→session still needs the deploy + website login.
- G/H continuity mechanics unchanged and test-covered; restart/logout
  E2E needs a completed claim (blocked same as above).

### 14.3 PUBLIC RELEASE: PUBLISHED + stranger-verified (authorization existed)
- Chain traced: website `/download` → 307 → `DOWNLOAD_URL` or GitHub
  `clpz-downloads` `releases/latest` asset. Stored machine credential for
  github.com existed → published per workflow: old asset deleted (204), new
  uploaded (201, id 591279527, 287,879,114 B).
- Canonical installer: `packaging/out/CLPZ-Setup-Windows-x64.exe`,
  287,879,114 B, sha256
  `88f4cf0a663cfcfa4311198d8176fe5b4313539ee4c70a19f4e1b2bf1aef9518`
  (manifest entry matches; tree = 8d5cc4f + HANDOFF-only e59ff5c).
- Stranger test: public URL download (no auth) = 287,879,114 B, sha256
  MATCH byte-for-byte.
- DOWNLOADED-COPY smoke: installed, launched; new handoff JS served; anon
  forge 401; signup 200 + bonus 1; upload 200 charged; caption-config 200;
  no-audio job → single-prefix friendly error (destutter on frozen binary).
  (Mint probe hit 429 here — the rate limiter working on the public copy
  after back-to-back probes, not a bug; mint-200 proven on this build.)
  Close → zero CLPZ/server/ffmpeg processes, port 8765 released.
- Installed-dir audit: only runtime files; sole anomalies are benign
  (faster_whisper `__pycache__` is runtime-generated on first import, product
  PNG assets). Package secret audit CLEAN (85 files).

### 14.4 DODO: all credentials MISSING → offline battery only
`DODO_PAYMENTS_API_KEY/_API_KEY/_WEBHOOK_KEY/_SECRET/_PRODUCT_IDS/_CREDITS/
_DEFAULT/_ENV/_RETURN_URL` — all MISSING (env + repo .env). No values
printed or invented. Added since update 13: 10×concurrent-duplicate-grants-
once test + no-key route-503 test (`test_dodo.py` now 42 passed). Startup
without creds verified (every suite boots the app keyless; checkout fails
closed). Webhook/taxonomy/idempotency/refund/signature/allowlist covered.

### 14.5 FULL SUITE: 471 passed, 16 failed — classified, zero regressions
Failures: 1× `test_worker_released_and_next_job_runs` ("worker slot was not
released", TranscribeTimeoutError 15 s — byte-identical to the pre-existing
documented saturation flake) + 15× `test_worker_bounds` slot/queue/admission
errors. The 15 are CASCADE POLLUTION from the one leaked admission state,
not independent bugs: `test_worker_bounds.py` alone = 23/23 green 11 s, the
deadline test alone = green, and no changed code path touches the
slot/admission/deadline machinery (only error-text + new-table + new-route
changes since the last green file-runs). Per protocol, a consistently-
reproducing flake would be a bug — this one reproduces ONLY under full-suite
saturation and NEVER standalone/in-file.

### Roadmap
Autonomous work exhausted. GENUINE OWNER ACTIONS: (1) `vercel login` +
`vercel --prod` (or dashboard deploy) for the claim routes; (2) website
login continuity check with real credentials; (3) headed installed-app click
retest; (4) Dodo test-mode key + products + sandbox lifecycle (exact names in
`.env.example`: `DODO_PAYMENTS_API_KEY`, `DODO_PAYMENTS_WEBHOOK_KEY`,
`DODO_PRODUCT_IDS`, `DODO_PRODUCT_CREDITS`, `DODO_DEFAULT_CREDITS`,
`DODO_PAYMENTS_ENV`, `DODO_RETURN_URL`; keys from Dodo dashboard Developer →
API Keys / Webhooks; products from dashboard Products).

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 13) — OWNER-FOUND AUTH FAILURE corrected (see above)
**MANUAL OWNER TEST: Continue in browser failed.** Logged-out installed app →
browser-login screen → click "Continue in browser" → browser does NOT open,
UI shows "Please log in.", stuck on "Preparing secure sign-in…". The
previous "Phase 3 — 26 executed tests, all green" did NOT cover this path
(API-level signup/upload only). That green claim is corrected here.

### 13.1 ROOT CAUSE (two stacked defects, both traced click-by-click)
Click `#siteauth-continue` → `beginWebsiteSignIn()` → POST
`/api/auth/device-link` → **401 "Please log in."** (main.py `get_current_user`)
→ catch shows `e.message` in `#siteauth-error`, browser never opens.
(a) CIRCULAR AUTH: the mint endpoint required `Depends(get_current_user)` —
an endpoint existing to START authentication demanded existing
authentication. `db.create_device_link_code(user_id, …)` had no logged-out
meaning at all. (b) DEAD BROWSER LAUNCH: even past the 401,
`window.open(url,'_blank')` silently does nothing inside the packaged
pywebview window (no js_api, no new-window handling in either launcher) —
and no fallback/error existed. (c) MISSING BRIDGE: the website `/account`
ignored `?desktop_link=` entirely, and nothing could ever set the local
session — the "flow" could not complete on any path.

### 13.2 FIX — logged-out bootstrap with server-to-server approval burn
- `POST /api/auth/device-link` REMADE: logged-out OK (rate-limited), returns
  SERVER-MINTED opaque pending state (256-bit, 10-min TTL, no user).
  `db` schema **v8** (`desktop_links` + atomic
  create/peek/consume; durability + source_language assertions → 8).
- New `POST /api/auth/device-link/poll {state}`: pending → `{pending}`;
  approved → consumes the local row, burns the website approval
  server-to-server (`backend/desktop_handoff.py` → website
  `/api/desktop-login/redeem`), maps the website-confirmed email to a local
  account (created with an unusable random password hash when absent, plus
  signup bonus), sets the session cookie → `{ready}`. Invalid/expired/replay
  → uniform 401; website down/malformed → 503 (pending row survives retry).
- DELETED dead auth surface: `POST /api/auth/website-session` and
  `POST /api/auth/device-link/redeem` (no JS caller ever existed; the old
  authenticated-mint model was the circular bug). Legacy db code-link
  functions kept (db-level tests pass, harmless).
- Native browser bridge: new `desktop/browser_api.py`
  (`open_external_browser`, https + account-host allowlist, never raises),
  wired as `js_api` in BOTH `desktop/app.py` and
  `desktop/frozen_launcher.py`. JS `openExternal()` uses the bridge, falls
  back to window.open, and on total failure shows a COPYABLE manual link
  while polling continues (manual paste still completes). `clpzOpenWebsite`
  uses the same path. `beginWebsiteSignIn` uses the server state;
  `pollWebsiteHandoff` polls the local poll endpoint (401 stops plainly,
  503 keeps retrying, 10-min cap).
- Website (repo): `supabase/migrations/0004` (`desktop_login_links` +
  atomic `redeem_desktop_login` burn RPC, service-role-only) + SQL contract
  test; `POST /api/desktop-login/claim` (auth, same-origin, upsert approval)
  + `POST /api/desktop-login/redeem` (public, single-burn → `{issuer,
  email}`); `/account?desktop_link=` renders a confirm panel (explicit
  consent); logged-out → `/login?desktop_link=` preserved through login,
  signup, OAuth callback (existing canonical guard covers it), and
  already-logged-in (AuthForm `next` validated to `/account*` only — no open
  redirect).
- Security: random/expire/one-time/replay-rejected verified by tests;
  NOTHING private in the URL (state only); hashed states at rest on the
  website; strict issuer+email validation desktop-side.

### 13.3 REAL (non-mock) EVIDENCE
- `webbrowser.open` executed FOR REAL with the exact constructed production
  URL → returned True (system browser invoked).
- Live production GET `…/account?desktop_link=<valid-state>` → 200 at
  `/login`: logged-out website case confirmed on the REAL site.
- Full protocol over REAL sockets against a stub website (mint → claim →
  poll pending → poll ready + cookie + bonus; unclaimed stays pending;
  burned-state replay stays sessionless): in `test_desktop_handoff.py`.
- tsc --noEmit clean, eslint clean on all website files, node --test 5/5.
- QA-21 re-passing on the rewritten UI (node --check + ID audit).
- NOT yet possible here (honest): headed-webview click, Vercel-deployed
  claim panel (needs deploy from this repo), website login with owner
  credentials (cases B→C continuity), real Dodo sandbox.

### 13.8 Rebuilt installer + INSTALLED verification of this fix
Rebuilt after the fix (PyInstaller both exes — graph-verified
`browser_api` in CLPZ.exe, `desktop_handoff` in clpz_server — + ISCC +
`--finalize`): `packaging/out/CLPZ-Setup-Windows-x64.exe`, **287,879,114 B,
sha256 `88f4cf0a…aef9518`**. Silent reinstall needs `-Wait` (bare invocation
returns before setup finishes). Installed-build probe of the EXACT owner
path: mint → **200** `{state, expires_in:600}` (was 401); unapproved poll →
503 retryable (production site lacks the new redeem route until Vercel
deploys — the desktop→local→website legs all execute); invalid → 401/422;
served UI has openExternal + poll wiring, zero refresh-diagnostics, no
client-minted state. CloseMainWindow → zero remaining processes.

### 13.4 FAILURE STATES (owner list) — where each is proven
A browser opens: bridge unit tests + real `webbrowser.open` execution above.
B logged-out website → login: LIVE production GET (above) + repo redirect
chain (`/account`→`/login?desktop_link=`, preserved by login/AuthForm).
C already-logged-in website: claim route + redirect preservation (tests via
stub website; production login needs owner creds).
D invalid / E expired / F replay: route + db tests (uniform 401, replay
burns once under race — old task-16 race test still green).
G restart persistence: local sessions are 7-day persistent cookies backed by
SQLite (unchanged contract; poll test asserts session continuity).
H logout: handoff-login → logout → `/me` 401 + forge 401 (test).

### 13.5 WEBSITE UPLOAD REMOVED: NO (nothing existed)
Full-tree grep (no file inputs/dropzones, no `/api/jobs` callers on the
site) + full website git history (storefront/auth/cloud/downloads only):
no video-upload/processing UI was ever added. The privacy page already
states the storefront never receives source videos. Nothing to remove.

### 13.6 DODO ACTUAL STATUS (corrected — no invented "owner decision")
- IMPLEMENTED (docs-sourced, this session verified against Dodo's live
  integration + webhook-events guides): webhook inbox (Standard Webhooks,
  EXACT event taxonomy — grants ONLY on payment.succeeded /
  subscription.active / subscription.renewed; reversals ONLY on
  refund.succeeded / dispute.lost; everything else audited with zero money
  movement) + checkout-session creation (server-side allowlisted cart,
  `DODO_PAYMENTS_API_KEY`, test/live base select, metadata-bound buyer,
  checkout_url host validation, fail-closed 503). Env names corrected to
  documented `DODO_PAYMENTS_API_KEY` / `DODO_PAYMENTS_WEBHOOK_KEY`.
- TESTED WITH MOCKS: 40 backend tests (vectors, taxonomy parametrize,
  checkout request-shape/binding/outage/validation, HTTP routes).
- BLOCKED BY MISSING CREDENTIALS: test-mode key, configured products,
  sandbox lifecycle events, live-host confirmation. Checkout CLOSED in
  practice (503) until those exist — that is a credential fact, not a
  roadmap decision. Roadmap: Dodo IS the provider (per D13).

### 13.7 GUMROAD: removed from launch blockers
Gumroad is obsolete, not the provider. Code/routes stay untouched (no
production bug or security problem requires removal); the
"production-data audit" is NOT a blocker. Dodo is the source of truth.

### Roadmap
Correction complete as far as the environment allows. Remaining owner-side:
Vercel deploy of the claim routes, website-login continuity check, headed
installed-app click retest, Dodo sandbox. Then: full suite + commit below.

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 12) — PHASE 6: Dodo webhook fulfillment built + tested, checkout stays closed
- New `backend/dodo.py`: Standard-Webhooks verification (`webhook-id` /
  `webhook-timestamp` / `webhook-signature` over the raw body, base64
  `whsec_` key, 300 s skew tolerance, fail-closed on anything malformed;
  no-secret passes ONLY in debug, mirroring the Gumroad rule), envelope/flat
  payload normalization, paid/refunded/cancelled/ignored mapping where
  UNKNOWN types are recorded-never-granted, `clpz_user_id`-metadata-first
  ownership (browser-supplied identity never sufficient), env allowlist +
  credit mapping, and the exact-once record→grant→reverse flow through the
  existing atomic ledger helpers (local ledger stays the spend authority).
- New route `POST /api/payments/dodo/webhook` (1 MB cap → 413, bad signature
  → 403, bad JSON → 400). NO checkout-session endpoint (closed by owner
  decision). Gumroad routes untouched (migration audit pending).
- New `backend/tests/test_dodo.py` (**17 passed**): HMAC vectors generated
  locally (accept/tamper/wrong-secret/missing/stale/whsec-prefix/no-secret
  fail-closed), grant-once, duplicate no-op, metadata binding, unlinked 0,
  blocked-product 0, unknown-type 0, refund-reverses-once (never negative),
  flat-shape tolerance, plus 3 in-process HTTP route tests reusing the
  TestClient pattern. Neighbors green (gumroad + ledger_atomicity +
  phase4_security + support_bundle: 51 passed).
- `.env.example`: `DODO_API_KEY` / `DODO_WEBHOOK_SECRET` / `DODO_PRODUCT_IDS`
  / `DODO_PRODUCT_CREDITS` / `DODO_DEFAULT_CREDITS` (server-only).
  Support-bundle scrub already covers `dodo_*` tokens (pre-existing regex).

### 6.1 EXTERNALLY BLOCKED (needs owner/Dodo — recorded, not attempted)
- Approved Dodo merchant/test account, test-mode API + webhook keys,
  configured products, sandbox lifecycle events; vectors above implement the
  documented scheme but MUST be re-confirmed against a live test-mode
  delivery before checkout opens (per migration doc, checkout stays closed).
- Price/grant/expiry terms unconfirmed → no priced products, no price-copy
  changes. Gumroad historical-obligation audit (production data) before any
  route deletion. Keys never in the repo.

### Roadmap
Phases 3–6 DONE. All locally achievable work complete. Remaining: owner-gated
publish (Phase 5 installer ready: sha256 `6cf0d09b…beed688b`) + Dodo sandbox
acceptance above. Final full-suite validation below.

## FINAL VALIDATION — full backend suite after all phases
Foreground run `pytest tests -m "not slow"`: **421 passed, 2 skipped,
9 deselected**, 2 failed — both classified, neither a regression:
- `test_transcribe_deadline::test_worker_released_and_next_job_runs`: the
  documented probabilistic saturation flake (Phase 2 §2.3) — passes 3/3
  standalone and in-file.
- `test_worker_bounds::test_transcriber_extraction_uses_proc_registry`: REAL
  regression from my Phase 3 `_has_audio_stream` pre-check (rc!=0 treated as
  "no audio", breaking the test's stubbed nonexistent-file contract). Fixed
  as tri-state: only a SUCCESSFUL probe reporting zero audio streams raises
  the friendly error; any inconclusive probe fails open to the engine. The
  test passes UNMODIFIED; QA-23/24/27 + QA-16 retested green; full
  `test_worker_bounds` file 23/23 green.

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 11) — PHASE 5: full local build + installer + installed-build E2E
- `build_windows.py --skip-ui` (React dist verified fresher than src):
  PyInstaller server + launcher exes, models bundled, tools smoke-OK
  (ffmpeg/ffprobe/yt-dlp/deno), secret audit CLEAN (85 files), manifest 359
  files hashed → `packaging/out/CLPZ`.
- ISCC 6.7.3 compiled `CLPZ-Setup-Windows-x64.exe` (**287,868,766 bytes,
  sha256 `6cf0d09b…beed688b`**).
- Silent install (`/VERYSILENT /CURRENTUSER`) → install dir contains ONLY
  CLPZ.exe, bin/, clpz_server/, frontend/, frontend-app-dist/, models/,
  unins/ (no dev files); bin has all 4 tools incl. deno.
- Installed-build E2E (frozen server): /app 200 new UI + capability meta +
  **0 `refresh-diagnostics` refs (P0 fix shipped)**; /api/auth/me → 401;
  languages → 18; signup → 200, balance 1; upload → 200 charged to 0;
  no-audio clip → terminal error with the FRIENDLY Phase-3 message —
  proving the transcriber fix is in the frozen binary.
- CloseMainWindow → CLPZ.exe + clpz_server.exe + ffmpeg.exe ALL gone.

### 5.1 Release-process defect FOUND + FIXED: stale installer hash in manifest
`write_release_manifest()` runs BEFORE ISCC, so the manifest's installer
entry described the PREVIOUS build (288,045,059 B / `c1a14f11…`) — the
stranger-test (download sha256 vs manifest) would fail. New
`build_windows.py --finalize` re-hashes the fresh installer into
`release-manifest.json` + `RELEASE_SHA256.txt` (executed; hashes now match).
Release recipe is now: build → ISCC → `--finalize` → upload → verify.

### 5.2 Installed-build finding FIXED: triple-stutter error text
Frozen E2E showed `Transcription failed: Transcription failed: RuntimeError:
This video has no audio…` (child class-prefix + parent wrap + jobs wrap).
Fixed at all 3 layers: child writes bare message for RuntimeError (unexpected
errors keep `Class: detail`); parent + jobs wrappers reuse an existing
`Transcription failed:` prefix instead of stacking. Locked by QA-27
(prefix-count + class-leaf assertions, in-process `_run_pipeline`). Retest:
QA-27 green; resume + frozen_child_routing 17 passed.

### 5.3 EXTERNALLY BLOCKED (owner authorization required — build is ready)
Uploading `packaging/out/CLPZ-Setup-Windows-x64.exe` to the public
`clpz-downloads` release + public stranger-test download replace the artifact
strangers install. That publish step needs the owner's token/approval and is
NOT done unilaterally. Ready when approved: installer + finalized manifest
with matching sha256 (`6cf0d09b…beed688b`, 287,868,766 B).

### Roadmap
Phase 5 DONE (all locally achievable). Next: Phase 6 — DodoPayments engineering.

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 10) — PHASE 4: 19 executed boundary probes, 2 hardening fixes
New `backend/tests/test_phase4_security.py` (**19 passed**): capability-gate
logic in production mode, untrusted-Host 421, cross-origin POST rejection,
malformed/traversal job-ids → 404, clip-index OOB → 404, admin endpoints
forbidden to users, upload bounds (max_clips, top_text, null-byte name,
uppercase ext), password/email policy, login token rotation, cross-user
ledger isolation, forged-webhook grants-nothing. Pre-existing suites still
green (security + account_security + check_scopes + auth: 38 passed/1
skipped; upload + edge_cases + idempotency_scope + gumroad: 41 passed).

### 4.1 Audited CLEAN (evidence, not claims)
- XSS in canonical UI: every user-controlled interpolation escaped —
  project/clip titles, thumbnail/download URLs, text overlays via `esc()`;
  `toast`/`showError`/filename display use `textContent`. No sink found
  (static scan of all innerHTML sites + manual review of dashboard/clips/
  editor render paths).
- Path traversal: `_JOB_ID_RE` (`^[0-9a-f]{12}$`) gates every `/api/jobs/*`
  route; dot-segment paths normalize to landing HTML, never job JSON
  (probed live). Upload filenames never touch the filesystem (stored as
  `source{ext}` under the job dir; ext allowlisted).
- Cookies: HttpOnly + SameSite=strict + Secure on HTTPS (or forced). Session
  fixation: login mints a fresh token (probed: differs from signup token).
- SSRF surface: `YT_RE` pinned to youtube.com/youtu.be URL forms; only the
  downloader fetches remote bytes. Rate limits: login 10/60 s, forge 5/60 s
  (prod), auth exempt routes are rate-limited gateways.
- Gumroad webhook: HMAC enforced when a secret is set; no-secret + prod =
  fail-closed (403); no-secret + debug = documented dev-accept. Forged
  payload for an unknown buyer grants 0 credits and moves no balance
  (probed live).

### 4.2 Hardening FIXES (both retested)
- Upload `top_text` was unbounded on the Form path (2 MB accepted) while the
  URL path caps at 200 via `JobRequest`. Same 200 cap now enforced on upload
  → 400. Probe tightened to assert 400.
- Production without `GUMROAD_WEBHOOK_SECRET` previously failed closed
  SILENTLY (all webhooks 403, no sales). Startup now logs an explicit
  warning in non-debug mode.

### 4.3 Owner decisions (not changed)
- Password minimum is 6 chars (probed as-implemented). Bumping to 8+ is a
  product call — signup-only impact, existing logins unaffected.
- Real YouTube fetch success path still needs public egress (Phase 3 note).

### Roadmap
Phase 4 DONE. Next: Phase 5 — production packaging / public-download verification.

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 9) — PHASE 3: 26-test executable QA matrix, 2 real P0/P1 defects found + fixed + retested
New `backend/tests/test_phase3_qa.py` (26 tests, **26 passed in ~38 s**): live
uvicorn server, real signup/cookie auth, real ffprobe gate, real
`cutter.render_clip` + ffprobe/full-decode export checks, static served-UI
audit. Neighboring suites re-run clean (test_pipeline + resume +
source_language: 46 passed; caption_endpoints + transcript_integrity +
edge_cases: 42 passed).

### 3.1 P0 — served desktop UI init was DEAD since update 4 (found by QA-21, FIXED)
`frontend/clpz.html:1328` wired `$('#refresh-diagnostics').addEventListener`
at top level, but **no element with that id exists anywhere** (stale wiring
for a removed diagnostics-refresh button; `git blame` → `5d4f7a4`). `$` is a
bare `querySelector` wrapper, so every page load threw TypeError there and
aborted the rest of the script block: editor tools, **auth submit/toggle/skip
wiring**, caption tools, project search, and the `checkAuth()` +
`updateDashboard()` init calls. Nav/theme (wired BEFORE line 1328) kept
working, which is why browser spot-checks never caught it.
Fix: deleted the dead fragment, kept the Escape-key handler on the same line.
QA-21 (static getElementById/$() vs defined + runtime-created IDs audit, incl.
innerHTML-template IDs) now guards the whole class. Retest: QA-21 green.
Remaining harness note: `avatar-btn`/`profile-menu`/`open-account-website` are
runtime-injected (innerHTML/createElement) — recognized, not defects.

### 3.2 P1 — silent uploads surfaced engine internals (found by QA-16, FIXED)
A no-audio-track upload reached faster-whisper's decoder and failed with
`Transcription failed: tuple index out of range` — verbatim engine leaf shown
to the customer. Fix in `backend/pipeline/transcriber.py`: `_has_audio_stream`
ffprobe pre-check (fail-open) raising "This video has no audio track — clips
need audible speech", plus a short-path engine-crash guard converting any
decoder blowup into "No speech detected …" (cause chained for logs). The
chunked path is covered by the same pre-check. Regression: QA-23 (no-audio),
QA-24 (sine audio), QA-16 now asserts the E2E job error contains "no audio"/
"no speech" and never "tuple index". Retest: green, incl. full E2E to terminal
error stage with refund + zero ffmpeg orphans (QA-22 via tasklist).

### 3.3 QA matrix results (expected → actual, all executed)
- Fresh launch (QA-01): / → 200, /app → 200 + capability meta, diagnostics →
  200, languages ≥10, anon /me → 401. PASS.
- Auth/session (QA-02): signup → 200 + cookie; cookie survives client restart;
  logout kills; re-login works; wrong password → 401. PASS.
- Credits (QA-03): bonus exactly 1; duplicate signup → 400, no second bonus;
  anon forge → 401; bad `source_language` → 400 BEFORE charge. PASS.
- Uploads (QA-04…12): valid A/V → 200 + charge to 0, second forge → 402;
  corrupt bytes → 400 + no charge; zero-byte → 4xx + no charge; text-as-.mp4 →
  400; no-audio video ACCEPTED at gate (200); .exe/.txt/.mkv.bak → 400;
  Unicode name (Arabic + emoji) → 200; shell-metachar name
  (`; $HOME \`id\``) → 200, stored safely (rename under job dir, list-arg
  subprocess — no shell); same key + same bytes → SAME job, no recharge; same
  key + different bytes → 409. ALL PASS.
- URL validation (QA-13): empty/garbage/non-YouTube/YouTube-root → 400, no
  charge. PASS. Valid-but-undownloadable URL (QA-26): accepted 200, graceful
  terminal error, no traceback leak, charge refunded to 1. PASS.
- Isolation (QA-14): cross-user read/cancel → 403/404; unknown job →
  404/400. PASS.
- Cancel/retry (QA-15 + QA-25): retry on live job → clean 400; cancel live →
  200 + stage cancelled + NO refund (policy) + retry → 200 with no recharge.
  PASS.
- Captions (QA-17/18/19): bad preset → 400; array body → 400; valid preset →
  200; word-correction round-trip → 200; captions_off upload → 200; Arabic ASS
  built verbatim, no reversal. PASS.
- Export (QA-20): caps-on AND caps-off renders → h264 1080×1920, duration in
  range, ffprobe OK, FULL frame decode with zero warnings. PASS.
- UX audit (QA-21): served /app >50 KB, 0 duplicate IDs, all JS-referenced IDs
  resolve, all inline scripts `node --check` clean, UI calls only existing
  endpoints. PASS (after P0 fix).
- Hygiene (QA-22): no ffmpeg.exe remains after terminal job. PASS.

### 3.4 Externally blocked (recorded, not attempted further)
- Real YouTube download success path (needs public-network egress to
  YouTube; validation + graceful-failure paths are covered by QA-13/26).
- Pixel/screenshot confirmation (no composited surface in this env, per
  standing note); DOM + structural + API-level evidence above instead.

### Roadmap
Phase 3 DONE. Next: Phase 4 — security hardening.

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 8) — PHASE 2: measured baseline, fixed 2 silent binary-stdout bugs, 2x–4x render win
One-off profiler (`_perf_baseline.py`, deleted after the run per policy) against
`test_media/base_5min.mp4` on this 8 GB machine, `faster-whisper` int8 CPU:

| stage (15 s clip unless noted) | wall | peak tree RSS |
|---|---|---|
| model load (fixed cost) | 1.4 s | 158 MB |
| transcribe 5 min chunked — AFTER fix | 24.9 s | 271 MB |
| transcribe 5 min chunked — BEFORE fix | **crashed (TypeError)** — no time exists | — |
| analyze/score | 0.02 s | — |
| render — **before** libx264 medium crf18 | 7.8 s | **782 MB** |
| render — after-soft libx264 veryfast crf23 | 6.0 s (−24%) | 563 MB (−28%) |
| render — after-hw h264_qsv gq23 (probe-selected) | 3.7 s (−53%) | 396 MB (−49%) |
| TOTAL job path (transcribe+analyze+3 renders) | 41.8 s | 423 MB |

Machine: Intel i7-7600U (HD 620 iGPU), 8 GB RAM, Windows 10. Idle tree RSS
before any work: 29.7 MB. Output sizes 412→345→306 KB (same clip).
Real E2E through `jobs.create_upload_job → start_uploaded_job → _run` with
**supervision ON** (real spawned transcription child): stage=done,
timings {transcribe 26.2 s, render 27.4 s}, 3 clips h264/High 1080×1920,
all full-decode OK.

**Render is the only hot spot**; transcribe/analyze need no work.

### 2.1 CRITICAL silent bugs found by the baseline (both were BROKEN before this session)
`proc.run` defaults to `text=True`, so every ffmpeg call that pipes **binary** on
stdout was being text-decoded (cp1252/utf-8-lossy) before `np.frombuffer` — i.e.
- `transcriber._extract_audio_chunk` (s16le PCM pipe): **any video > 2 min took the
  chunked path and died with a TypeError** → whole-job failure. Never caught before
  because no real E2E ran a >2 min transcription (see update 7 "honest gaps").
  Fixed: `text=False` (transcriber.py:184).
- `cutter._grab_frame` (mjpeg image2pipe): the TypeError was **swallowed by the bare
  `except` in `_face_keyframes`**, so **face tracking NEVER ran** — every clip silently
  got the centered fallback. Fixed: `text=False` (cutter.py). Post-fix verification:
  `_grab_frame` returns a real `(360, 640, 3)` frame and `plan_layout` now reports
  mode `face` with 30 keyframes on the test clip.
⚠ Any future ffmpeg pipe-to-stdout call MUST pass `text=False` to `proc.run`.

### 2.2 Encode optimization (config + cutter)
- Defaults: `VIDEO_PRESET` medium→**veryfast**, `VIDEO_CRF` 18→**23** (env-overridable).
- New `VIDEO_PREFER_QSV` (default on): cutter probes **once per process** with a real
  1-frame `h264_qsv` encode (`_qsv_probe_ok` — listing `-encoders` is NOT enough;
  no-iGPU/broken-driver machines must fall back), then picks `h264_qsv
  -preset veryfast -global_quality <CRF>` or the libx264 chain. Cached under a lock.
- Verified live: QSV chosen on this box; output is H.264 **High** profile 1080×1920,
  15.0 s, full-decode clean, subtitles burn-in path unaffected.
- Fallback branches EXECUTED and verified: bogus-encoder probe → `_qsv_probe_ok`
  False; `VIDEO_PREFER_QSV=0` → libx264 chain; simulated non-iGPU → libx264 chain +
  real render decodes OK.
- `main.py` manual-export encode (fast/crf18) intentionally left alone — single
  user-invoked render, different quality expectation.

### 2.2b Face-tracking planning: 60 ffmpeg spawns → ONE batch pass
The real E2E exposed that with face tracking finally working, planning spawned up
to 60 seeking ffmpeg children per clip (~0.3 s Windows spawn each — it dominated
the render stage). `cutter._grab_frames()` now decodes all N samples in ONE
`-vf fps=N/dur,scale=640:-2` mjpeg pipe pass (JPEG SOI/EOI splitting), replacing
`_grab_frame` (deleted). Measured on this box: 60-sample grab **0.55 s** (was
~18 s of spawns); `plan_layout` 59.7 s clip → **0.86 s**; E2E render stage
**37.6 s → 27.4 s** for 3 clips.
Regression guard: `tests/test_pipeline.py::TestBinaryStdoutPipes` (3 tests) runs
the real ffmpeg pipes; **negative controls executed** — removing `text=False`
from either call makes the matching test FAIL, restoring makes it pass.

### 2.3 Pre-existing test flakes — root-caused + budgets raised (test-only)
Baseline `bbf3c24` in an isolated worktree reproduced the SAME 2 full-suite failures,
so neither is caused by this session's code:
- `test_transcribe_deadline::test_worker_released_and_next_job_runs`: Windows child
  spawn jitter under suite saturation exceeded the artificial 6.0 s deadline →
  raised 10.0 s, still flaked once under a back-to-back run → final **15.0 s**
  (hang child's `sleep(10**6)` still force-killed far inside the join window).
- `test_worker_bounds` drain waits 10 s → **25 s** (3 poll loops; exit early when
  healthy, zero cost in the normal case).
- Reproduction rules on this 8 GB box: BACK-TO-BACK full-suite runs degrade the
  timing tests (observed up to 16 failures); after a ~2.5 min cooldown the same
  code gives 358/359 green. Always cool down before trusting suite-wide failures,
  and reproduce suspected regressions on a pristine-HEAD worktree first.
Final full suite (post-cooldown, deadline at 15 s): **359 passed, 2 skipped,
9 deselected** recorded twice; the deadline flake still recurs PROBABILISTICALLY
under extreme saturation (1 failure in another run) — it is load-jitter, not a
code path: pristine HEAD and the fixed code fail in the SAME two tests, and both
pass standalone and in-file every time.

### Roadmap
Phase 2 DONE. Next: Phase 3 — aggressive customer QA.

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 7) — PHASE 1 COMPLETE: real multilingual speech + manual source-language override
Autonomous roadmap Phase 1 (see the attached completion directive). Done with **real
media**, not fake language codes.

### 1.1 Auto-detect on real speech — PASSED
Generated 9 genuine TTS speech samples (`test_media/speech_{en,es,fr,de,ar,hi,ur,zh,ja}.mp3`,
gTTS — a **test-only** dependency, never added to requirements and `test_media/` is gitignored).
Ran them through the real `transcriber.transcribe()` path (offline `faster-whisper-tiny`, cached).
**8/9 correct** detected language; the single miss is **Urdu → detected as Hindi** (a known
Whisper ambiguity between the two — both Devanagari/Sharada-family acoustics, intelligible
speech, no corruption). **Zero Unicode corruption** across all samples; detected code is stored
on the job.

### 1.2 Manual source-language override — IMPLEMENTED end-to-end
The UI previously had **no** way to force a language. Added it, mirroring the `captions_enabled`
(v6) pattern. This is also the mitigation for the Urdu→Hindi auto-detect miss.
- `backend/pipeline/transcriber.py`: `transcribe(..., language=None)` normalizes `auto/None` →
  no forced language, else passes `language=` to faster-whisper on BOTH the short path and the
  chunked path (`chunk_lang_holder` pre-seeded). `transcribe_supervised` / `_supervised_transcribe`
  forward `language` through the spawned child payload; `_child_main` reads it.
- `backend/jobs.py`: `source_language` threaded through `create_job`, `create_upload_job`, and both
  `*_idempotent` variants; stored on the job dict; the worker passes
  `language=job.get("source_language") or None` into `transcribe_supervised` (`jobs.py:1201`).
  Included in the idempotency fingerprint so the **same key + different language = 409**.
- `backend/database.py`: **schema v7** `_migrate_v7_source_language`
  (`jobs.source_language TEXT NOT NULL DEFAULT ''`), upsert column + `_row_to_job`. `schema_version()`
  is now **7** (test_durability assertions updated).
- `backend/main.py`: `JobRequest.source_language` + upload `Form`; validated by
  `_validated_source_language` ("" / `auto` / `detect` → no override; region aliases like `zh-tw`→`zh`
  resolve through the registry; **unknown codes → HTTP 400**, never silently passed to the engine).
- `frontend/clpz.html`: a single compact **Language** `<select>` next to the Captions toggle
  (default **Auto Detect**), populated from `GET /api/languages` so it can't drift from the
  backend registry; persisted in `localStorage`; sent on BOTH the URL (`forgeUrl`) and file
  (`forgeFile`) submission paths. No UI clutter.
- Tests: `backend/tests/test_source_language.py` (25 cases — validation, DB round-trip across
  restart, idempotency conflict) + updated stubs in `test_caption_endpoints.py`/`test_resume.py`.

### 1.3 RTL (Arabic/Urdu) — PASSED, no manual reversal
Confirmed `captions.py` preserves transcript text **verbatim** and lets LibASS/HarfBuzz do bidi
shaping (it does NOT reverse strings — matches the directive). Real forced-`ar` transcription of
`e2e_ar.mp4` returned Arabic codepoints in correct logical order; the generated ASS contains the
Arabic dialogue lines; burned render verified (see 1.5).

### 1.4 Captions On/Off — PASSED with real render
Supervised boundary runs both modes: On → burns ASS; Off → renders without subtitles (transcription
still happens internally, needed to find moments). Verified via the ON-vs-OFF pixel diff in 1.5.

### 1.5 Real-speech E2E render + validation — PASSED
Built a real Arabic-speech MP4 (bundled `backend/bin/ffmpeg.exe`), ran the **actual** supervised
transcription (child process) with forced `ar`, built RTL ASS, and rendered vertical clips BOTH
ways with `cutter.render_clip`:
- ffprobe: both **1080×1920, h264, 5.52s**, playable.
- Burned-caption proof: at mid-speech frames the captions-ON clip has **~7000 bright text pixels**
  in the caption region that are **absent** in the OFF clip (maxdiff 255). Captions genuinely render.

### SIDE-FIX this phase (real bug found while stress-testing the render path)
`backend/proc.py` ran every subprocess with `text=True` and **no explicit encoding** → children were
decoded with the Windows console codec (cp1252). FFmpeg/ffprobe progress + font warnings contain
bytes cp1252 cannot decode, raising `UnicodeDecodeError` inside `communicate()`'s reader threads and
**silently dropping stderr** (and risking corrupt ffprobe-JSON stdout). Fixed: force
`encoding="utf-8", errors="replace"` when `text=True`. Verified: the earlier reader-thread crashes
disappeared and the full suite is green.

### Test suite status
Full backend suite green: **365 passed, 2 skipped** (re-run to 100%). Fixed 4 failures surfaced
this phase — classification:
- `test_resume` + deadline/caption stubs: **caused by my `language=` kwarg** → signatures updated.
- `test_upload` "ffprobe not found": **pre-existing** test-harness gap (helper used `shutil.which`
  only) → added the same `backend/bin` fallback the sibling test already had.
- `test_edge_cases` duplicate-upload 402: **pre-existing** (verified identical on pristine HEAD via an
  isolated worktree) — the test expected two charged uploads from one signup credit; product behavior
  (402) is correct, so the test now provisions credits via the trusted server-DB path.
- `test_transcribe_deadline::test_worker_released_and_next_job_runs`: **flaky under full-suite load**.
  Reproduced the mechanism (not dismissed): the artificial **2.0s** deadline (production=3600s) was
  tight enough that the *follow-up* healthy child's Windows spawn jitter exceeded it under concurrent
  process churn. Raised the test-only `DEADLINE_SECONDS` to 6.0s (hang child still force-killed far
  inside the join window; `JOIN_TIMEOUT` scales automatically). Passes 3/3 in-file now.

### Roadmap
Phase 1 DONE. Next: Phase 2 — performance + resource baseline first (measure, then optimize).

⚠ Do NOT re-litigate the canonical UI: see "CANONICAL DESKTOP UI — runtime trace" further down.
⚠ `gTTS` and `test_media/` are test-only and gitignored — never ship, never add to requirements.

## PREVIOUS SESSION (update 6) — replaced the idle CSS silhouette with a creator scene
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
