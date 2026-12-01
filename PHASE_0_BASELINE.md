# SIFRA AI — Phase 0 Baseline Report

**Repository:** /Users/pratham0310/Desktop/React Projects/SIFRA-AI  
**Branch:** main (up to date with origin/main)  
**Commit:** c8f2a62 — "fix : Camera issue fix"  
**Audit Reference:** SIFRA_AI_MICRO1_ENGINEERING_AUDIT.md  
**Date:** Sat Nov 28 2026

## Working Tree Status

- Branch: `main`
- Working tree: CLEAN (no uncommitted changes)
- Untracked: `SIFRA_AI_MICRO1_ENGINEERING_AUDIT.md` (previous audit report)
- Remote: `origin` = https://github.com/prathameshcodes03/SIFRA-AI (synced)

## Architecture Summary

Three services deployed on Render:

| Service | Tech Stack | Root Dir | Build Command |
|---------|-----------|----------|---------------|
| Frontend (`sifra-ai-1`) | React 19 + Vite | `Frontend` | `npm ci && npm run build` |
| Backend (`sifra-ai`) | Node.js + Express 5 + Prisma | `Backend` | `npm ci && npx prisma generate && npx prisma migrate deploy` |
| ML Service (`sifra-ai-rtho`) | Python + FastAPI | `ml-model` | `pip install -r requirements.txt` |

## Authentication Architecture (Current State)

### Backend
- **JWT signing**: `Backend/src/Controllers/auth.controller.js:348-358` — signs `{id, email, tv}` with `JWT_SECRET`, expires in 7d
- **Cookie storage**: `res.cookie("token", token, {...cookieOptions, maxAge: 7d})` at line 367
- **Cookie options**: `httpOnly: true, secure: isProduction, sameSite: isProduction ? "none" : "lax"` (lines 20-24)
- **Token verification**: `Backend/src/Middlewares/auth.middleware.js:146-187` — reads `req.cookies.token`, verifies JWT, checks `tokenVersion` against DB
- **Token version revocation**: Incremented on password reset (line 728), invalidates all existing sessions
- **Password reset**: Atomic transaction updates password + bumps tokenVersion + consumes token (lines 725-740)

### Frontend
- **Auth context**: `Frontend/src/Context/AuthContext.jsx`
- **API client**: `Frontend/src/api/axios.js` — `withCredentials: true`, no Authorization header set
- **Protected routes**: `Frontend/src/components/ProtectedRoute.jsx` — checks `user` state from AuthContext
- **Login**: `Login.jsx` calls `login(loginResponse.data.user)` — backend response does NOT include token in body (it's in cookie)

## Phase 1 Finding: JWT LocalStorage Duplication

**File**: `Frontend/src/Context/AuthContext.jsx`

The following `localStorage` operations are **write-only** — nothing reads from localStorage on initialization:

| Line | Operation | Purpose |
|------|-----------|---------|
| 31-34 | `localStorage.setItem("user", ...)` | Write-only duplicate |
| 36-38 | `localStorage.setItem("token", ...)` | **JWT duplication** — write-only |
| 48-51 | `localStorage.setItem("user", ...)` | Write-only duplicate |
| 66-67 | `localStorage.removeItem("user")` / `removeItem("token")` | Cleanup |
| 88-91 | `localStorage.setItem("user", ...)` | Write-only duplicate (session check) |
| 102-103 | `localStorage.removeItem("user")` / `removeItem("token")` | Cleanup (session error) |
| 124-125 | `localStorage.removeItem("user")` / `removeItem("token")` | Cleanup (401 interceptor) |

**Key observation**: `login()` is called from `Login.jsx` as `login(loginResponse.data.user)` — only `userData` is passed, `token` is `undefined`. The backend never returns a token in the response body (it's set as httpOnly cookie). So `localStorage.setItem("token", token)` stores `undefined`.

## Test Baseline

| Suite | Command | Status |
|-------|---------|--------|
| Backend | `npm test --prefix Backend` | To be run |
| Frontend | `npm test --prefix Frontend` | To be run |
| Frontend Lint | `npm run lint --prefix Frontend` | To be run |
| Frontend Build | `npm run build --prefix Frontend` | To be run |
| ML | `python -m pytest ml-model/tests/` | To be run |

## Safety Rules Confirmed

- [x] No uncommitted user changes to overwrite
- [x] No secrets in uncommitted files
- [x] No destructive database operations planned
- [x] No force-push or deploy without approval
- [x] All changes are logically separated and testable
