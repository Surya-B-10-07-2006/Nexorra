import io
import uuid

from fastapi import APIRouter, File, Request, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from app.errors import APIError
from app.services.auth import owns, user_id_from_request

router = APIRouter()


class ProjectBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class LabelBody(BaseModel):
    label: str = Field(min_length=1, max_length=48)


SUPPORTED_FORMATS = {"PNG", "JPEG", "WEBP"}
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MIN_SIDE_PX = 128
MAX_SIDE_PX = 8000


def _inspect_image(data: bytes) -> tuple[int, int] | None:
    try:
        with Image.open(io.BytesIO(data)) as img:
            if img.format not in SUPPORTED_FORMATS:
                return None
            img.load()
            return img.size
    except (UnidentifiedImageError, OSError, ValueError):
        return None


def quality_for(data: bytes, width: int, height: int) -> dict:
    short_side = min(width, height)
    resolution = min(100, int(short_side / 512 * 65)) if short_side < 512 else min(100, short_side // 20)
    tips = []
    if short_side < 512:
        tips.append(f"Low resolution: {width}×{height}, results may be less detailed")
    elif short_side < 1024:
        tips.append("A higher-resolution shot will help surface detail.")
    if not tips:
        tips.append("Bytes and size look usable. A second angle still helps unseen sides.")
    return {
        "blur": 70,
        "lighting": 70,
        "glare": 70,
        "resolution": resolution,
        "framing": 60,
        "total": int(resolution * 0.4 + 60),
        "tips": tips,
        "bytes": len(data),
    }


def require_project(request: Request, project_id: str) -> dict:
    uid = user_id_from_request(request)
    project = request.app.state.db.projects.find_one({"_id": project_id})
    if not project or not owns(project, uid):
        raise APIError(404, "PROJECT_NOT_FOUND", "That project is not on this account.")
    return project


@router.post("/projects")
def create_project(body: ProjectBody, request: Request):
    uid = user_id_from_request(request)
    doc = {"_id": uuid.uuid4().hex, "user_id": uid, "name": body.name.strip(), "asset_ids": []}
    request.app.state.db.projects.insert_one(doc)
    return {"id": doc["_id"], "name": doc["name"]}


@router.get("/projects")
def list_projects(request: Request):
    uid = user_id_from_request(request)
    rows = list(request.app.state.db.projects.find({"user_id": uid}))
    return [{"id": row["_id"], "name": row["name"], "asset_ids": row.get("asset_ids", [])} for row in rows]


@router.post("/projects/{project_id}/assets")
async def upload_assets(project_id: str, request: Request, files: list[UploadFile] = File(...)):
    project = require_project(request, project_id)
    uid = user_id_from_request(request)
    if not 1 <= len(files) <= 8:
        raise APIError(400, "UPLOAD_COUNT", "Upload between 1 and 8 photos. Nothing was saved.")
    saved = []
    blobs = []
    for upload in files:
        data = await upload.read()
        if len(data) > MAX_UPLOAD_BYTES:
            raise APIError(400, "UPLOAD_SIZE", f"{upload.filename} is over 25 MB. Nothing was saved.")
        dims = _inspect_image(data)
        if dims is None:
            raise APIError(400, "UPLOAD_TYPE", f"{upload.filename} is not a valid PNG, JPG, or WEBP image. Nothing was saved.")
        width, height = dims
        if min(width, height) < MIN_SIDE_PX or max(width, height) > MAX_SIDE_PX:
            raise APIError(
                400,
                "UPLOAD_RES",
                f"{upload.filename} is {width}×{height}. Shorter side must be at least 128 px and longer side at most 8000 px. Nothing was saved.",
            )
        blobs.append((upload.filename or "photo", data, width, height))
    for name, data, width, height in blobs:
        asset_id = uuid.uuid4().hex
        key = f"assets/{asset_id}/input"
        request.app.state.storage.put(key, data)
        scores = quality_for(data, width, height)
        doc = {
            "_id": asset_id,
            "project_id": project["_id"],
            "user_id": uid,
            "name": name,
            "input_key": key,
            "width": width,
            "height": height,
            "scores": scores,
            "label": "object",
            "label_locked": False,
        }
        request.app.state.db.assets.insert_one(doc)
        saved.append({"id": asset_id, "name": name, "width": width, "height": height, "scores": scores})
    request.app.state.db.projects.update_one(
        {"_id": project["_id"]},
        {"$push": {"asset_ids": {"$each": [row["id"] for row in saved]}}},
    )
    return {"assets": saved}


@router.get("/assets/{asset_id}/quality")
def quality(asset_id: str, request: Request):
    uid = user_id_from_request(request)
    asset = request.app.state.db.assets.find_one({"_id": asset_id})
    if not asset or not owns(asset, uid):
        raise APIError(404, "ASSET_NOT_FOUND", "That asset is not on this account.")
    return {"asset_id": asset_id, "scores": asset.get("scores")}


@router.post("/assets/{asset_id}/label")
def set_label(asset_id: str, body: LabelBody, request: Request):
    uid = user_id_from_request(request)
    asset = request.app.state.db.assets.find_one({"_id": asset_id})
    if not asset or not owns(asset, uid):
        raise APIError(404, "ASSET_NOT_FOUND", "That asset is not on this account.")
    request.app.state.db.assets.update_one(
        {"_id": asset_id},
        {"$set": {"label": body.label.strip(), "label_locked": True}},
    )
    return {"asset_id": asset_id, "label": body.label.strip(), "label_locked": True}
