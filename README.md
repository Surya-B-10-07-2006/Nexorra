# Nexorra

Nexorra is a 3D asset generation studio and pipeline that turns prompts and reference images into 3D meshes. It pairs a React/Three.js Studio (`frontend/`) with a FastAPI backend (`backend/`) and an asynchronous GPU worker (`worker/`).

## Architecture

```
Studio (frontend/) ──► API (backend/) ──► Supabase Postgres ◄── Colab worker (worker/)
                              ▲                  │                        │
                              │          Supabase Storage                 │
                              └──────────────── API tunnel ───────────────┘
```

> **Deployment note:** When deploying the frontend to Vercel, set the **Root Directory** to `frontend`.

## Environment Variables (`.env`)

Copy `.env.example` to `.env` at the repo root (`.env` is gitignored and never committed):

| Variable | Description | Example |
| :--- | :--- | :--- |
| `DATABASE_URL` | Supabase Session or Transaction pooler URL | `postgresql://postgres.REF:PASS@aws-0-REGION.pooler.supabase.com:6543/postgres` |
| `SUPABASE_URL` | Supabase project URL | `https://PROJECT_REF.supabase.co` |
| `SUPABASE_SERVICE_ROLE_KEY` | Backend-only service role key (required when `STORAGE_BACKEND=supabase`) | `<service-role-key>` |
| `STORAGE_BACKEND` | Storage backend (`local` or `supabase`) | `local` |
| `JWT_SECRET` | Auth signing secret (32+ chars) | `<random 48+ chars>` |
| `WORKER_TOKEN` | Shared worker secret (32+ chars) | `<random 48+ chars>` |
| `STORAGE_ROOT` | Local fallback storage directory | `backend/storage` |
| `CORS_ORIGINS` | Allowed frontend origins | `http://localhost:8080` |
| `VITE_API_URL` | Backend URL for Vite Studio | `http://localhost:8000` |
| `PUBLIC_BACKEND_URL` | Tunnel URL for Colab worker (optional) | `https://your-tunnel.trycloudflare.com` |

## Supabase Setup

1. **Apply the Postgres schema** (`backend/migrations/0001_init.sql`) in the Supabase SQL Editor or via `psql "$DATABASE_URL" -f backend/migrations/0001_init.sql`.
2. **Use the pooler connection string** (Session or Transaction pooler) for `DATABASE_URL` in `.env` — the direct connection can be IPv6-only on some plans and may fail on mobile networks.
3. **Create private storage buckets** (`photos` and `outputs`) if using `STORAGE_BACKEND=supabase`:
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
2. **Configure `.env`** with `DATABASE_URL` (and `STORAGE_BACKEND=local` for offline disk storage or `supabase` with `SUPABASE_URL` + `SUPABASE_SERVICE_ROLE_KEY`).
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

## Running with Colab (Supabase + Tunnel)

1. Set `DATABASE_URL` in `.env` (using the Supabase pooler URL).
2. Start a tunnel for backend port `8000` (e.g. `cloudflared tunnel --url http://localhost:8000` or `ngrok http 8000`) and set `PUBLIC_BACKEND_URL` in `.env`.
3. Open `worker/colab_worker.ipynb` in Google Colab (T4 GPU) and enter `DATABASE_URL`, `BACKEND_URL` (the tunnel URL), and `WORKER_TOKEN`.
4. Run `npm run dev` locally and submit a job from the Studio.

## Known Limits

- When `STORAGE_BACKEND=local`, outputs are stored on the local disk (`STORAGE_ROOT`). Use `STORAGE_BACKEND=supabase` for cloud object storage.
- The Colab worker depends on the tunnel (`PUBLIC_BACKEND_URL`). If the tunnel URL changes, update `BACKEND_URL` in Colab.
- The Studio's in-browser mesh is a placeholder estimate (`Preview (not reconstructed)`) when the backend/worker is offline.
- Real 3D reconstruction (`TripoSR` / `rembg` / `OpenCLIP`) requires a GPU worker (e.g., Colab T4).
- Pre-existing TypeScript typecheck errors remain in four frontend route files (`dashboard.tsx`, `history.tsx`, `model.tsx`, and `new.tsx`).

## Tests

```sh
npm test
```

Or run individually:
```sh
npm --prefix frontend test
cd backend && python -m pytest tests -q
```
*(Note: `test_gpu_integration` is skipped unless `NEXORRA_GPU=1`. Set `TEST_DATABASE_URL` to run backend tests against a real Postgres instance.)*
