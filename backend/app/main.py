from contextlib import asynccontextmanager
import json
import logging
import os
from pathlib import Path
from typing import Mapping
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from pymongo import MongoClient

from app.errors import APIError, api_error_handler
from app.routers import assets, auth_routes, internal, projects
from app.services.storage import LocalStorage

log = logging.getLogger("nexorra")

ROOT_ENV_PATH = Path(__file__).resolve().parents[2] / ".env"


def load_root_env(env_path: Path = ROOT_ENV_PATH) -> None:
    """Load key=value pairs from the repo root .env without overwriting existing env vars."""
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if " #" in value and not (value.startswith(("'", '"')) and value.endswith(("'", '"'))):
            value = value.split(" #", 1)[0].strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)


def select_mongo_uri(env: Mapping[str, str] | None = None) -> str:
    """Return MONGODB_ATLAS_URI when DB_MODE=atlas, otherwise MONGODB_URI."""
    source = os.environ if env is None else env
    mode = source.get("DB_MODE", "local").strip().lower()
    if mode == "atlas":
        uri = source.get("MONGODB_ATLAS_URI", "").strip()
        if not uri:
            raise RuntimeError("MONGODB_ATLAS_URI must be set when DB_MODE=atlas")
        return uri
    return source.get("MONGODB_URI", "mongodb://127.0.0.1:27017/nexorra").strip()


def validate_secrets(env: Mapping[str, str] | None = None) -> None:
    """Fail fast on startup if JWT_SECRET or WORKER_TOKEN is missing or shorter than 32 chars."""
    source = os.environ if env is None else env
    for name in ("JWT_SECRET", "WORKER_TOKEN"):
        value = source.get(name, "")
        if not value or len(value) < 32:
            raise RuntimeError(f"{name} must be set and at least 32 characters long")


def create_app(db=None, storage=None) -> FastAPI:
    load_root_env()
    validate_secrets()

    client: MongoClient | None = None
    if db is None:
        uri = select_mongo_uri()
        client = MongoClient(uri)
        db = client["nexorra"]

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            if client is not None:
                client.close()

    app = FastAPI(title="Nexorra", lifespan=lifespan)
    cors_origins = [
        origin.strip()
        for origin in os.environ.get("CORS_ORIGINS", "http://localhost:8080").split(",")
        if origin.strip()
    ]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_exception_handler(APIError, api_error_handler)
    app.state.db = db
    app.state.storage = storage or LocalStorage(os.environ.get("STORAGE_ROOT", "storage"))
    app.state.generate_buckets = {}

    @app.middleware("http")
    async def request_log(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        log.info(json.dumps({
            "request_id": request_id,
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
        }))
        return response

    app.include_router(auth_routes.router)
    app.include_router(projects.router)
    app.include_router(assets.router)
    app.include_router(internal.router)

    @app.get("/health")
    def health():
        return {"ok": True, "db_mode": os.environ.get("DB_MODE", "local").strip().lower()}

    return app


app = create_app()
