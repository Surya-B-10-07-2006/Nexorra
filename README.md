# Nexorra

Nexorra is a 3D asset generation studio and pipeline that turns prompts and reference images into 3D meshes. It pairs a React/Three.js Studio frontend with a FastAPI backend API and an asynchronous GPU worker.

## Architecture

```
┌─────────────────────────┐
│   frontend/ (Studio)    │  React, TanStack Start, Vite, Three.js
└───────────┬─────────────┘
            │ HTTP / REST
            ▼
┌─────────────────────────┐
│   backend/ (API)        │  FastAPI, MongoDB, local/object storage
└───────────┬─────────────┘
            │ Polls jobs & uploads outputs
            ▼
┌─────────────────────────┐
│   worker/ (GPU Worker)  │  nexorra_worker.py (TripoSR) / mock_worker.py
└─────────────────────────┘
```

> **Deployment note:** When deploying the frontend to Vercel, set the **Root Directory** to `frontend`.

## Setup

1. **Configure environment variables:**
   ```sh
   cp .env.example .env
   ```
   Fill in `MONGODB_URI`, `JWT_SECRET`, `WORKER_TOKEN`, `STORAGE_ROOT`, and `VITE_API_URL` in `.env`.

2. **Install and run the backend:**
   ```sh
   cd backend
   pip install -r requirements-dev.txt
   uvicorn app.main:app --reload
   ```
   Or from the repo root: `npm run dev:backend`

3. **Install and run the frontend:**
   ```sh
   npm --prefix frontend install
   npm run dev:frontend
   ```

4. **Run the worker (mock or GPU):**
   - Local mock worker:
     ```sh
     npm run dev:worker
     ```
   - GPU worker: run `worker/nexorra_worker.py` or use `worker/colab_worker.ipynb` on a Colab T4.

## Project Status

- **Working now:** Studio UI, project/job creation, FastAPI job queue and asset endpoints, mock worker end-to-end loop, and Colab GPU worker notebook.
- **Partial:** Studio mesh preview currently renders a placeholder estimate while waiting on full-pipeline GPU outputs.
- **Planned:** Production object storage integration, expanded mesh post-processing, and stricter startup secret validation.

## Tests

Run all frontend and backend tests from the repo root:

```sh
npm test
```

Or run them individually:

```sh
npm --prefix frontend test
npm --prefix frontend run typecheck
pytest backend/tests -q
```
