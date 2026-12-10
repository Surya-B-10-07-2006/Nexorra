import io
import uuid

from fastapi import APIRouter, File, Request, UploadFile
from fastapi.responses import Response
from PIL import Image, UnidentifiedImageError
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from app.errors import APIError
from app.services.auth import owns, user_id_from_request
from app.services.job_state import OUTPUT_FILES

router = APIRouter()


class ProjectBody(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class LabelBody(BaseModel):
    label: str = Field(min_length=1, max_length=48)


SUPPORTED_FORMATS = {"PNG", "JPEG", "WEBP"}
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MIN_SIDE_PX = 128
MAX_SIDE_PX = 8000


def _parse_uuid(value: str, code: str, message: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError):
        raise APIError(404, code, message) from None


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
    from PIL import ImageFilter, ImageStat

    short_side = min(width, height)
    resolution = min(100, int(short_side / 512 * 65)) if short_side < 512 else min(100, short_side // 20)

    blur = 50
    lighting = 50
    glare = 50
    framing = 50
    try:
        with Image.open(io.BytesIO(data)) as img:
            gray = img.convert("L")
            gray.thumbnail((256, 256))
            w, h = gray.size
            # Lighting: ideal mean luminance around 110-165
            mean_lum = ImageStat.Stat(gray).mean[0]
            lighting = max(10, min(100, int(round(100 - abs(mean_lum - 135) * 0.75))))
            # Blur: edge energy via FIND_EDGES std dev
            edges = gray.filter(ImageFilter.FIND_EDGES)
            edge_std = ImageStat.Stat(edges).stddev[0]
            blur = max(10, min(100, int(round(edge_std * 2.2))))
            # Glare: fraction of near-white pixels (>= 248)
            hist = gray.histogram()
            total_px = max(1, w * h)
            blown = sum(hist[248:]) / total_px
            glare = max(10, min(100, int(round(100 - blown * 350))))
            # Framing: center quarter contrast vs whole-image contrast
            cw, ch = max(4, w // 2), max(4, h // 2)
            cx0, cy0 = (w - cw) // 2, (h - ch) // 2
            center_std = ImageStat.Stat(gray.crop((cx0, cy0, cx0 + cw, cy0 + ch))).stddev[0]
            full_std = max(1.0, ImageStat.Stat(gray).stddev[0])
            framing = max(20, min(100, int(round(min(1.4, center_std / full_std) * 70))))
    except (UnidentifiedImageError, OSError, ValueError):
        pass

    total = int(round(resolution * 0.25 + blur * 0.25 + lighting * 0.2 + glare * 0.15 + framing * 0.15))
    tips = []
    if short_side < 512:
        tips.append(f"Low resolution: {width}×{height}, results may be less detailed")
    elif short_side < 1024:
        tips.append("A higher-resolution shot will help surface detail.")
    if blur < 40:
        tips.append("Image looks soft or out of focus; sharper edges improve reconstruction.")
    if glare < 60:
        tips.append("Strong highlights detected; diffuse lighting reduces texture washout.")
    if lighting < 45:
        tips.append("Uneven or dim exposure; even front lighting helps surface detail.")
    if not tips:
        tips.append("Sharpness, lighting, and resolution look usable.")
    return {
        "blur": blur,
        "lighting": lighting,
        "glare": glare,
        "resolution": resolution,
        "framing": framing,
        "total": total,
        "tips": tips,
        "bytes": len(data),
    }


def require_project(request: Request, project_id: str) -> dict:
    uid = user_id_from_request(request)
    pid = _parse_uuid(project_id, "PROJECT_NOT_FOUND", "That project is not on this account.")
    with request.app.state.db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM projects WHERE id = %s", (pid,))
            project = cur.fetchone()
    if not project or not owns(project, uid):
        raise APIError(404, "PROJECT_NOT_FOUND", "That project is not on this account.")
    return project


@router.post("/projects")
def create_project(body: ProjectBody, request: Request):
    uid = user_id_from_request(request)
    pid = str(uuid.uuid4())
    with request.app.state.db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO projects (id, user_id, name, asset_ids)
                VALUES (%s, %s, %s, %s)
                RETURNING id, name
                """,
                (pid, uid, body.name.strip(), Jsonb([])),
            )
            row = cur.fetchone()
        conn.commit()
    return {"id": str(row["id"]), "name": row["name"]}


@router.get("/projects")
def list_projects(request: Request):
    uid = user_id_from_request(request)
    with request.app.state.db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, name, asset_ids FROM projects WHERE user_id = %s ORDER BY created_at ASC",
                (uid,),
            )
            rows = cur.fetchall()
    return [{"id": str(row["id"]), "name": row["name"], "asset_ids": row.get("asset_ids") or []} for row in rows]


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

    with request.app.state.db.connection() as conn:
        with conn.cursor() as cur:
            for name, data, width, height in blobs:
                asset_id = str(uuid.uuid4())
                key = f"assets/{asset_id}/input"
                request.app.state.storage.put(key, data)
                scores = quality_for(data, width, height)
                cur.execute(
                    """
                    INSERT INTO assets (
                        id, project_id, user_id, name, status, source_filenames,
                        input_key, width, height, scores, label, label_locked
                    )
                    VALUES (%s, %s, %s, %s, 'uploaded', %s, %s, %s, %s, %s, 'object', false)
                    """,
                    (
                        asset_id,
                        str(project["id"]),
                        uid,
                        name,
                        Jsonb([name]),
                        key,
                        width,
                        height,
                        Jsonb(scores),
                    ),
                )
                saved.append({"id": asset_id, "name": name, "width": width, "height": height, "scores": scores})
            new_ids = [row["id"] for row in saved]
            cur.execute(
                """
                UPDATE projects
                SET asset_ids = COALESCE(asset_ids, '[]'::jsonb) || %s::jsonb
                WHERE id = %s
                """,
                (Jsonb(new_ids), str(project["id"])),
            )
        conn.commit()
    return {"assets": saved}


@router.get("/assets/{asset_id}/quality")
def quality(asset_id: str, request: Request):
    uid = user_id_from_request(request)
    aid = _parse_uuid(asset_id, "ASSET_NOT_FOUND", "That asset is not on this account.")
    with request.app.state.db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, user_id, scores FROM assets WHERE id = %s", (aid,))
            asset = cur.fetchone()
    if not asset or not owns(asset, uid):
        raise APIError(404, "ASSET_NOT_FOUND", "That asset is not on this account.")
    return {"asset_id": str(asset["id"]), "scores": asset.get("scores")}


@router.post("/assets/{asset_id}/label")
def set_label(asset_id: str, body: LabelBody, request: Request):
    uid = user_id_from_request(request)
    aid = _parse_uuid(asset_id, "ASSET_NOT_FOUND", "That asset is not on this account.")
    label = body.label.strip()
    with request.app.state.db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, user_id FROM assets WHERE id = %s", (aid,))
            asset = cur.fetchone()
            if not asset or not owns(asset, uid):
                raise APIError(404, "ASSET_NOT_FOUND", "That asset is not on this account.")
            cur.execute(
                "UPDATE assets SET label = %s, label_locked = true, updated_at = now() WHERE id = %s",
                (label, aid),
            )
        conn.commit()
    return {"asset_id": aid, "label": label, "label_locked": True}


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, request: Request):
    project = require_project(request, project_id)
    pid = str(project["id"])
    with request.app.state.db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, input_key FROM assets WHERE project_id = %s", (pid,))
            assets = cur.fetchall()
            cur.execute("DELETE FROM projects WHERE id = %s", (pid,))
        conn.commit()
    storage = request.app.state.storage
    for asset in assets:
        aid = str(asset["id"])
        if asset.get("input_key"):
            storage.delete(asset["input_key"])
        for filename in OUTPUT_FILES:
            storage.delete(f"assets/{aid}/outputs/{filename}")
    return Response(status_code=204)
