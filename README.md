# Nexorra

Nexorra is a 3D asset generation studio that turns a single object photo into an interactive, exportable 3D mesh. It pairs a React 19 / Three.js Studio (`frontend/`) with a FastAPI backend (`backend/`), Supabase (Postgres, Auth, Storage, Realtime), and an asynchronous GPU worker (`worker/`) running TripoSR.

## Features & Limitations

### Features
- **Photo upload & quality scoring:** Upload JPEG, PNG, or WebP photos (up to 25 MB). Backend and frontend score blur, lighting, glare, resolution, and framing, and warn on busy backgrounds or low resolution.
- **Automated GPU pipeline:** `rembg` background removal, OpenCLIP category classification (category-aware framing for products vs. figurines/characters), TripoSR 3D reconstruction, 1024 px UV texture baking (`xatlas` + `moderngl`, with vertex-color fallback), and LOD decimation (`model_med.glb`, `model_low.glb`).
- **Live job tracking:** Supabase Realtime (`public.jobs`) with automatic 2s–4s polling fallback.
- **Interactive 3D viewer:** Orbit/pan/zoom, textured/solid/wireframe modes, material tuning, per-vertex confidence overlay (`seen` vs. `inferred`), and export checks (watertightness, manifold edges, triangle budgets for Unity/Unreal).
- **Exports & history:** Download `model.glb`, `model.obj`, and `model.stl`, manage projects in History, and delete projects/assets with full storage cleanup.

### Limitations
- **Single-photo input:** Occluded sides (such as the back of an object or deep interior cavities) are AI-inferred rather than directly observed.
- **No real-world scale:** Reconstructed meshes use normalized coordinates; measure the physical object before 3D printing or AR placement.
- **GPU dependency:** Real reconstruction requires an active GPU worker (`TripoSR` / `rembg` / `OpenCLIP`). The local mock pipeline is gated behind `NEXORRA_ALLOW_MOCK=1` for tests and CI only.
- **Single-process rate limiting:** Rate limiting is per server process, which is fine for a single instance.

---

## Architecture

```mermaid
flowchart LR
    U["Browser Studio<br/>(React 19 + Three.js)"] -->|Auth + Realtime| SB_AUTH["Supabase<br/>(Auth, Postgres, Storage)"]
    U -->|REST API| API["FastAPI Backend<br/>(Port 8000)"]
    API -->|SQL / RLS| SB_AUTH
    W["GPU Worker<br/>(Kaggle main / Colab backup)"] -->|Claim / Heartbeat via DATABASE_URL| SB_AUTH
    W -->|Fetch input & upload outputs<br/>via ngrok http 8000| API
    API -->|GLB / LODs / Confidence / Exports| U
```

---

## Tech Stack

| Layer | Technology | Purpose |
| :--- | :--- | :--- |
| Frontend | React 19, TanStack Start/Router, Tailwind CSS v4, Three.js | Studio UI, routing, interactive GLB viewer |
| Backend | FastAPI, Python 3.10–3.12, psycopg3, PyJWT | Authenticated REST API, job queue, mesh checks |
| Data & Auth | Supabase (Postgres, Auth, Storage, Realtime) | User accounts, RLS tables, private buckets, live job updates |
| GPU Worker | PyTorch, TripoSR, rembg, OpenCLIP, trimesh, xatlas, moderngl, fast-simplification | Segmentation, labeling, 3D mesh, UV baking, LODs, confidence |
| Tunnel | ngrok (`http 8000`) | Exposes local FastAPI backend to a GPU notebook worker |

---

## Folder Structure

