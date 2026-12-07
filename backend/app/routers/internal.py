import os
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.errors import APIError
from app.models import FailBody, HeartbeatBody
from app.routers.assets import output_key
from app.services.job_queue import complete_job, fail_job, heartbeat, public_job
from app.services.job_state import OUTPUT_FILES, STAGE_PERCENT

router = APIRouter(prefix="/api/internal")


def require_worker(request: Request) -> None:
    expected = os.environ.get("WORKER_TOKEN", "")
    if len(expected) < 32:
        raise RuntimeError("WORKER_TOKEN must be set and at least 32 characters long")
    got = request.headers.get("x-worker-token")
    if not got or got != expected:
        raise APIError(401, "WORKER_UNAUTHORIZED", "Missing or invalid X-Worker-Token.")


def _parse_uuid(value: str, code: str, message: str, details: dict | None = None) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError):
        raise APIError(404, code, message, details) from None


@router.get("/assets/{asset_id}/input")
def input_image(asset_id: str, request: Request):
    require_worker(request)
    aid = _parse_uuid(asset_id, "ASSET_NOT_FOUND", "No input image for this asset.", {"asset_id": asset_id})
    with request.app.state.db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT input_key FROM assets WHERE id = %s", (aid,))
            asset = cur.fetchone()
    if not asset or not asset.get("input_key"):
        raise APIError(404, "ASSET_NOT_FOUND", "No input image for this asset.", {"asset_id": asset_id})
    data = request.app.state.storage.get(asset["input_key"])
    if data is None:
        raise APIError(404, "ASSET_NOT_FOUND", "Input image is missing from storage.", {"asset_id": asset_id})
    return Response(content=data, media_type="image/png")


@router.put("/assets/{asset_id}/outputs/{filename}")
async def put_output(asset_id: str, filename: str, request: Request):
    require_worker(request)
    if filename not in OUTPUT_FILES:
        raise APIError(400, "BAD_OUTPUT", "That output name is not part of the pipeline.", {"filename": filename})
    aid = _parse_uuid(asset_id, "ASSET_NOT_FOUND", "That asset does not exist.", {"asset_id": asset_id})
    body = await request.body()
    if not body:
        raise APIError(400, "EMPTY_OUTPUT", "Refusing an empty file.", {"filename": filename})
    request.app.state.storage.put(output_key(aid, filename), body)
    return {"ok": True, "filename": filename, "bytes": len(body)}


@router.post("/jobs/{job_id}/heartbeat")
def post_heartbeat(job_id: str, body: HeartbeatBody, request: Request):
    require_worker(request)
    if body.stage not in STAGE_PERCENT and body.stage != "queued":
        raise APIError(400, "BAD_STAGE", "Unknown stage.", {"stage": body.stage})
    jid = _parse_uuid(job_id, "JOB_NOT_FOUND", "That job does not exist.", {"job_id": job_id})
    job = heartbeat(request.app.state.db, jid, body.stage, body.percent)
    if not job:
        raise APIError(409, "NOT_RUNNING", "Job is not running.", {"job_id": job_id})
    return public_job(job)


@router.post("/jobs/{job_id}/complete")
def post_complete(job_id: str, request: Request):
    require_worker(request)
    jid = _parse_uuid(job_id, "JOB_NOT_FOUND", "That job does not exist.", {"job_id": job_id})
    job = complete_job(request.app.state.db, jid)
    if not job:
        raise APIError(409, "NOT_RUNNING", "Job is not running.", {"job_id": job_id})
    return public_job(job)


@router.post("/jobs/{job_id}/fail")
def post_fail(job_id: str, body: FailBody, request: Request):
    require_worker(request)
    jid = _parse_uuid(job_id, "JOB_NOT_FOUND", "That job does not exist.", {"job_id": job_id})
    job = fail_job(request.app.state.db, jid, body.message, body.stage)
    if not job:
        raise APIError(404, "JOB_NOT_FOUND", "That job does not exist.", {"job_id": job_id})
    return public_job(job)
