# Nexorra Actual Workflow

## Numbered Steps

1. **Upload photos** — `frontend/src/routes/new.tsx` · `generateOnGpu()`
   - `POST /projects` → creates row in `projects` table
   - `POST /projects/{id}/assets` (multipart) → `backend/app/routers/projects.py` · `upload_assets()`
   - Backend validates image (PIL), stores bytes at key `assets/{asset_id}/input` (local disk under `STORAGE_ROOT` or Supabase `photos` bucket), inserts row into `assets` table with `status='uploaded'`

2. **Optional label correction** — `frontend/src/routes/new.tsx`
   - `POST /assets/{asset_id}/label` → `backend/app/routers/projects.py` · `set_label()`
   - Sets `label_locked=true` on the `assets` row so the worker won't overwrite it

3. **Job creation** — `frontend/src/routes/new.tsx` · `generateOnGpu()`
   - `POST /assets/{asset_id}/generate` → `backend/app/routers/assets.py` · `generate()`
   - Calls `enqueue()` in `backend/app/services/job_queue.py`
   - Inserts row into `jobs` table with `status='queued'`, `stage='queued'`, `percent=0`
   - Returns `{ job_id }` to the browser; browser stores it in `localStorage` via `rememberGpu()`

4. **Worker claims the job** — `worker/nexorra_worker.py` · `poll_forever()`
   - Worker connects directly to Postgres (same `DATABASE_URL`)
   - Calls `claim_job()` which does `SELECT … FOR UPDATE SKIP LOCKED` on `jobs WHERE status='queued'`
   - Updates row to `status='running'`, `stage='removing_background'`

5. **Worker fetches the photo** — `worker/nexorra_worker.py` · `_http_download()`
   - `GET /api/internal/assets/{asset_id}/input` with `X-Worker-Token` header
   - Served by `backend/app/routers/internal.py` · `input_image()`
   - Backend reads from storage and returns raw image bytes

6. **Worker runs the pipeline** — `worker/nexorra_worker.py` · `run_job()`
   - `removing_background`: rembg → `mask.png`
   - `recognizing`: OpenCLIP → updates `assets.label` in Postgres (unless `label_locked`)
   - `generating`: TripoSR → `model.glb`, `model.obj`, `model.stl`
   - `confidence`: float32 per-vertex blob → `confidence.bin`
   - Worker sends `POST /api/internal/jobs/{job_id}/heartbeat` after each stage

7. **Worker uploads outputs** — `worker/nexorra_worker.py` · `_http_upload()`
   - `PUT /api/internal/assets/{asset_id}/outputs/{filename}` with `X-Worker-Token`
   - Served by `backend/app/routers/internal.py` · `put_output()`
   - Stores each file at key `assets/{asset_id}/outputs/{filename}` (local or Supabase `outputs` bucket)
   - Files: `mask.png`, `model.glb`, `model.obj`, `model.stl`, `confidence.bin`

8. **Worker marks job complete** — `worker/nexorra_worker.py` · `run_job()` end
   - `POST /api/internal/jobs/{job_id}/complete` → `backend/app/routers/internal.py` · `post_complete()`
   - Calls `complete_job()` in `job_queue.py`: sets `status='done'`, `stage='uploading'`, `percent=100`

9. **Browser polls for completion** — `frontend/src/routes/model.tsx` · `pollAndLoad()`
   - `GET /jobs/{job_id}` every 2 s → `backend/app/routers/assets.py` · `get_job()`
   - Returns `{ status, stage, percent, error }`
   - When `status='done'`, browser calls `GET /assets/{asset_id}/model`

10. **Browser loads the GLB** — `frontend/src/routes/model.tsx` · `loadGlb()`
    - `GET /assets/{asset_id}/model` → `backend/app/routers/assets.py` · `model()` → `_file()`
    - Checks `jobs WHERE status='done'`, reads `model.glb` from storage, returns binary
    - Browser also fetches `GET /assets/{asset_id}/confidence` for the overlay

11. **Export** — `frontend/src/routes/model.tsx` · `downloadServerExport()` in `frontend/src/lib/api.ts`
    - GLB: `GET /assets/{asset_id}/model`
    - OBJ: `GET /assets/{asset_id}/export/model.obj`
    - STL: `GET /assets/{asset_id}/export/model.stl`
    - All served by `backend/app/routers/assets.py` · `export_file()` → `_file()`

12. **Delete** — `frontend/src/routes/dashboard.tsx` or `history.tsx`
    - `DELETE /projects/{project_id}` → `backend/app/routers/projects.py` · `delete_project()`
    - Deletes `projects` row (cascades to `assets` and `jobs`), then removes all storage keys
    - `DELETE /assets/{asset_id}` → `backend/app/routers/assets.py` · `delete_asset()` for single-asset delete

---

## Mermaid Diagram

