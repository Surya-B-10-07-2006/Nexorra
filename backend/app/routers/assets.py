import uuid

from fastapi import APIRouter, Request
from fastapi.responses import Response
from psycopg.types.json import Jsonb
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


def _parse_uuid(value: str, code: str, message: str, details: dict | None = None) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError):
        raise APIError(404, code, message, details) from None


@router.post("/assets/{asset_id}/generate", response_model=GenerateResponse)
def generate(asset_id: str, request: Request):
    uid = user_id_from_request(request)
    db = request.app.state.db
    aid = _parse_uuid(asset_id, "ASSET_NOT_FOUND", "That asset does not exist.", {"asset_id": asset_id})
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM assets WHERE id = %s", (aid,))
            asset = cur.fetchone()
    if not asset or not owns(asset, uid):
        raise APIError(404, "ASSET_NOT_FOUND", "That asset does not exist.", {"asset_id": asset_id})
    if uid and not allow_generate(request.app.state.generate_buckets, uid):
        raise APIError(429, "RATE_LIMIT", "Too many generate requests. Wait a minute and try again.")
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id FROM jobs
                WHERE asset_id = %s AND status IN ('queued', 'running')
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (aid,),
            )
            running = cur.fetchone()
    if running:
        return {"job_id": str(running["id"])}
    job = enqueue(db, aid, request_id=getattr(request.state, "request_id", None), user_id=uid)
    return {"job_id": str(job["id"])}


@router.delete("/assets/{asset_id}", status_code=204)
def delete_asset(asset_id: str, request: Request):
    uid = user_id_from_request(request)
    aid = _parse_uuid(asset_id, "ASSET_NOT_FOUND", "That asset does not exist.", {"asset_id": asset_id})
    with request.app.state.db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, user_id, project_id, input_key FROM assets WHERE id = %s", (aid,))
            asset = cur.fetchone()
            if not asset or not owns(asset, uid):
                raise APIError(404, "ASSET_NOT_FOUND", "That asset does not exist.", {"asset_id": asset_id})
            cur.execute("DELETE FROM assets WHERE id = %s", (aid,))
            if asset.get("project_id"):
                cur.execute(
                    """
                    UPDATE projects
                    SET asset_ids = COALESCE(
                        (SELECT jsonb_agg(elem) FROM jsonb_array_elements_text(asset_ids) AS elem WHERE elem <> %s),
                        '[]'::jsonb
                    )
                    WHERE id = %s
                    """,
                    (aid, str(asset["project_id"])),
                )
        conn.commit()
    storage = request.app.state.storage
    if asset.get("input_key"):
        storage.delete(asset["input_key"])
    for filename in OUTPUT_FILES:
        storage.delete(output_key(aid, filename))
    return Response(status_code=204)


@router.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request):
    db = request.app.state.db
    jid = _parse_uuid(job_id, "JOB_NOT_FOUND", "That job does not exist.", {"job_id": job_id})
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM jobs WHERE id = %s", (jid,))
            row = cur.fetchone()
    job = public_job(row)
    if not job:
        raise APIError(404, "JOB_NOT_FOUND", "That job does not exist.", {"job_id": job_id})
    return job


def _file(request: Request, asset_id: str, filename: str) -> Response:
    if filename not in OUTPUT_FILES:
        raise APIError(404, "OUTPUT_NOT_FOUND", "Unknown output file.", {"filename": filename})
    uid = user_id_from_request(request)
    db = request.app.state.db
    aid = _parse_uuid(asset_id, "ASSET_NOT_FOUND", "That asset does not exist.", {"asset_id": asset_id})
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, user_id FROM assets WHERE id = %s", (aid,))
            asset = cur.fetchone()
            if not asset or not owns(asset, uid):
                raise APIError(404, "ASSET_NOT_FOUND", "That asset does not exist.", {"asset_id": asset_id})
            cur.execute(
                "SELECT id FROM jobs WHERE asset_id = %s AND status = 'done' LIMIT 1",
                (aid,),
            )
            done = cur.fetchone()
    if not done:
        raise APIError(409, "NOT_READY", "The model is not ready yet.", {"asset_id": asset_id})
    data = request.app.state.storage.get(output_key(aid, filename))
    if data is None:
        raise APIError(404, "OUTPUT_NOT_FOUND", f"{filename} was not stored.", {"asset_id": asset_id})
    media = {
        "model.glb": "model/gltf-binary",
        "model_med.glb": "model/gltf-binary",
        "model_low.glb": "model/gltf-binary",
        "model.obj": "text/plain",
        "model.stl": "model/stl",
        "mask.png": "image/png",
        "confidence.bin": "application/octet-stream",
        "quality_report.json": "application/json",
        "preview.png": "image/png",
        "mesh_stats.json": "application/json",
    }[filename]
    return Response(content=data, media_type=media)