```text
Nexorra/
├── .github/workflows/ci.yml   # GitHub Actions CI (frontend tests/typecheck + backend pytest)
├── .env.example               # Template for required environment variables (no secrets)
├── package.json               # Root concurrently dev scripts
├── frontend/                  # TanStack Start + React 19 + Three.js Studio
│   ├── src/components/        # Viewer (viewer.tsx), chrome, footer, processing studio
│   ├── src/lib/               # API client, CSP builder, GPU polling/realtime, studio state
│   └── src/routes/            # /, /dashboard, /new, /model, /history, /settings, /login, /services, /faq, /privacy, /terms
├── backend/                   # FastAPI API, Postgres queue, storage & mesh checks
│   ├── app/routers/           # projects, assets, internal worker endpoints, auth_routes
│   ├── app/services/          # auth, job_queue, job_state, limits, meshops, storage
│   ├── migrations/            # 0001_init.sql, 0002_supabase_auth.sql, 0003_jobs_realtime.sql
│   ├── scripts/               # setup_storage_buckets.py
│   └── tests/                 # pytest suite (CI runs against requirements-dev.txt)
└── worker/                    # Asynchronous GPU reconstruction worker
    ├── nexorra_worker.py      # Poll loop, preprocessing, confidence, quality report, upload
    ├── providers/             # ImageTo3DProvider interface, factory, TripoSRProvider
    ├── evaluation/            # Quality benchmarking helpers
    ├── build_notebook.py      # Generates both GPU worker notebooks
    ├── kaggle_worker.ipynb    # Main Kaggle GPU worker notebook
    ├── colab_worker.ipynb     # Backup Colab GPU worker notebook
    └── mock_worker.py         # Test/CI-only mock worker (requires NEXORRA_ALLOW_MOCK=1)
```

---

## Setup & Run (Windows PowerShell)

### 1. Environment Variables
Copy `.env.example` to `.env` at the repo root (and `frontend/.env.local` with `VITE_API_URL=http://localhost:8000` if needed). Never commit `.env` or expose `SUPABASE_SERVICE_ROLE_KEY` to the frontend.

| Variable | Side | Purpose |
| :--- | :--- | :--- |
| `DATABASE_URL` | Backend / Worker | Supabase Session or Transaction pooler Postgres URL |
| `SUPABASE_URL` | Backend | Supabase project URL for JWKS / Auth checks |
| `SUPABASE_PUBLISHABLE_KEY` | Backend | Supabase publishable/anon key |
| `SUPABASE_SERVICE_ROLE_KEY` | Backend only | Private Storage bucket access & setup script |
| `VITE_SUPABASE_URL` | Frontend | Supabase project URL for browser client |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | Frontend | Supabase publishable/anon key for browser client |
| `VITE_API_URL` | Frontend | FastAPI base URL (`http://localhost:8000`) |
| `STORAGE_BACKEND` | Backend | `local` (default for dev/tests) or `supabase` |
| `STORAGE_ROOT` | Backend | Local disk storage directory (`backend/storage`) |
| `WORKER_TOKEN` | Backend / Worker | Shared secret (32+ characters) for `/api/internal/*` |
| `CORS_ORIGINS` | Backend | Comma-separated allowed frontend origins |
| `PUBLIC_BACKEND_URL` | Worker | HTTPS tunnel URL pointing to port `8000` |
| `MODEL_BACKEND` | Worker | `triposr` (default) |
| `MC_RESOLUTION` | Worker | Marching cubes resolution (default `320`, auto-falls back to `256` on OOM) |
| `BEST_OF` | Worker | Optional multi-ratio candidate selection (default `1`) |
| `NEXORRA_ALLOW_MOCK` | Tests / CI | Must be `1` to run `pipeline="mock"` or `mock_worker.py` |

### 2. Supabase Migrations & Storage Buckets
Run the SQL migrations in order in the Supabase SQL Editor:
1. `backend/migrations/0001_init.sql` — core `projects`, `assets`, `jobs`, and `versions` tables.
2. `backend/migrations/0002_supabase_auth.sql` — `public.profiles`, auth signup trigger, and Row Level Security policies.
3. `backend/migrations/0003_jobs_realtime.sql` — `jobs_own_select` policy and adds `public.jobs` to `supabase_realtime`.

If using `STORAGE_BACKEND=supabase`, create the private `photos` and `outputs` buckets:
```powershell
python backend/scripts/setup_storage_buckets.py
```

