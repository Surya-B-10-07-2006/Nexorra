from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.errors import APIError
from app.models import GenerateResponse
from app.services.auth import owns, user_id_from_request
from app.services.job_queue import enqueue, public_job
from app.services.job_state import OUTPUT_FILES
from app.services.limits import allow_generate
from app.services.meshops import export_checks

router = APIRouter()


def output_key(asset_id: str, filename: str) -> str:
    return f"assets/{asset_id}/outputs/{filename}"


@router.post("/assets/{asset_id}/generate", response_model=GenerateResponse)
def generate(asset_id: str, request: Request):
    db = request.app.state.db
    asset = db.assets.find_one({"_id": asset_id})
    uid = user_id_from_request(request, required=bool(asset and asset.get("user_id")))
    if not asset or not owns(asset, uid):
        raise APIError(404, "ASSET_NOT_FOUND", "That asset does not exist.", {"asset_id": asset_id})
    if uid and not allow_generate(request.app.state.generate_buckets, uid):
        raise APIError(429, "RATE_LIMIT", "Too many generate requests. Wait a minute and try again.")
    running = db.jobs.find_one({"asset_id": asset_id, "status": {"$in": ["queued", "running"]}})
    if running:
        return {"job_id": str(running["_id"])}
    job = enqueue(db, asset_id, request_id=getattr(request.state, "request_id", None), user_id=uid)
    return {"job_id": str(job["_id"])}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request):
    from bson import ObjectId
    from bson.errors import InvalidId

    db = request.app.state.db
    try:
        oid = ObjectId(job_id)
    except (InvalidId, TypeError):
        raise APIError(404, "JOB_NOT_FOUND", "That job does not exist.", {"job_id": job_id}) from None
    job = public_job(db.jobs.find_one({"_id": oid}))
    if not job:
        raise APIError(404, "JOB_NOT_FOUND", "That job does not exist.", {"job_id": job_id})
    return job


def _file(request: Request, asset_id: str, filename: str) -> Response:
    if filename not in OUTPUT_FILES:
        raise APIError(404, "OUTPUT_NOT_FOUND", "Unknown output file.", {"filename": filename})
    db = request.app.state.db
    done = db.jobs.find_one({"asset_id": asset_id, "status": "done"})
    if not done:
        raise APIError(409, "NOT_READY", "The model is not ready yet.", {"asset_id": asset_id})
    data = request.app.state.storage.get(output_key(asset_id, filename))
    if data is None:
        raise APIError(404, "OUTPUT_NOT_FOUND", f"{filename} was not stored.", {"asset_id": asset_id})
    media = {
        "model.glb": "model/gltf-binary",
        "model.obj": "text/plain",
        "model.stl": "model/stl",
        "mask.png": "image/png",
        "confidence.bin": "application/octet-stream",
    }[filename]
    return Response(content=data, media_type=media)


@router.get("/assets/{asset_id}/model")
def model(asset_id: str, request: Request):
    return _file(request, asset_id, "model.glb")


@router.get("/assets/{asset_id}/confidence")
def confidence(asset_id: str, request: Request):
    return _file(request, asset_id, "confidence.bin")


@router.get("/assets/{asset_id}/export/{filename}")
def export_file(asset_id: str, filename: str, request: Request):
    return _file(request, asset_id, filename)


class MaterialBody(BaseModel):
    tint: str = "#d6d3d1"
    roughness: float = Field(ge=0, le=1)
    metalness: float = Field(ge=0, le=1)


@router.get("/assets/{asset_id}/export-check")
def export_check(asset_id: str, request: Request):
    uid = user_id_from_request(request, required=False)
    asset = request.app.state.db.assets.find_one({"_id": asset_id})
    if asset and asset.get("user_id") and not owns(asset, uid):
        raise APIError(404, "ASSET_NOT_FOUND", "That asset is not on this account.")
    storage = request.app.state.storage
    obj = storage.get(output_key(asset_id, "model.obj"))
    stl = storage.get(output_key(asset_id, "model.stl"))
    if obj is None and stl is None:
        raise APIError(409, "NOT_READY", "Export checks need a finished mesh.")
    units = "cm"
    if asset and asset.get("user_id"):
        user = request.app.state.db.users.find_one({"_id": asset["user_id"]})
        if user:
            units = user.get("units", "cm")
    text = obj.decode("utf-8", errors="replace") if obj else None
    return {"checks": export_checks(text, stl, units)}


@router.post("/assets/{asset_id}/versions")
def save_version(asset_id: str, body: MaterialBody, request: Request):
    uid = user_id_from_request(request, required=False)
    db = request.app.state.db
    asset = db.assets.find_one({"_id": asset_id})
    if not asset or (asset.get("user_id") and not owns(asset, uid)):
        raise APIError(404, "ASSET_NOT_FOUND", "That asset is not on this account.")
    glb = request.app.state.storage.get(output_key(asset_id, "model.glb"))
    if glb is None:
        raise APIError(409, "NOT_READY", "Generate a model before saving a material version.")
    import uuid

    version_id = uuid.uuid4().hex
    key = f"assets/{asset_id}/versions/{version_id}.glb"
    request.app.state.storage.put(key, glb)
    doc = {
        "_id": version_id,
        "asset_id": asset_id,
        "user_id": asset.get("user_id"),
        "material": {"tint": body.tint, "roughness": body.roughness, "metalness": body.metalness},
        "glb_key": key,
        "note": "Material factors are stored on the version. Geometry bytes are the worker GLB; the viewer applies tint, roughness, and metalness.",
    }
    db.versions.insert_one(doc)
    return {"version_id": version_id, "material": doc["material"]}


@router.get("/versions/{version_id}")
def get_version(version_id: str, request: Request):
    uid = user_id_from_request(request, required=False)
    doc = request.app.state.db.versions.find_one({"_id": version_id})
    if not doc or (doc.get("user_id") and not owns(doc, uid)):
        raise APIError(404, "VERSION_NOT_FOUND", "That version does not exist.")
    data = request.app.state.storage.get(doc["glb_key"])
    if data is None:
        raise APIError(404, "OUTPUT_NOT_FOUND", "Version file is missing.")
    return Response(content=data, media_type="model/gltf-binary", headers={"X-Nexorra-Tint": doc["material"]["tint"]})
