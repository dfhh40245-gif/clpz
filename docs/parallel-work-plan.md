# CLPZ Licensing — Parallel Work Plan

## Baseline

- **Commit:** ca11876 (main branch)
- **Date:** 2026-10-14
- **Existing uncommitted changes:** `backend/tests/test_release_toolchain.py` modified, untracked test files (pre-existing, not ours)
- **Baseline tests:** `cd backend && python -m pytest tests/ -m "not slow" -v -q` (~90 tests)

## Workstream Isolation

Each worker operates on a dedicated branch from `main`. No worker edits files outside its allowlist.

| Workstream | Branch | Scope |
|---|---|---|
| **A — Backend & Payments** | `feature/licensing-backend/` | `backend/licensing/`, `backend/main.py` (new routes), `backend/database.py` (new tables), `backend/config.py` (new env vars), `backend/tests/test_licensing*.py` |
| **B — Desktop Activation** | `feature/licensing-desktop/` | `frontend/clpz.html` (activation UI), `desktop/licensing_client.py` (new), `desktop/server.py` (pass-through), `desktop/browser_api.py` (license API bridge) |
| **C — QA & Security** | `feature/licensing-qa/` | `backend/tests/test_licensing_security*.py`, `docs/LICENSING_TEST_PLAN.md`, `docs/LICENSING_OPS.md` |
| **Coordinator** | `main` | Integration, packaging (`packaging/`), contracts (`docs/licensing-*.md`), conflict resolution |

## File Ownership Matrix

### Worker A — Backend & Payments

**Owns (can modify):**
- `backend/licensing/` (entire new directory)
- `backend/main.py` (add license API routes only)
- `backend/database.py` (add license tables/schema)
- `backend/config.py` (add license-related config vars)
- `backend/tests/test_licensing*.py` (new test files)
- `backend/dodo.py` (extend for license issuance on payment)

**Must NOT modify:**
- `frontend/` (Worker B)
- `desktop/` (Worker B)
- `packaging/` (Coordinator)
- `backend/tests/test_release_toolchain.py` (pre-existing, coordinator)
- Other workers' new files

### Worker B — Desktop Activation

**Owns (can modify):**
- `frontend/clpz.html` (add activation UI, license settings view)
- `desktop/licensing_client.py` (new file)
- `desktop/browser_api.py` (add license bridge methods)
- `desktop/server.py` (minimal: pass license API base URL)
- `frontend/config.js` (add license API endpoint)

**Must NOT modify:**
- `backend/` (Worker A)
- `packaging/` (Coordinator)
- `docs/` (Coordinator/Worker C)

### Worker C — QA & Security

**Owns (can modify):**
- `backend/tests/test_licensing_security*.py` (new test files)
- `backend/tests/test_licensing_integration*.py` (new test files)
- `docs/LICENSING_TEST_PLAN.md` (new)
- `docs/LICENSING_OPS.md` (new)
- `docs/LICENSING_ThREAT_MODEL.md` (review only, coordinator owns)

**Must NOT modify:**
- `backend/main.py`, `backend/licensing/`, `backend/dodo.py` (Worker A)
- `frontend/`, `desktop/` (Worker B)
- `packaging/` (Coordinator)

### Coordinator

**Owns:**
- All `docs/licensing-*.md` contract documents
- `packaging/` (build scripts, installer)
- `backend/tests/test_release_toolchain.py` (pre-existing)
- Integration merges, conflict resolution
- Final production build

## Integration Sequence

1. **Contracts first** (this document + `licensing-contract.md` + `licensing-architecture.md`)
2. **Worker A** implements backend licensing + Dodo payment extension
3. **Worker B** implements desktop activation UI (can start once contract is frozen)
4. **Worker C** writes tests against the contract (can start immediately)
5. **Coordinator** integrates A first, then B, then C
6. Full test suite run after each integration
7. Production build and package audit

## Acceptance Criteria

### Backend (Worker A)
- [ ] License code generation with cryptographic randomness
- [ ] Dodo webhook extends to issue license codes on verified payment
- [ ] Activation endpoint: code + device public key → signed token
- [ ] Token verification endpoint (for online re-validation)
- [ ] Device transfer endpoint (admin-authorized)
- [ ] Idempotent webhook processing (existing pattern)
- [ ] Rate limiting on activation attempts
- [ ] Unit tests for all endpoints

### Desktop (Worker B)
- [ ] Activation UI in clpz.html (code entry, status display)
- [ ] Device key generation (Ed25519)
- [ ] DPAPI protection for private key on Windows
- [ ] Async activation (no UI freeze)
- [ ] Local token verification (offline)
- [ ] License settings view (status, deactivate)
- [ ] Graceful error handling (invalid code, network error, already activated)

### QA (Worker C)
- [ ] Contract compliance tests
- [ ] Security tests (tampered tokens, replay attacks, invalid codes)
- [ ] Offline operation tests
- [ ] Device binding tests
- [ ] Existing regression tests pass
- [ ] Ops documentation

### Coordinator
- [ ] All branches merged to main
- [ ] Full test suite passes
- [ ] Production package builds
- [ ] No secrets in package
- [ ] Installer contains no source repository
- [ ] Deployment docs written
