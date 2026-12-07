# Nexorra

Nexorra turns object photos into interactive 3D models.

## 1. What Works Today
- **Studio (Frontend) — Built:** Browser interactive 3D viewer and project workspace backed by `localStorage` (`nexorra.v1` in `src/lib/studio.ts:89`), **and** connected to the FastAPI backend via `/pipeline` (`src/lib/api.ts:1`).
  - From `src/routes/new.tsx:82-109`, the Studio calls `POST /pipeline/projects`, `POST /pipeline/projects/{id}/assets`, `POST /pipeline/assets/{id}/label`, `POST /pipeline/assets/{id}/generate`, and `GET /pipeline/jobs/{job_id}`.
  - From `src/routes/model.tsx:47`, the Studio fetches and renders reconstructed `.glb` models from `GET /pipeline/assets/{id}/model` when viewing a GPU-generated asset; otherwise it renders a local placeholder mesh estimate.
- **Pipeline API (`backend/`) — Built:** FastAPI service with JWT/bcrypt account auth, project/asset management, local storage, and a MongoDB-backed job queue.
- **GPU Worker (`worker/nexorra_worker.py`) — Built:** Claims queued jobs and runs `rembg` → OpenCLIP → TripoSR → `confidence.bin` → upload:
  - **OpenCLIP (`worker/nexorra_worker.py:67-84`):** `stage_recognizing` uses OpenCLIP (`ViT-B-32`, `openai` pretrained) to classify the image against 6 fixed labels (`chair`, `mug`, `shoe`, `bottle`, `figurine`, `object`); TripoSR (`stage_generating`, lines 87–102) does not consume OpenCLIP's output.
  - **`confidence.bin` (`worker/nexorra_worker.py:105-109, 179`):** `stage_confidence` packs one little-endian `float32` per mesh vertex (`struct.pack`), setting the first 65% of vertices (`observed_ratio=0.65`) to `1.0` and the remaining 35% to `0.0`—a fixed-ratio placeholder, not computed from visibility or geometry evidence.
- **Ghost Reveal — Planned:** No implementation exists in the codebase.

## 2. Tech Stack & Routes (As Built)
- **Frontend / Studio:** React 19, TanStack Start/Router, Tailwind CSS v4, `better-auth` + PGlite (`src/lib/auth/`), `localStorage` (`nexorra.v1`, `nexorra.token`). *(Zustand is not used for app data; `migrations/` and most of `src/lib/app-data/` are unused template scaffolding.)*
  - **Auth separation:** The Studio (`better-auth` with PGlite, mounted in `src/routes/__root.tsx` and `/login`) and the FastAPI backend (`PyJWT` + `bcrypt` at `/pipeline/auth/signup` and `/pipeline/auth/login`) use separate auth systems and do not share accounts.
  - **Routes (`src/routes/`):** `/` (`index.tsx`), `/dashboard`, `/new`, `/model`, `/history`, `/settings`, `/login`.
- **Backend API:** FastAPI, MongoDB job queue (`pymongo`), `PyJWT`, `bcrypt`.
- **GPU Worker:** TripoSR, `rembg`, OpenCLIP.

## 3. Setup

### 1. Studio (Frontend)
```bash
npm install
npm run dev
```

### 2. Backend API
```bash
cd backend
pip install -r requirements.txt
# For development/testing:
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

### 3. GPU Worker
```bash
cd worker
python nexorra_worker.py
```

## 4. Test Results
- **`npm test`:** 12 tests — 10 passed, 2 failed (`src/lib/app-data/app-data.test.ts` failed with `ERR_MODULE_NOT_FOUND` for `@tanstack/react-start`; `src/lib/auth/gate-identity.test.ts` failed with `ERR_MODULE_NOT_FOUND` for `jose`, as `node_modules` is not installed).
- **`npm run typecheck`:** Failed (`'tsc' is not recognized as an internal or external command`).
- **`pytest backend/tests`:** 11 collected — 9 passed, 1 failed (`backend/tests/test_jobs.py::test_generate_returns_job_id_and_serves_glb` failed with `PermissionError: [WinError 5] Access is denied: '\\tmp\\nexorra-checkpoints'` on Windows), 1 skipped (`backend/tests/test_gpu_integration.py`, requires GPU).

## 5. Limitations & Security
- **Input limits:** `backend/app/routers/projects.py:90-91` enforces 1 to 8 photos per upload (`UPLOAD_COUNT`), and lines 21–22 validate PNG (`\x89PNG`) and JPEG (`\xff\xd8\xff`) magic bytes. `backend/app/services/storage.py` (`LocalStorage._path`) validates paths against traversal, null bytes, and `..` segments.
- **Reconstruction limits:** `stage_generating` (`worker/nexorra_worker.py:87-102`) runs TripoSR on a single background-removed image. The worker handles CUDA OOM (`_oom`, lines 44–46, 197–199) by emptying cache and failing the job while preserving completed stage checkpoints, and recovers stale jobs via `recover_stale(db)` (line 231).
- **Hardware:** `colab_worker.ipynb:10, 22, 69` targets a Colab T4 GPU (`WORKER_ID = "colab-t4"`).
- **Data handling:** Uploaded photos and generated outputs are stored in `storage/` via `LocalStorage` (`backend/app/services/storage.py`); no automatic deletion is implemented. Stage checkpoints are saved to `/tmp/nexorra-checkpoints/<job_id>` or, when `/content/drive/MyDrive` is mounted in Colab, to `/content/drive/MyDrive/nexorra-checkpoints` (`worker/nexorra_worker.py:23-28`).
- **Security:** See [SECURITY_FIXES.md](SECURITY_FIXES.md). Completed fixes include CWE-94 isolation-level allowlist, hardcoded credential removal, `PyJWT` 2.14.0 upgrade, NoSQL injection validators, path traversal checks, log injection sanitization, SSRF JWKS URL validation, `JSON.parse` shape validation, `pymongo`/`python-multipart` upgrades, and `MongoClient` shutdown cleanup. Deferred: `nexorra.token` remains in `localStorage` because FastAPI authenticates via `Authorization: Bearer <token>`.
