# Nexorra

Nexorra is a 3D asset generation studio and pipeline that turns prompts and reference images into 3D meshes. It pairs a React/Three.js Studio (`frontend/`) with a FastAPI backend (`backend/`) and an asynchronous GPU worker (`worker/`).

## Architecture

```
Studio (frontend/) ──► API (backend/) ──► Supabase Postgres ◄── GPU worker (worker/)
        │                     ▲                  │                        │
        └── Supabase Auth ────┘          Supabase Storage                 │
                                         ▲                                │
                                         └────────── API tunnel ──────────┘
```

## Project Structure

```text
Nexorra/
├── frontend/                  # TanStack Start + React 19 + Three.js Studio
│   ├── src/
│   │   ├── components/        # 3D GLB viewer (viewer.tsx), layout chrome, auth UI
│   │   ├── lib/               # API client, CSP builder, GPU polling helpers, studio state
│   │   └── routes/            # /, /dashboard, /new, /model, /history, /settings, /login
│   └── package.json
├── backend/                   # FastAPI API + Postgres job queue + Supabase/local storage
│   ├── app/
│   │   ├── routers/           # /projects, /assets, /jobs, /api/internal, /auth
│   │   └── services/          # job_queue, storage, auth, meshops, scoring, limits
│   ├── migrations/            # Postgres schema & Supabase RLS migrations
│   └── tests/                 # pytest suite
└── worker/                    # Model-independent GPU worker (TripoSR active, SF3D disabled)
    ├── nexorra_worker.py      # rembg -> OpenCLIP -> ImageTo3DProvider -> confidence -> upload
    ├── providers/             # ImageTo3DProvider interface, factory, TripoSRProvider, SF3D
    ├── build_notebook.py      # Generates colab_worker.ipynb (optional notebook)
    └── colab_worker.ipynb     # Optional T4 GPU worker notebook
```

> **Deployment note:** When deploying the frontend to Vercel, set the **Root Directory** to `frontend`.

## Environment Variables (`.env`)

Copy `.env.example` to `.env` at the repo root (`.env` is gitignored and never committed). Never put `SUPABASE_SERVICE_ROLE_KEY` in frontend code or `VITE_*` variables:

| Variable | Description | Example |
| :--- | :--- | :--- |
| `DATABASE_URL` | Supabase Session or Transaction pooler URL | `postgresql://postgres.REF:PASS@aws-0-REGION.pooler.supabase.com:6543/postgres` |
| `SUPABASE_URL` | Supabase project URL (backend) | `https://PROJECT_REF.supabase.co` |
| `SUPABASE_PUBLISHABLE_KEY` | Supabase publishable/anon key (backend fallback auth check) | `sb_publishable_...` |
| `SUPABASE_SERVICE_ROLE_KEY` | Backend/worker-only service role key (storage & RLS bypass) | `<service-role-key>` |
| `VITE_SUPABASE_URL` | Supabase project URL (frontend) | `https://PROJECT_REF.supabase.co` |
| `VITE_SUPABASE_PUBLISHABLE_KEY` | Supabase publishable/anon key (frontend) | `sb_publishable_...` |
| `STORAGE_BACKEND` | Storage backend (`local` or `supabase`) | `local` |
| `WORKER_TOKEN` | Shared worker secret (32+ chars) | `<random 48+ chars>` |
| `STORAGE_ROOT` | Local fallback storage directory | `backend/storage` |
| `CORS_ORIGINS` | Allowed frontend origins | `http://localhost:8080` |
| `VITE_API_URL` | Backend URL for Vite Studio | `http://localhost:8000` |
| `PUBLIC_BACKEND_URL` | Tunnel URL for Kaggle GPU worker (optional) | `https://your-tunnel.trycloudflare.com` |

## Supabase Setup (Database, Storage & Auth)