```mermaid
sequenceDiagram
    participant B as Browser (React)
    participant API as FastAPI
    participant DB as Postgres (jobs / assets)
    participant ST as Storage (local or Supabase)
    participant W as Colab Worker

    B->>API: POST /projects
    API->>DB: INSERT projects
    B->>API: POST /projects/{id}/assets (multipart)
    API->>ST: put assets/{id}/input
    API->>DB: INSERT assets (status=uploaded)
    B->>API: POST /assets/{id}/label (optional)
    API->>DB: UPDATE assets label_locked=true
    B->>API: POST /assets/{id}/generate
    API->>DB: INSERT jobs (status=queued)
    API-->>B: { job_id }

    W->>DB: SELECT jobs FOR UPDATE SKIP LOCKED
    DB-->>W: job row (status→running)
    W->>API: GET /api/internal/assets/{id}/input  [X-Worker-Token]
    API->>ST: get assets/{id}/input
    ST-->>API: image bytes
    API-->>W: image bytes

    loop each stage
        W->>API: POST /api/internal/jobs/{id}/heartbeat  [X-Worker-Token]
        API->>DB: UPDATE jobs stage/percent
    end

    W->>API: PUT /api/internal/assets/{id}/outputs/mask.png  [X-Worker-Token]
    W->>API: PUT /api/internal/assets/{id}/outputs/model.glb  [X-Worker-Token]
    W->>API: PUT /api/internal/assets/{id}/outputs/model.obj  [X-Worker-Token]
    W->>API: PUT /api/internal/assets/{id}/outputs/model.stl  [X-Worker-Token]
    W->>API: PUT /api/internal/assets/{id}/outputs/confidence.bin  [X-Worker-Token]
    API->>ST: put assets/{id}/outputs/*
    W->>API: POST /api/internal/jobs/{id}/complete  [X-Worker-Token]
    API->>DB: UPDATE jobs status=done

    loop every 2 s until done
        B->>API: GET /jobs/{job_id}
        API->>DB: SELECT jobs
        DB-->>API: { status, stage, percent }
        API-->>B: job status
    end

    B->>API: GET /assets/{id}/model
    API->>DB: SELECT jobs WHERE status=done
    API->>ST: get assets/{id}/outputs/model.glb
    ST-->>API: GLB bytes
    API-->>B: GLB bytes (model/gltf-binary)

    B->>API: GET /assets/{id}/export/model.obj
    B->>API: GET /assets/{id}/export/model.stl
    B->>API: DELETE /projects/{id}
    API->>DB: DELETE projects (cascade)
    API->>ST: delete all asset keys
```

---

## Where It Can Fail

| Step | Most likely failure | Signal |
|---|---|---|
| Upload | File > 25 MB, wrong format, or side < 128 px | HTTP 400 `UPLOAD_SIZE` / `UPLOAD_TYPE` / `UPLOAD_RES` in browser console |
| Job creation | Rate limit (in-memory token bucket) | HTTP 429 `RATE_LIMIT` |
| Worker claim | No worker running; job stays `queued` forever | `GET /jobs/{id}` returns `status=queued` indefinitely |
| Worker fetch photo | `BACKEND_URL` tunnel expired or wrong `WORKER_TOKEN` | Worker log: `urllib.error.HTTPError: 401` or connection refused |
| rembg / TripoSR | GPU OOM | `jobs.error` = "GPU ran out of memory…"; `status=failed` |
| Worker upload | Tunnel down mid-job | Worker log: `upload model.glb failed: 5xx`; job stays `running` until heartbeat timeout (300 s), then re-queued up to 3 times |
| Heartbeat timeout | Worker crashed silently | After 300 s `recover_stale()` re-queues (up to 3 attempts), then sets `status=failed` |
| GLB serve | Job not `done` yet | HTTP 409 `NOT_READY`; browser shows "Waiting for worker output…" |
| Export | Output file missing from storage | HTTP 404 `OUTPUT_NOT_FOUND` |

---

## What the Arrows in My Notes Got Wrong

The original architecture diagram showed:

```
Studio (frontend/) ──► API (backend/) ──► Supabase Postgres ◄── Colab worker (worker/)
```

Corrections:

1. **Worker → Postgres is direct, not via the API.** The worker connects to Postgres with its own `DATABASE_URL` to call `claim_job()`, `heartbeat()`, `complete_job()`, and `fail_job()` directly. The arrow `Supabase Postgres ◄── Colab worker` is correct in direction but the README implies the worker only touches Postgres indirectly through the API — it does not. `nexorra_worker.py` imports `app.services.job_queue` and calls it with a direct DB pool.

2. **Worker → API for photo download and output upload.** The worker calls the API over HTTP (`BACKEND_URL`) for two things: `GET /api/internal/assets/{id}/input` and `PUT /api/internal/assets/{id}/outputs/{filename}`. These arrows were missing from the original diagram.

3. **Browser never contacts the worker or Colab directly.**
   - Does the browser call the worker? **No.** Every browser request goes to `VITE_API_URL` (FastAPI). Proof: `frontend/src/lib/api.ts` — all calls use `apiFetch()` which prefixes `VITE_API_URL`.
   - Does Colab call the browser? **No.** The worker only calls Postgres and the FastAPI backend (`BACKEND_URL`). Proof: `worker/nexorra_worker.py` · `_http_download()` and `_http_upload()` — both target `BACKEND_URL`, never a browser origin.

4. **Storage is not always Supabase Storage.** The diagram labels it "Supabase Storage" unconditionally. When `STORAGE_BACKEND=local`, files go to local disk (`STORAGE_ROOT`). The storage backend is selected at startup in `backend/app/services/storage.py` · `select_storage()`.
