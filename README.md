# Nexorra

Nexorra is a 3D asset generation studio and pipeline that turns prompts and reference images into 3D meshes. It pairs a React/Three.js Studio (`frontend/`) with a FastAPI backend (`backend/`) and an asynchronous GPU worker (`worker/`).

## Architecture

```
Studio (frontend/) ──► API (backend/) ──► MongoDB ◄── Colab worker (worker/)
                              ▲                            │
                              └──────── API tunnel ────────┘
```

> **Deployment note:** When deploying the frontend to Vercel, set the **Root Directory** to `frontend`.

## Environment Variables (`.env`)

Copy `.env.example` to `.env` at the repo root (`.env` is gitignored and never committed):

| Variable | Description | Example |
| :--- | :--- | :--- |
| `MONGODB_URI` | Local MongoDB URI (Compass) | `mongodb://127.0.0.1:27017/nexorra` |
| `MONGODB_ATLAS_URI` | MongoDB Atlas URI for Colab | `mongodb+srv://USER:PASS@CLUSTER/nexorra?retryWrites=true&w=majority` |
| `DB_MODE` | Database mode (`local` or `atlas`) | `local` |
| `JWT_SECRET` | Auth signing secret (32+ chars) | `<random 48+ chars>` |
| `WORKER_TOKEN` | Shared worker secret (32+ chars) | `<random 48+ chars>` |
| `STORAGE_ROOT` | Backend storage directory | `backend/storage` |
| `CORS_ORIGINS` | Allowed frontend origins | `http://localhost:8080` |
| `VITE_API_URL` | Backend URL for Vite Studio | `http://localhost:8000` |
| `PUBLIC_BACKEND_URL` | Tunnel URL for Colab worker (optional) | `https://your-tunnel.trycloudflare.com` |

## Running Locally (MongoDB Compass + Mock Worker)

1. **Install dependencies:**
   ```sh
   npm install
   npm --prefix frontend install
   cd backend && pip install -r requirements-dev.txt
   ```
2. **Start MongoDB locally** (open MongoDB Compass at `mongodb://127.0.0.1:27017/nexorra`; the `nexorra` database appears after the first write).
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

## Running with Colab (MongoDB Atlas + Tunnel)

1. Set `DB_MODE=atlas` and `MONGODB_ATLAS_URI` in `.env`.
2. Start a tunnel for backend port `8000` (e.g. `cloudflared tunnel --url http://localhost:8000` or `ngrok http 8000`) and set `PUBLIC_BACKEND_URL` in `.env`.
3. Open `worker/colab_worker.ipynb` in Google Colab (T4 GPU) and enter `MONGODB_ATLAS_URI`, `BACKEND_URL` (the tunnel URL), and `WORKER_TOKEN`.
4. Run `npm run dev` locally and submit a job from the Studio.

## Known Limits

- Outputs are stored on the laptop disk (`STORAGE_ROOT`). A deployed version will need object storage.
- The Colab worker depends on the tunnel (`PUBLIC_BACKEND_URL`). If the tunnel URL changes, update `BACKEND_URL` in Colab.
- MongoDB Atlas access is limited to the IPs in the Atlas IP access list (phone hotspot IPs can change).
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
*(Note: `test_gpu_integration` is skipped unless `NEXORRA_GPU=1`.)*
