from contextlib import asynccontextmanager
import json
import logging
import os
import uuid

from fastapi import FastAPI, Request
from pymongo import MongoClient

from app.errors import APIError, api_error_handler
from app.routers import assets, auth_routes, internal, projects
from app.services.storage import LocalStorage

log = logging.getLogger("nexorra")


def create_app(db=None, storage=None) -> FastAPI:
    client: MongoClient | None = None
    if db is None:
        uri = os.environ.get("MONGODB_URI", "mongodb://127.0.0.1:27017")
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
    return app


app = create_app()