### 3. Install & Run Locally (PowerShell)
```powershell
# Root dependencies (concurrently)
npm install

# Frontend dependencies
npm --prefix frontend install

# Backend virtual environment & dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r backend/requirements-dev.txt

# Start frontend (http://localhost:8080) and FastAPI backend (http://localhost:8000)
npm run dev
```
> **Deployment note:** When deploying `frontend/` to Vercel, set the **Root Directory** to `frontend`.

---

## GPU Worker Workflow

1. **Start the local backend** on port `8000` (`npm run dev` or `npm run dev:backend`).
2. **Start ngrok on port `8000`** (never `8080`, which is the Vite frontend):
   ```powershell
   ngrok http 8000
   ```
3. Configure the three worker secrets for your platform:
   - `DATABASE_URL`: Supabase pooler connection string
   - `WORKER_TOKEN`: exact match to `WORKER_TOKEN` in `.env`
   - `BACKEND_URL`: the current ngrok URL, with no trailing spaces or newlines
4. Open the current `<BACKEND_URL>/health` in a browser and confirm it returns `{"ok": true}`.
5. **Use Kaggle as the main worker:** run `worker/kaggle_worker.ipynb` with Internet On and a GPU enabled. Configure the secrets in Kaggle Add-ons → Secrets.
6. **Colab is a backup:** run `worker/colab_worker.ipynb`, configure each secret in the Secrets tab, and turn on “Notebook access”. The Colab notebook is not verified until its first run.

Both notebooks are generated from shared cells by `python worker/build_notebook.py`. They install dependencies, check the backend, load rembg and TripoSR, then poll for jobs. `NEXORRA_REF` defaults to `worker-stable`.

| Setting | Kaggle (main) | Colab (backup) |
| :--- | :--- | :--- |
| Secrets | `kaggle_secrets.UserSecretsClient` | `google.colab.userdata.get`; each secret needs “Notebook access” enabled |
| Work directory | `/kaggle/working` | `/content` |
| GPU setup | Internet On and a GPU accelerator | Internet On; Runtime → Change runtime type → T4 GPU |
| Known risks | Requires Kaggle Internet, GPU availability, configured Secrets, and a `NEXORRA_REF` available on GitHub | Backup is unverified; `torchmcubes` may fail to build for the preinstalled Python/torch/CUDA combination. Use Kaggle or an older Colab runtime if it does. The selected `NEXORRA_REF` must be available on GitHub. |

### Pipeline Stages & Outputs
1. `removing_background` (15%): `rembg` isolates the foreground, thresholds alpha at 128, keeps the largest connected component, and applies category-aware framing (`0.85` + square padding for products; `0.90` + tight crop for figurines/characters) → `mask.png`.
2. `recognizing` (30%): OpenCLIP (`ViT-B-32`) classifies the object label unless `label_locked=true`.
3. `generating` (70%): `TripoSRProvider` reconstructs the mesh, bakes a 1024 px UV texture atlas via `xatlas` + `moderngl` (falling back to vertex colors if no GL context), exports `model.glb`, `model.obj`, and `model.stl`, and creates trimesh-decimated LODs (`model_med.glb` at 30% faces, `model_low.glb` at 10% faces).
4. `confidence` (85%): `stage_confidence()` projects vertices against `cleaned_fg_mask.png` and checks camera-facing normals (`nz > 0.05`) to write per-vertex float32 values (`1.0` = seen, `0.0` = inferred) into `confidence.bin`. The Three.js viewer (`frontend/src/components/viewer.tsx`) maps `>= 0.5` to teal and `< 0.5` to amber when the Confidence overlay is toggled on.
5. `uploading` (95%): Uploads outputs via `/api/internal/assets/{asset_id}/outputs/{filename}` and records `quality_report.json` and `match_score`.

---

## API Endpoint Summary