1. **Apply the Postgres migrations** in the Supabase SQL Editor (in order):
   - `backend/migrations/0001_init.sql`
   - `backend/migrations/0002_supabase_auth.sql` (creates `public.profiles`, the `auth.users` signup trigger, and enables Row Level Security)
2. **Use the pooler connection string** (Session or Transaction pooler) for `DATABASE_URL` in `.env` — the direct connection can be IPv6-only on some plans and may fail on mobile networks.
3. **Configure Supabase Auth** in the Supabase dashboard:
   - **Authentication → Providers → Email**: enable Email.
   - **Authentication → Sign In / Providers → Email**: turn **off** *Confirm email* for local development (turn it **on** before deployment). When enabled, `signUp` sends a confirmation link and the user must confirm their email before `signInWithPassword` issues a session.
   - **Authentication → URL Configuration**: set **Site URL** to `http://localhost:8080` and add `http://localhost:8080` (plus your deployed URL later) to **Redirect URLs**.
4. **Create private storage buckets** (`photos` and `outputs`) if using `STORAGE_BACKEND=supabase`:
   ```sh
   python backend/scripts/setup_storage_buckets.py
   ```
   Buckets remain private; the backend serves GLB/OBJ/STL and textures through authenticated API routes.

## Running Locally (Supabase + Mock Worker)

1. **Install dependencies:**
   ```sh
   npm install
   npm --prefix frontend install
   cd backend && pip install -r requirements-dev.txt
   ```
2. **Configure `.env`** with `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`, and `WORKER_TOKEN`.
3. **Start the Studio & API together:**
   ```sh
   npm run dev
   ```
   - Studio: `http://localhost:8080`
   - FastAPI backend: `http://localhost:8000`
4. **Start the local mock worker** (in another terminal):
   ```sh
   npm run dev:worker
   ```

## Run with Kaggle Notebooks (GPU)

1. Start the FastAPI backend on port `8000` (e.g. `npm run dev` or `uvicorn app.main:app --port 8000`).
2. Expose **port `8000`** (not `8080`, which is the Vite frontend):
   ```sh
   ngrok http 8000
   ```
3. Copy the HTTPS tunnel URL to `PUBLIC_BACKEND_URL` in `backend/.env` (or root `.env`) and to `BACKEND_URL` in Kaggle **Add-ons → Secrets** (alongside `DATABASE_URL`, `WORKER_TOKEN`, and `HF_TOKEN`).
4. Open `<PUBLIC_BACKEND_URL>/health` in a browser first and confirm it returns `{"ok": true}` (not Vite's `"Blocked request"` page).
5. Create a Kaggle Notebook with **Accelerator: GPU T4 x2** and **Internet: On**, clone this repo + `VAST-AI-Research/TripoSR`, set `MODEL_BACKEND=triposr`, and run `nexorra_worker.poll_forever(...)`.

## Known Limits

- When `STORAGE_BACKEND=local`, outputs are stored on the local disk (`STORAGE_ROOT`). Use `STORAGE_BACKEND=supabase` for cloud object storage.
- The Kaggle GPU worker depends on the tunnel (`PUBLIC_BACKEND_URL`). If the tunnel URL changes, update `BACKEND_URL` in your Kaggle Secrets.
- Real 3D reconstruction (`TripoSR` / `rembg` / `OpenCLIP`) requires a GPU worker (`MODEL_BACKEND=triposr` by default; `sf3d` provider is registered but disabled unless `SF3D_ENABLED=1`).
- Single-view reconstruction cannot directly observe occluded cavities (such as the deep inside of a mug from a side angle); unseen surfaces are AI-inferred and highlighted as inferred in the confidence overlay.

## Tests

```sh
npm test
```

Or run individually:
```sh
npm --prefix frontend test
cd backend && python -m pytest tests -q
```
*(Note: Backend and worker are tested on Python 3.10 and 3.12. `test_gpu_integration` is skipped unless `NEXORRA_GPU=1`. Set `TEST_DATABASE_URL` to run backend tests against a real Postgres instance.)*