@router.get("/assets/{asset_id}/model")
def model(asset_id: str, request: Request):
    return _file(request, asset_id, "model.glb")


@router.get("/assets/{asset_id}/confidence")
def confidence(asset_id: str, request: Request):
    return _file(request, asset_id, "confidence.bin")


@router.get("/assets/{asset_id}/quality-report")
def quality_report(asset_id: str, request: Request):
    return _file(request, asset_id, "quality_report.json")


@router.get("/assets/{asset_id}/export/{filename}")
def export_file(asset_id: str, filename: str, request: Request):
    return _file(request, asset_id, filename)


class MaterialBody(BaseModel):
    tint: str = "#d6d3d1"
    roughness: float = Field(ge=0, le=1)
    metalness: float = Field(ge=0, le=1)


@router.get("/assets/{asset_id}/export-check")
def export_check(asset_id: str, request: Request):
    uid = user_id_from_request(request)
    aid = _parse_uuid(asset_id, "ASSET_NOT_FOUND", "That asset is not on this account.")
    db = request.app.state.db
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM assets WHERE id = %s", (aid,))
            asset = cur.fetchone()
    if not asset or not owns(asset, uid):
        raise APIError(404, "ASSET_NOT_FOUND", "That asset is not on this account.")
    storage = request.app.state.storage
    obj = storage.get(output_key(aid, "model.obj"))
    stl = storage.get(output_key(aid, "model.stl"))
    if obj is None and stl is None:
        raise APIError(409, "NOT_READY", "Export checks need a finished mesh.")
    units = "cm"
    if asset.get("user_id"):
        with db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT units FROM profiles WHERE id = %s", (str(asset["user_id"]),))
                profile = cur.fetchone()
        if profile:
            units = profile.get("units", "cm")
    text = obj.decode("utf-8", errors="replace") if obj else None
    raw_stats = storage.get(output_key(aid, "mesh_stats.json"))
    mesh_stats = None
    if raw_stats:
        try:
            import json

            mesh_stats = json.loads(raw_stats.decode("utf-8"))
        except Exception:
            mesh_stats = None
    return {"checks": export_checks(text, stl, units, mesh_stats=mesh_stats)}


@router.post("/assets/{asset_id}/versions")
def save_version(asset_id: str, body: MaterialBody, request: Request):
    uid = user_id_from_request(request)
    aid = _parse_uuid(asset_id, "ASSET_NOT_FOUND", "That asset is not on this account.")
    db = request.app.state.db
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM assets WHERE id = %s", (aid,))
            asset = cur.fetchone()
    if not asset or not owns(asset, uid):
        raise APIError(404, "ASSET_NOT_FOUND", "That asset is not on this account.")
    glb = request.app.state.storage.get(output_key(aid, "model.glb"))
    if glb is None:
        raise APIError(409, "NOT_READY", "Generate a model before saving a material version.")
    version_id = str(uuid.uuid4())
    key = f"assets/{aid}/versions/{version_id}.glb"
    request.app.state.storage.put(key, glb)
    material = {"tint": body.tint, "roughness": body.roughness, "metalness": body.metalness}
    note = "Material factors are stored on the version. Geometry bytes are the worker GLB; the viewer applies tint, roughness, and metalness."
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO versions (id, asset_id, user_id, material, glb_key, note)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    version_id,
                    aid,
                    str(asset["user_id"]) if asset.get("user_id") else None,
                    Jsonb(material),
                    key,
                    note,
                ),
            )
        conn.commit()
    return {"version_id": version_id, "material": material}


@router.get("/versions/{version_id}")
def get_version(version_id: str, request: Request):
    uid = user_id_from_request(request)
    vid = _parse_uuid(version_id, "VERSION_NOT_FOUND", "That version does not exist.")
    with request.app.state.db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM versions WHERE id = %s", (vid,))
            doc = cur.fetchone()
    if not doc or not owns(doc, uid):
        raise APIError(404, "VERSION_NOT_FOUND", "That version does not exist.")
    data = request.app.state.storage.get(doc["glb_key"])
    if data is None:
        raise APIError(404, "OUTPUT_NOT_FOUND", "Version file is missing.")
    return Response(content=data, media_type="model/gltf-binary", headers={"X-Nexorra-Tint": doc["material"]["tint"]})
