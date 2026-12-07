import os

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


def _oid(job_id: str):
    from bson import ObjectId
    from bson.errors import InvalidId

    try:
        return ObjectId(job_id)
    except (InvalidId, TypeError):
        raise APIError(404, "JOB_NOT_FOUND", "That job does not exist.", {"job_id": job_id}) from None


@router.get("/assets/{asset_id}/input")
def input_image(asset_id: str, request: Request):
    require_worker(request)
    asset = request.app.state.db.assets.find_one({"_id": asset_id})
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
    body = await request.body()
    if not body:
        raise APIError(400, "EMPTY_OUTPUT", "Refusing an empty file.", {"filename": filename})
    request.app.state.storage.put(output_key(asset_id, filename), body)
    return {"ok": True, "filename": filename, "bytes": len(body)}


@router.post("/jobs/{job_id}/heartbeat")
def post_heartbeat(job_id: str, body: HeartbeatBody, request: Request):
    require_worker(request)
    if body.stage not in STAGE_PERCENT and body.stage != "queued":
        raise APIError(400, "BAD_STAGE", "Unknown stage.", {"stage": body.stage})
    job = heartbeat(request.app.state.db, _oid(job_id), body.stage, body.percent)
    if not job:
        raise APIError(409, "NOT_RUNNING", "Job is not running.", {"job_id": job_id})
    return public_job(job)


@router.post("/jobs/{job_id}/complete")
def post_complete(job_id: str, request: Request):
    require_worker(request)
    job = complete_job(request.app.state.db, _oid(job_id))
    if not job:
        raise APIError(409, "NOT_RUNNING", "Job is not running.", {"job_id": job_id})
    return public_job(job)


@router.post("/jobs/{job_id}/fail")
def post_fail(job_id: str, body: FailBody, request: Request):
    require_worker(request)
    job = fail_job(request.app.state.db, _oid(job_id), body.message, body.stage)
    if not job:
        raise APIError(404, "JOB_NOT_FOUND", "That job does not exist.", {"job_id": job_id})
    return public_job(job)
