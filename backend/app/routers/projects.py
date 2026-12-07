import uuid

from fastapi import APIRouter, File, Request, UploadFile
from pydantic import BaseModel, Field

from app.errors import APIError
from app.services.auth import owns, user_id_from_request

router = APIRouter()


class ProjectBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class LabelBody(BaseModel):
    label: str = Field(min_length=1, max_length=48)


def _png_or_jpg(data: bytes) -> bool:
    png = len(data) > 8 and data[:4] == b"\x89PNG"
    jpg = len(data) > 3 and data[:3] == b"\xff\xd8\xff"
    return png or jpg


def _size(data: bytes) -> tuple[int, int]:
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    if data[:2] == b"\xff\xd8":
        i = 2
        while i + 8 < len(data):
            if data[i] != 0xFF:
                break
            marker = data[i + 1]
            if marker in {0xC0, 0xC1, 0xC2}:
                h = int.from_bytes(data[i + 5 : i + 7], "big")
                w = int.from_bytes(data[i + 7 : i + 9], "big")
                return w, h
            length = int.from_bytes(data[i + 2 : i + 4], "big")
            i += 2 + length
    return 0, 0


def quality_for(data: bytes, width: int, height: int) -> dict:
    resolution = min(100, min(width, height) // 20)
    tips = []
    if min(width, height) < 1024:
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
        if len(data) > 10 * 1024 * 1024:
            raise APIError(400, "UPLOAD_SIZE", f"{upload.filename} is over 10 MB. Nothing was saved.")
        if not _png_or_jpg(data):
            raise APIError(400, "UPLOAD_TYPE", f"{upload.filename} is not a PNG or JPG. Nothing was saved.")
        width, height = _size(data)
        if width < 512 or height < 512:
            raise APIError(400, "UPLOAD_RES", f"{upload.filename} must be at least 512 px. Nothing was saved.")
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