- **Health:** `GET /health`
- **Projects & Uploads:** `GET /projects`, `POST /projects`, `GET /projects/{id}`, `DELETE /projects/{id}`, `POST /projects/{id}/assets`, `GET /assets/{id}/quality`
- **Generation & Exports:** `POST /assets/{id}/label`, `POST /assets/{id}/generate`, `GET /jobs/{id}`, `GET /assets/{id}/model`, `GET /assets/{id}/confidence`, `GET /assets/{id}/quality-report`, `GET /assets/{id}/export/{filename}`, `POST /assets/{id}/export-check`, `POST /assets/{id}/versions`, `DELETE /assets/{id}`
- **Internal Worker (`X-Worker-Token`):** `GET /api/internal/assets/{id}/input`, `PUT /api/internal/assets/{id}/outputs/{filename}`, `POST /api/internal/jobs/{id}/heartbeat`, `POST /api/internal/jobs/{id}/complete`, `POST /api/internal/jobs/{id}/fail`

---

## Testing & CI

CI (`.github/workflows/ci.yml`) runs on Node 22 and Python 3.10 with a Postgres 16 service:
```powershell
npm --prefix frontend install
npm --prefix frontend test
npm --prefix frontend run typecheck
pip install -r backend/requirements-dev.txt
python -m pytest backend/tests -q
```
- `test_gpu_integration` is skipped unless `NEXORRA_GPU=1`.
- Set `TEST_DATABASE_URL` to run backend tests against a live Postgres database instead of the in-memory stub.

---

## Security Notes

- **Row Level Security:** Supabase migrations (`0002`, `0003`) isolate `profiles`, `projects`, `assets`, `jobs`, and `versions` by `auth.uid()`.
- **JWT Verification:** `backend/app/services/auth.py` verifies Supabase JWTs against JWKS (`RS256`/`ES256`) with issuer/audience checks.
- **Worker Auth:** `/api/internal/*` requires `X-Worker-Token` matching `WORKER_TOKEN` (minimum 32 characters, validated at startup).
- **Server-Side Keys:** `SUPABASE_SERVICE_ROLE_KEY` is only read on the backend/storage setup script and is never exposed in `frontend/` or `VITE_*` variables.
- **CSP:** `frontend/src/lib/csp.ts` injects a strict `Content-Security-Policy` meta tag allowing `'self'`, Supabase, `VITE_API_URL`, `blob:` web workers, and approved image hosts.

---

## Troubleshooting

- **`PoolTimeout` / Postgres connection errors:** Use the Supabase **Session or Transaction pooler** URL for `DATABASE_URL` (direct DB hosts can be IPv6-only).
- **CORS errors in browser:** Ensure `CORS_ORIGINS` includes `http://localhost:8080` (or your deployed frontend origin).
- **Worker 403 / Vite `"Blocked request"`:** Your ngrok tunnel is pointing at port `8080` instead of `8000`. Run `ngrok http 8000` and update `BACKEND_URL` / `PUBLIC_BACKEND_URL`.
- **Job stuck in `queued`:** Confirm the Kaggle/Colab worker cell is running and `BACKEND_URL` matches the active ngrok URL. Stale running jobs recover after 300 s (up to 3 retries).
- **Notebook CUDA OOM:** Lower `MC_RESOLUTION` (e.g. `256`), set `BEST_OF=1`, or restart the notebook GPU session to clear fragmented VRAM.

---

## Project Rules for Coding Agents

- **App runtime:** Frontend runs on Vite (`0.0.0.0:8080`); FastAPI runs on port `8000`. Keep `frontend/public/__grok/`, `frontend/server/`, and `<PreviewHostBridge />` intact.
- **No fake production paths:** Never add mock fallbacks or placeholder metrics to production routes; `pipeline="mock"` requires `NEXORRA_ALLOW_MOCK=1`.
- **Verification:** Always run `npm --prefix frontend run typecheck`, `npm --prefix frontend test`, and `pytest backend/tests -q` (against `backend/requirements-dev.txt`) before finishing.

---

## Planned Features

- Multi-view photo fusion (combining multiple angles into a single reconstruction)
- Metric scale calibration from reference markers
- Automated post-processing presets for 3D printing hollowing/base-flattening
