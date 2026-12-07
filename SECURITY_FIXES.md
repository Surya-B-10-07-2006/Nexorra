# Security Fixes Summary

## Phase 1: Critical
- **1a. `src/lib/auth/pglite-dialect.ts` — Code Injection (CWE-94) & OS Command Injection (CWE-78)**
  - **Status:** Fixed (CWE-94) / False Positive (CWE-78)
  - **Fix:** Added `ALLOWED_ISOLATION_LEVELS` allowlist (`read uncommitted`, `read committed`, `repeatable read`, `serializable`) in `LazyPGliteDriver.beginTransaction` and rejected any other value. No `eval`, `new Function`, dynamic `import()`, `exec`, or `spawn` calls exist in this file.
  - **Test:** Verified by inspection (Node/TS test runner not installed in this environment).

- **1b. `backend/tests/test_api_accounts.py` — Hardcoded Credentials (CWE-798)**
  - **Status:** Fixed
  - **Fix:** Replaced hardcoded `"secret1"` with a `test_password` pytest fixture generating a random password via `secrets.token_urlsafe(16)`. Searched the entire repo for `"secret1"` and confirmed no other occurrences.
  - **Test:** `backend/tests/test_api_accounts.py::test_signup_project_upload_and_rate_limit`

- **1c. `backend/requirements.txt` — PyJWT Vulnerable Version**
  - **Status:** Fixed
  - **Fix:** Upgraded `PyJWT` from `2.10.1` to `2.14.0`. Confirmed `backend/app/services/auth.py` explicitly passes `algorithms=["HS256"]` to `jwt.decode`.
  - **Test:** `backend/tests/test_api_accounts.py::test_jwt_rejects_wrong_algorithm_or_key`

## Phase 2: High
- **2a. `backend/app/services/job_queue.py` — NoSQL Injection (CWE-943)**
  - **Status:** Fixed
  - **Fix:** Added `_require_id` and `_require_str` validators to reject `dict`/`list` values (e.g., `{"$ne": None}`) and enforce `str`/`ObjectId` types in `heartbeat`, `complete_job`, and `fail_job`.
  - **Test:** `backend/tests/test_api_accounts.py::test_job_queue_rejects_nosql_operators`

- **2b. `backend/app/services/storage.py` — Path Traversal (CWE-22)**
  - **Status:** Fixed
  - **Fix:** Updated `LocalStorage._path` to reject null bytes, URL-encoded traversal (`unquote`), leading `/` or `\`, Windows drive colons, and `..` segments, and to verify `target.is_relative_to(base)` after `.resolve()`.
  - **Test:** `backend/tests/test_api_accounts.py::test_storage_rejects_path_traversal`

- **2c. `backend/app/routers/assets.py` — Reflected XSS (CWE-79)**
  - **Status:** False Positive
  - **Reason:** All endpoints return JSON or binary/text model files; no HTML is rendered or echoed.

- **2d. `src/lib/auth/gate-session.server.ts` & `src/lib/multiplayer/p2p.ts` — Log Injection (CWE-117)**
  - **Status:** Fixed (`p2p.ts`) / False Positive (`gate-session.server.ts`)
  - **Fix:** Sanitized `kind` and `to` in `p2p.ts` by stripping `[\r\n\x00-\x1f\x7f]` before logging. `gate-session.server.ts` only logs a constant prefix with structured objects/errors.

- **2e. `src/lib/auth/gate-identity.server.ts` & `src/lib/db.ts` — SSRF (CWE-918)**
  - **Status:** Fixed (`gate-identity.server.ts`) / False Positive (`db.ts`)
  - **Fix:** `defaultJwksFetch` already sets `redirect: "manual"`; added `isAllowedJwksUrl` to enforce `https:` and block `localhost`, loopback, link-local, and private IPv4 ranges. `db.ts` has no `fetch()` calls.

- **2f. `src/lib/preview-path-prefix.ts` — OS Command Injection (CWE-78)**
  - **Status:** False Positive
  - **Reason:** Pure URL pathname regex matching; no `exec`, `spawn`, or shell commands exist.

- **2g. `src/lib/api.ts` — `localStorage` & Unsafe `JSON.parse`**
  - **Status:** Fixed (`JSON.parse` validation) / Deferred (`localStorage` token)
  - **Fix:** Added runtime shape validation (`assetId` and `jobId` strings) inside `lastGpu()`'s `try/catch`. `nexorra.token` remains in `localStorage` because the FastAPI backend authenticates via `Authorization: Bearer <token>` rather than `httpOnly` cookies.

## Phase 3: Medium
- **3a. `backend/requirements.txt` & `backend/requirements-dev.txt`**
  - **Status:** Fixed
  - **Fix:** Upgraded `pymongo` to `4.20.2` and `python-multipart` to `0.0.27`; moved `pytest` (`9.0.3`) to `backend/requirements-dev.txt`.

- **3b. `backend/app/main.py` — `MongoClient` Not Closed (CWE-400)**
  - **Status:** Fixed
  - **Fix:** Added a FastAPI `lifespan` context manager in `create_app` to call `client.close()` on shutdown.

## Phase 4: Low
- **4a. `src/routes/__root.tsx` — External CDN Dependency**
  - **Status:** Fixed
  - **Fix:** Added a `Content-Security-Policy` `<meta>` tag restricting script, style, font, image, and connect origins to `'self'`, `https://grok.com`, `https://fonts.googleapis.com`, and `https://fonts.gstatic.com`.
