"""Kaggle Notebooks GPU worker. Claims Postgres jobs and runs rembg → OpenCLIP → ImageTo3DProvider → confidence → upload.

The API process never imports these models. Model backends are loaded lazily via providers.get_provider().
"""

from __future__ import annotations

import io
import logging
import os
import struct
import tempfile
import threading
import time
import traceback
import urllib.request
from pathlib import Path

from psycopg.types.json import Jsonb

from app.db import create_pool, select_database_url
from app.services.job_queue import claim_job, complete_job, fail_job, heartbeat, recover_stale
from app.services.job_state import STAGE_PERCENT, OUTPUT_FILES

logger = logging.getLogger("nexorra.worker")
if not logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(_handler)
    logger.setLevel(logging.INFO)

HEARTBEAT_SECONDS = 30
BG_COLOR_WHITE = (255, 255, 255)


def _parse_bg_color(raw: str | None) -> tuple[int, int, int]:
    if not raw:
        return (127, 127, 127)
    val = raw.strip().lower()
    if val == "white":
        return BG_COLOR_WHITE
    parts = [p.strip() for p in val.split(",")]
    if len(parts) == 3:
        try:
            rgb = tuple(max(0, min(255, int(p))) for p in parts)
            return (rgb[0], rgb[1], rgb[2])
        except ValueError:
            pass
    return (127, 127, 127)


BG_COLOR: tuple[int, int, int] = _parse_bg_color(os.environ.get("BG_COLOR"))


def checkpoint_root(job_id) -> Path:
    base = os.environ.get("NEXORRA_CHECKPOINT_DIR", "")
    if not base and os.path.isdir("/content/drive/MyDrive"):
        base = "/content/drive/MyDrive/nexorra-checkpoints"
    if not base:
        return Path(tempfile.gettempdir()) / "nexorra-checkpoints" / str(job_id)
    return Path(base) / str(job_id)


def _load_checkpoint(folder: Path, name: str) -> bytes | None:
    path = folder / name
    if path.is_file() and path.stat().st_size > 0:
        return path.read_bytes()
    return None


def _save_checkpoint(folder: Path, name: str, data: bytes) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)


def _oom(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return "out of memory" in text or "cuda" in text and "memory" in text


def _empty_cache():
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        return


def _background_edge_density(rgb_img, alpha_img) -> float:
    """Mean edge intensity (0..255) over background pixels (alpha <= 128)."""
    from PIL import ImageFilter

    edges = rgb_img.convert("L").filter(ImageFilter.FIND_EDGES)
    edge_hist_total = 0.0
    bg_count = 0
    for e_val, a_val in zip(edges.getdata(), alpha_img.getdata()):
        if a_val <= 128:
            edge_hist_total += e_val
            bg_count += 1
    if bg_count == 0:
        return 0.0
    return edge_hist_total / bg_count


def warn_preprocessing(
    image: bytes,
    meta: dict,
    job_id: str | None = None,
    check_clip: bool = False,
) -> list[str]:
    """Emit non-blocking warnings to the job log for poor foreground coverage or busy person scenes."""
    warnings: list[str] = []
    prefix = f"Job {job_id}: " if job_id else ""

    fg_ratio = meta.get("foreground_ratio")
    if fg_ratio is not None and (fg_ratio < 0.15 or fg_ratio > 0.85):
        msg = (
            f"{prefix}foreground covers {fg_ratio * 100:.1f}% of the image "
            "(recommended 15%-85%); subject separation may be poor."
        )
        logger.warning(msg)
        warnings.append(msg)

    busy_person = False
    if check_clip:
        try:
            import open_clip
            import torch
            from PIL import Image

            model, _, preprocess = open_clip.create_model_and_transforms("ViT-B-32", pretrained="openai")
            tokenizer = open_clip.get_tokenizer("ViT-B-32")
            prompts = [
                "a person in a busy scene",
                "a single object on a plain background",
            ]
            image_t = preprocess(Image.open(io.BytesIO(image)).convert("RGB")).unsqueeze(0)
            tokens = tokenizer(prompts)
            with torch.no_grad():
                image_f = model.encode_image(image_t)
                text_f = model.encode_text(tokens)
                image_f /= image_f.norm(dim=-1, keepdim=True)
                text_f /= text_f.norm(dim=-1, keepdim=True)
                probs = (100.0 * image_f @ text_f.T).softmax(dim=-1)[0]
            if float(probs[0]) >= 0.6:
                busy_person = True
        except Exception:
            busy_person = False

    bg_edge = meta.get("bg_edge_density", 0.0)
    if busy_person or bg_edge >= 28.0:
        msg = (
            f"{prefix}image looks like a person in a busy scene "
            f"(bg_edge_density={bg_edge:.1f}); 3D reconstruction works best on a single isolated object with a plain background."
        )
        logger.warning(msg)
        warnings.append(msg)
    elif bg_edge >= 15.0:
        msg = (
            f"{prefix}background has speckled noise or artifacts "
            f"(bg_edge_density={bg_edge:.1f}); use a cleaner plain background for sharper textures."
        )
        logger.warning(msg)
        warnings.append(msg)

    meta["warnings"] = warnings
    return warnings


_REMBG_SESSION = None
_CLIP_CACHE = None


def _get_rembg_session():
    global _REMBG_SESSION
    if _REMBG_SESSION is not None:
        return _REMBG_SESSION
    import rembg

    new_session = getattr(rembg, "new_session", None)
    if callable(new_session):
        _REMBG_SESSION = new_session("u2net")
    return _REMBG_SESSION


def _get_clip():
    global _CLIP_CACHE
    if _CLIP_CACHE is not None:
        return _CLIP_CACHE
    import open_clip

    model, _, preprocess = open_clip.create_model_and_transforms("ViT-B-32", pretrained="openai")
    tokenizer = open_clip.get_tokenizer("ViT-B-32")
    _CLIP_CACHE = (model, preprocess, tokenizer)
    return _CLIP_CACHE


# Category-aware preprocessing table: (foreground_ratio, padding_mode)
# Products use 0.85 with square padding; figurines/characters use 0.90 with a tighter crop.
CATEGORY_PREPROCESS_TABLE: dict[str, tuple[float, str]] = {
    "person": (0.90, "tight"),
    "character": (0.90, "tight"),
    "sculpture": (0.90, "tight"),
    "figurine": (0.90, "tight"),
    "animal": (0.90, "tight"),
}
DEFAULT_CATEGORY_PREPROCESS: tuple[float, str] = (0.85, "square")


def preprocess_params_for_label(label: str | None) -> tuple[float, str]:
    """Return (foreground_ratio, padding_mode) for an OpenCLIP category label."""
    key = (label or "").strip().lower()
    return CATEGORY_PREPROCESS_TABLE.get(key, DEFAULT_CATEGORY_PREPROCESS)


def preprocess_image(
    image: bytes,
    remove_bg: bool = True,
    target_size: int = 512,
    debug_dir: Path | None = None,
    bg_color: tuple[int, int, int] = BG_COLOR,
    foreground_ratio: float = 0.85,
    padding_mode: str = "square",
) -> tuple[bytes, dict]:
    """EXIF-orient, upscale <512px with Lanczos, threshold alpha 128, keep largest CC, 85% fg on mid-grey."""
    from PIL import Image, ImageFilter, ImageOps

    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)

    with Image.open(io.BytesIO(image)) as raw:
        raw = ImageOps.exif_transpose(raw)
        orig_w, orig_h = raw.size
        # Upscale inputs under target_size (512 px) with Lanczos before segmentation
        if min(orig_w, orig_h) < target_size:
            scale = target_size / max(1, min(orig_w, orig_h))
            raw = raw.resize(
                (max(target_size, int(round(orig_w * scale))), max(target_size, int(round(orig_h * scale)))),
                resample=resample,
            )
        has_meaningful_alpha = False
        if raw.mode in ("RGBA", "LA") or "transparency" in raw.info:
            rgba_candidate = raw.convert("RGBA")
            alpha_cand = rgba_candidate.getchannel("A")
            lo, hi = alpha_cand.getextrema()
            if lo < 245 and hi > 16:
                fg_frac = sum(alpha_cand.histogram()[129:]) / max(1, alpha_cand.width * alpha_cand.height)
                if 0.05 <= fg_frac <= 0.95:
                    has_meaningful_alpha = True
        rgb = raw.convert("RGB")

    fg_ratio: float | None = None
    bg_edge_density: float = 0.0

    if remove_bg:
        if has_meaningful_alpha:
            rgba = rgba_candidate
        else:
            from rembg import remove

            buf = io.BytesIO()
            rgb.save(buf, format="PNG")
            session = _get_rembg_session()
            cut_bytes = remove(buf.getvalue(), session=session) if session is not None else remove(buf.getvalue())
            with Image.open(io.BytesIO(cut_bytes)) as cut:
                rgba = cut.convert("RGBA")

        # Alpha threshold 128 + despeckle + keep only the largest connected component
        alpha = rgba.getchannel("A").filter(ImageFilter.MedianFilter(size=3))
        alpha = alpha.point(lambda p: 255 if p >= 128 else 0)
        try:
            import numpy as np
            from scipy.ndimage import label as _cc_label

            alpha_np = np.asarray(alpha, dtype=np.uint8)
            labeled, num_features = _cc_label(alpha_np >= 128)
            if num_features > 1:
                counts = np.bincount(labeled.ravel())
                counts[0] = 0
                largest_id = int(counts.argmax())
                alpha_np = np.where(labeled == largest_id, 255, 0).astype(np.uint8)
                alpha = Image.fromarray(alpha_np, mode="L")
        except ImportError:
            pass
        rgba.putalpha(alpha)
        if debug_dir is not None:
            debug_dir.mkdir(parents=True, exist_ok=True)
            alpha.save(debug_dir / "rembg_alpha_mask.png", format="PNG")
        total_pixels = max(1, alpha.width * alpha.height)
        fg_pixels = sum(alpha.histogram()[129:])
        fg_ratio = round(fg_pixels / total_pixels, 4)
        bg_edge_density = round(_background_edge_density(rgb, alpha), 2)
        bbox = alpha.getbbox()
        if bbox:
            rgba = rgba.crop(bbox)

        if padding_mode == "square":
            # Pad cropped RGBA symmetrically to a square before scaling (products: 0.85)
            sq_side = max(1, max(rgba.width, rgba.height))
            sq_rgba = Image.new("RGBA", (sq_side, sq_side), (*bg_color, 0))
            sq_rgba.paste(rgba, ((sq_side - rgba.width) // 2, (sq_side - rgba.height) // 2))
            rgba = sq_rgba

        # Place foreground at foreground_ratio (0.85 products / 0.90 figurines & characters) of the 512 frame on mid-grey
        fg_target = max(1, int(round(target_size * foreground_ratio)))
        fg_max = max(1, max(rgba.width, rgba.height))
        fg_scale = fg_target / fg_max
        fg_w = max(1, min(target_size, int(round(rgba.width * fg_scale))))
        fg_h = max(1, min(target_size, int(round(rgba.height * fg_scale))))
        fg_resized = rgba.resize((fg_w, fg_h), resample=resample)

        ox = (target_size - fg_w) // 2
        oy = (target_size - fg_h) // 2
        resized = Image.new("RGB", (target_size, target_size), bg_color)
        resized.paste(fg_resized.convert("RGB"), (ox, oy), mask=fg_resized.getchannel("A"))

        if debug_dir is not None:
            aligned_mask = Image.new("L", (target_size, target_size), 0)
            aligned_mask.paste(fg_resized.getchannel("A"), (ox, oy))
            aligned_mask.save(debug_dir / "cleaned_fg_mask.png", format="PNG")
    else:
        side = max(rgb.width, rgb.height)
        square = Image.new("RGB", (side, side), bg_color)
        square.paste(rgb, ((side - rgb.width) // 2, (side - rgb.height) // 2))
        resized = square.resize((target_size, target_size), resample=resample)

    out = io.BytesIO()
    resized.save(out, format="PNG")
    out_bytes = out.getvalue()
    if debug_dir is not None:
        debug_dir.mkdir(parents=True, exist_ok=True)
        (debug_dir / "input_after_bg.png").write_bytes(out_bytes)
    meta: dict = {
        "original_size": [orig_w, orig_h],
        "model_input_size": [target_size, target_size],
        "foreground_ratio_target": foreground_ratio,
        "padding_mode": padding_mode,
    }
    if fg_ratio is not None:
        meta["foreground_ratio"] = fg_ratio
        meta["bg_edge_density"] = bg_edge_density
    return out_bytes, meta


def stage_removing_background(image: bytes, work: Path) -> bytes:
    cut, _ = preprocess_image(image, remove_bg=True)
    (work / "mask.png").write_bytes(cut)
    return cut


def stage_recognizing(image: bytes) -> tuple[str, float]:
    import torch
    from PIL import Image

    model, preprocess, tokenizer = _get_clip()
    labels = [
        "person",
        "character",
        "animal",
        "vehicle",
        "chair",
        "furniture",
        "electronics",
        "mug",
        "shoe",
        "bottle",
        "building",
        "sculpture",
        "object",
    ]
    image_t = preprocess(Image.open(io.BytesIO(image)).convert("RGB")).unsqueeze(0)
    tokens = tokenizer(labels)
    with torch.no_grad():
        image_f = model.encode_image(image_t)
        text_f = model.encode_text(tokens)
        image_f /= image_f.norm(dim=-1, keepdim=True)
        text_f /= text_f.norm(dim=-1, keepdim=True)
        probs = (100.0 * image_f @ text_f.T).softmax(dim=-1)[0]
    index = int(probs.argmax())
    return labels[index], float(probs[index])


def _get_provider(name: str | None = None):
    try:
        from providers import get_provider
    except ImportError:
        from worker.providers import get_provider
    return get_provider(name)


def stage_generating(image: bytes, work: Path, provider=None) -> tuple[bytes, bytes, bytes]:
    active = provider or _get_provider()
    result = active.generate(image, work, bg_color=BG_COLOR)
    return result.glb_bytes, result.obj_bytes, result.stl_bytes


def stage_quality_report(
    glb: bytes,
    image: bytes | None,
    category: str = "object",
) -> bytes:
    """Run evaluate_reconstruction and return JSON bytes."""
    import json

    try:
        from evaluation.quality_benchmark import evaluate_reconstruction
    except ImportError:
        from worker.evaluation.quality_benchmark import evaluate_reconstruction

    report = evaluate_reconstruction(glb, input_image_bytes=image, category=category)
    return json.dumps(report, indent=2).encode("utf-8")


def _extract_glb_positions_and_normals(glb: bytes) -> tuple[list[tuple[float, float, float]], list[tuple[float, float, float]]]:
    """Extract vertex positions and normals from a GLB using trimesh or pure-Python glTF parsing."""
    try:
        import numpy as np
        import trimesh

        loaded = trimesh.load(io.BytesIO(glb), file_type="glb")
        meshes = (
            [g for g in loaded.geometry.values() if hasattr(g, "vertices")]
            if hasattr(loaded, "geometry") and isinstance(loaded.geometry, dict)
            else ([loaded] if hasattr(loaded, "vertices") else [])
        )
        pos_list: list[tuple[float, float, float]] = []
        nrm_list: list[tuple[float, float, float]] = []
        for m in meshes:
            verts = np.asarray(m.vertices, dtype=np.float32)
            norms = np.asarray(m.vertex_normals, dtype=np.float32) if len(m.vertices) > 0 else np.zeros_like(verts)
            pos_list.extend(tuple(map(float, p)) for p in verts)
            nrm_list.extend(tuple(map(float, n)) for n in norms)
        if pos_list:
            return pos_list, nrm_list
    except Exception:
        pass

    # Pure-Python glTF 2.0 binary fallback (works without trimesh in CI)
    try:
        import json

        if len(glb) < 20 or glb[:4] != b"glTF":
            return [], []
        json_len, json_type = struct.unpack_from("<II", glb, 12)
        if json_type != 0x4E4F534A:
            return [], []
        gltf = json.loads(glb[20 : 20 + json_len].decode("utf-8"))
        bin_offset = 20 + json_len
        if bin_offset + 8 > len(glb):
            return [], []
        bin_len, bin_type = struct.unpack_from("<II", glb, bin_offset)
        if bin_type != 0x004E4942:
            return [], []
        bin_chunk = glb[bin_offset + 8 : bin_offset + 8 + bin_len]
        accessors = gltf.get("accessors") or []
        views = gltf.get("bufferViews") or []

        def _read_vec3(acc_idx: int) -> list[tuple[float, float, float]]:
            acc = accessors[acc_idx]
            bv = views[acc["bufferView"]]
            offset = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
            stride = int(bv.get("byteStride") or 12)
            count = int(acc["count"])
            return [struct.unpack_from("<3f", bin_chunk, offset + i * stride) for i in range(count)]

        def _read_indices(acc_idx: int) -> list[int]:
            acc = accessors[acc_idx]
            bv = views[acc["bufferView"]]
            offset = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
            ctype = int(acc["componentType"])
            fmt, size = ("<H", 2) if ctype == 5123 else ("<I", 4)
            count = int(acc["count"])
            return [struct.unpack_from(fmt, bin_chunk, offset + i * size)[0] for i in range(count)]

        positions: list[tuple[float, float, float]] = []
        normals: list[tuple[float, float, float]] = []
        for mesh in gltf.get("meshes") or []:
            for prim in mesh.get("primitives") or []:
                attrs = prim.get("attributes") or {}
                if "POSITION" not in attrs:
                    continue
                p_verts = _read_vec3(int(attrs["POSITION"]))
                if "NORMAL" in attrs:
                    p_norms = _read_vec3(int(attrs["NORMAL"]))
                else:
                    # Compute smooth vertex normals from triangle faces
                    accum = [[0.0, 0.0, 0.0] for _ in p_verts]
                    if "indices" in prim:
                        idxs = _read_indices(int(prim["indices"]))
                    else:
                        idxs = list(range(len(p_verts)))
                    for i in range(0, len(idxs) - 2, 3):
                        i0, i1, i2 = idxs[i], idxs[i + 1], idxs[i + 2]
                        ax, ay, az = p_verts[i0]
                        bx, by, bz = p_verts[i1]
                        cx, cy, cz = p_verts[i2]
                        ux, uy, uz = bx - ax, by - ay, bz - az
                        vx, vy, vz = cx - ax, cy - ay, cz - az
                        nx = uy * vz - uz * vy
                        ny = uz * vx - ux * vz
                        nz = ux * vy - uy * vx
                        for idx in (i0, i1, i2):
                            accum[idx][0] += nx
                            accum[idx][1] += ny
                            accum[idx][2] += nz
                    p_norms = []
                    for nx, ny, nz in accum:
                        mag = (nx * nx + ny * ny + nz * nz) ** 0.5
                        p_norms.append((nx / mag, ny / mag, nz / mag) if mag > 1e-8 else (0.0, 0.0, 0.0))
                positions.extend(p_verts)
                normals.extend(p_norms)
        return positions, normals
    except Exception:
        return [], []


def stage_confidence(
    glb: bytes,
    cleaned_fg_mask: bytes | None = None,
    obj: bytes | None = None,
) -> bytes:
    """Compute per-vertex confidence (1.0 = seen, 0.0 = inferred) from camera-facing normals & foreground mask."""
    positions, normals = _extract_glb_positions_and_normals(glb)
    if not positions:
        count = max(1, vertex_count_from_glb(glb, obj))
        values = [0.0] * count
        return struct.pack(f"<{len(values)}f", *values)

    mask_img = None
    if cleaned_fg_mask:
        try:
            from PIL import Image

            with Image.open(io.BytesIO(cleaned_fg_mask)) as m:
                mask_img = m.convert("L")
        except Exception:
            mask_img = None

    xs = [p[0] for p in positions]
    ys = [p[1] for p in positions]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span = max(1e-6, max(max_x - min_x, max_y - min_y))
    cx = 0.5 * (min_x + max_x)
    cy = 0.5 * (min_y + max_y)

    values: list[float] = []
    for (x, y, _z), (_nx, _ny, nz) in zip(positions, normals):
        faces_camera = nz > 0.05
        in_fg = True
        if mask_img is not None:
            u = max(0.0, min(1.0, (x - cx) / span + 0.5))
            v = max(0.0, min(1.0, 0.5 - (y - cy) / span))
            px = min(mask_img.width - 1, max(0, int(round(u * (mask_img.width - 1)))))
            py = min(mask_img.height - 1, max(0, int(round(v * (mask_img.height - 1)))))
            in_fg = mask_img.getpixel((px, py)) >= 128
        values.append(1.0 if (faces_camera and in_fg) else 0.0)
    return struct.pack(f"<{len(values)}f", *values)


def vertex_count_from_obj(obj: bytes) -> int:
    return sum(1 for line in obj.splitlines() if line.startswith(b"v "))


def vertex_count_from_glb(glb: bytes, obj: bytes | None = None) -> int:
    try:
        import trimesh

        loaded = trimesh.load(io.BytesIO(glb), file_type="glb")
        if hasattr(loaded, "geometry") and isinstance(loaded.geometry, dict):
            count = sum(len(g.vertices) for g in loaded.geometry.values() if hasattr(g, "vertices"))
            if count > 0:
                return count
        if hasattr(loaded, "vertices"):
            return len(loaded.vertices)
    except Exception:
        pass
    if obj:
        return vertex_count_from_obj(obj)
    return 0


def _minimal_mock_glb() -> bytes:
    """Build a minimal valid glTF 2.0 binary (GLB) containing one triangle."""
    import json

    positions = struct.pack("<9f", 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)  # 36 bytes
    indices = struct.pack("<3H", 0, 1, 2)  # 6 bytes
    bin_data = positions + indices
    bin_pad = (-len(bin_data)) % 4
    bin_chunk_data = bin_data + (b"\x00" * bin_pad)

    gltf = {
        "asset": {"version": "2.0"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "buffers": [{"byteLength": len(bin_data)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(positions), "target": 34962},
            {"buffer": 0, "byteOffset": len(positions), "byteLength": len(indices), "target": 34963},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 3,
                "type": "VEC3",
                "min": [0.0, 0.0, 0.0],
                "max": [1.0, 1.0, 0.0],
            },
            {
                "bufferView": 1,
                "componentType": 5123,
                "count": 3,
                "type": "SCALAR",
            },
        ],
    }
    json_raw = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_pad = (-len(json_raw)) % 4
    json_chunk_data = json_raw + (b" " * json_pad)

    total_len = 12 + 8 + len(json_chunk_data) + 8 + len(bin_chunk_data)
    header = struct.pack("<4sII", b"glTF", 2, total_len)
    json_header = struct.pack("<II", len(json_chunk_data), 0x4E4F534A)
    bin_header = struct.pack("<II", len(bin_chunk_data), 0x004E4942)
    return header + json_header + json_chunk_data + bin_header + bin_chunk_data


def compute_match_score(
    glb_bytes: bytes,
    cleaned_mask_bytes: bytes | None,
    cleaned_rgb_bytes: bytes,
) -> dict[str, float]:
    """Compare front-view mesh silhouette (IoU) and mean vertex color against the cleaned input.

    Note on TripoSR camera convention: TripoSR's canonical mesh coordinates depend on the
    azimuth/elevation of its default conditioning camera (default_cond_c2w), so an exact
    perspective match without the renderer's own view matrices is approximate. We project the
    normalized bounding-centered mesh onto a 128x128 orthographic front view (X-Y) for
    deterministic silhouette IoU comparison, and compare mean COLOR_0 vertex RGB against the
    cleaned input foreground RGB.
    """
    import json
    from PIL import Image

    if len(glb_bytes) < 20 or glb_bytes[:4] != b"glTF":
        return {"silhouette_iou": 0.0, "color_similarity": 0.0, "overall": 0.0}

    json_len, json_type = struct.unpack_from("<II", glb_bytes, 12)
    if json_type != 0x4E4F534A:
        return {"silhouette_iou": 0.0, "color_similarity": 0.0, "overall": 0.0}
    gltf = json.loads(glb_bytes[20 : 20 + json_len].decode("utf-8"))
    bin_offset = 20 + json_len
    if bin_offset + 8 > len(glb_bytes):
        return {"silhouette_iou": 0.0, "color_similarity": 0.0, "overall": 0.0}
    bin_len, bin_type = struct.unpack_from("<II", glb_bytes, bin_offset)
    if bin_type != 0x004E4942:
        return {"silhouette_iou": 0.0, "color_similarity": 0.0, "overall": 0.0}
    bin_data = glb_bytes[bin_offset + 8 : bin_offset + 8 + bin_len]

    accessors = gltf.get("accessors") or []
    buffer_views = gltf.get("bufferViews") or []
    meshes = gltf.get("meshes") or []
    if not meshes or not meshes[0].get("primitives"):
        return {"silhouette_iou": 0.0, "color_similarity": 0.0, "overall": 0.0}

    attrs = meshes[0]["primitives"][0].get("attributes") or {}

    def _read_vec3(acc_idx: int) -> list[tuple[float, float, float]]:
        acc = accessors[acc_idx]
        bv = buffer_views[acc["bufferView"]]
        offset = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
        count = int(acc.get("count", 0))
        stride = int(bv.get("byteStride") or 12)
        ctype = int(acc.get("componentType", 5126))
        pts: list[tuple[float, float, float]] = []
        for i in range(count):
            pos = offset + i * stride
            if ctype == 5126 and pos + 12 <= len(bin_data):
                pts.append(struct.unpack_from("<3f", bin_data, pos))
            elif ctype == 5121 and pos + 3 <= len(bin_data):
                r, g, b = struct.unpack_from("<3B", bin_data, pos)
                pts.append((r / 255.0, g / 255.0, b / 255.0))
            elif ctype == 5123 and pos + 6 <= len(bin_data):
                r, g, b = struct.unpack_from("<3H", bin_data, pos)
                pts.append((r / 65535.0, g / 65535.0, b / 65535.0))
        return pts

    verts = _read_vec3(attrs["POSITION"]) if "POSITION" in attrs else []
    colors = _read_vec3(attrs["COLOR_0"]) if "COLOR_0" in attrs else []

    grid = 128
    mesh_sil: set[tuple[int, int]] = set()
    if verts:
        xs = [v[0] for v in verts]
        ys = [v[1] for v in verts]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        span = max(max_x - min_x, max_y - min_y, 1e-6)
        cx = (min_x + max_x) * 0.5
        cy = (min_y + max_y) * 0.5
        target_span = grid * 0.85
        for vx, vy, _vz in verts:
            gx = int(round((vx - cx) / span * target_span + grid * 0.5))
            gy = int(round((-(vy - cy)) / span * target_span + grid * 0.5))
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    px, py = gx + dx, gy + dy
                    if 0 <= px < grid and 0 <= py < grid:
                        mesh_sil.add((px, py))

    input_sil: set[tuple[int, int]] = set()
    fg_rgb_pixels: list[tuple[int, int, int]] = []
    try:
        with Image.open(io.BytesIO(cleaned_rgb_bytes)) as rgb_im:
            rgb_small = rgb_im.convert("RGB").resize((grid, grid))
            rgb_data = list(rgb_small.getdata())
    except Exception:
        return {"silhouette_iou": 0.0, "color_similarity": 0.0, "overall": 0.0}
    if cleaned_mask_bytes:
        with Image.open(io.BytesIO(cleaned_mask_bytes)) as mask_im:
            mask_small = mask_im.convert("L").resize((grid, grid))
            mask_data = list(mask_small.getdata())
        for idx, mval in enumerate(mask_data):
            if mval >= 128:
                input_sil.add((idx % grid, idx // grid))
                fg_rgb_pixels.append(rgb_data[idx])
    else:
        for idx, px in enumerate(rgb_data):
            if max(abs(px[0] - 127), abs(px[1] - 127), abs(px[2] - 127)) > 8:
                input_sil.add((idx % grid, idx // grid))
                fg_rgb_pixels.append(px)

    if mesh_sil and input_sil:
        inter = len(mesh_sil & input_sil)
        union = len(mesh_sil | input_sil)
        iou = round(inter / max(1, union), 4)
    else:
        iou = 0.0

    if colors and fg_rgb_pixels:
        n_in = len(fg_rgb_pixels)
        in_mean = (
            sum(p[0] for p in fg_rgb_pixels) / n_in / 255.0,
            sum(p[1] for p in fg_rgb_pixels) / n_in / 255.0,
            sum(p[2] for p in fg_rgb_pixels) / n_in / 255.0,
        )
        n_mc = len(colors)
        mesh_mean = (
            sum(c[0] for c in colors) / n_mc,
            sum(c[1] for c in colors) / n_mc,
            sum(c[2] for c in colors) / n_mc,
        )
        diff = sum(abs(a - b) for a, b in zip(in_mean, mesh_mean)) / 3.0
        color_sim = round(max(0.0, 1.0 - diff), 4)
    else:
        color_sim = 0.0

    overall = round(0.6 * iou + 0.4 * color_sim, 4)
    return {
        "silhouette_iou": iou,
        "color_similarity": color_sim,
        "overall": overall,
    }


def _require_mock_allowed() -> None:
    if os.environ.get("NEXORRA_ALLOW_MOCK") != "1":
        raise RuntimeError(
            "Mock pipeline is disabled in production. Set NEXORRA_ALLOW_MOCK=1 for tests/CI only."
        )


def run_job(db, job: dict, image: bytes, upload, work: Path, pipeline: str = "gpu") -> None:
    if pipeline == "mock":
        _require_mock_allowed()
    import time

    job_id = str(job["id"])
    asset_id = str(job["asset_id"])
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM assets WHERE id = %s", (asset_id,))
            asset = cur.fetchone() or {}
    work.mkdir(parents=True, exist_ok=True)
    ckpt = checkpoint_root(job_id)
    times: dict[str, float] = {}

    def beat(stage: str):
        heartbeat(db, job_id, stage, STAGE_PERCENT[stage], job.get("worker_id"))

    def timed(stage: str):
        start = time.perf_counter()
        beat(stage)
        return start

    def finish(stage: str, start: float):
        times[stage] = round(time.perf_counter() - start, 3)
        with db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE jobs
                    SET stage_times = COALESCE(stage_times, '{}'::jsonb) || %s::jsonb,
                        updated_at = now()
                    WHERE id = %s
                    """,
                    (Jsonb({stage: times[stage]}), job_id),
                )
            conn.commit()

    def _save_input_dims(meta: dict):
        orig = meta.get("original_size") or []
        if len(orig) == 2:
            with db.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE jobs SET input_width = %s, input_height = %s, updated_at = now() WHERE id = %s",
                        (int(orig[0]), int(orig[1]), job_id),
                    )
                conn.commit()

    try:
        resolved_label: tuple[str, float] | None = None
        if pipeline == "gpu":
            if asset.get("label_locked") and asset.get("label"):
                resolved_label = (str(asset["label"]), float(asset.get("label_confidence") or 1.0))
            else:
                try:
                    resolved_label = stage_recognizing(image)
                except Exception as clip_exc:
                    logger.warning("Pre-segmentation OpenCLIP classification skipped: %s", clip_exc)
        active_label = resolved_label[0] if resolved_label else (asset.get("label") or "object")
        cat_fg_ratio, cat_pad_mode = preprocess_params_for_label(active_label)

        start = timed("removing_background")
        mask = _load_checkpoint(ckpt, "mask.png")
        if mask is None:
            if pipeline == "gpu":
                mask, meta = preprocess_image(
                    image,
                    remove_bg=True,
                    debug_dir=work,
                    foreground_ratio=cat_fg_ratio,
                    padding_mode=cat_pad_mode,
                )
                warn_preprocessing(image, meta, job_id=job_id, check_clip=True)
                _save_input_dims(meta)
            else:
                try:
                    mask, meta = preprocess_image(image, remove_bg=False)
                    warn_preprocessing(image, meta, job_id=job_id, check_clip=False)
                    _save_input_dims(meta)
                except Exception:
                    mask = image
            _save_checkpoint(ckpt, "mask.png", mask)
        upload("mask.png", mask)
        finish("removing_background", start)

        start = timed("recognizing")
        if not asset.get("label_locked") and not _load_checkpoint(ckpt, "label.txt"):
            if resolved_label is not None:
                label, score = resolved_label
            elif pipeline == "gpu":
                label, score = stage_recognizing(image)
            else:
                label, score = asset.get("label") or "object", 0.5
            with db.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE assets SET label = %s, label_confidence = %s, updated_at = now() WHERE id = %s",
                        (label, float(score), asset_id),
                    )
                conn.commit()
            _save_checkpoint(ckpt, "label.txt", f"{label}\n{score}".encode())
        finish("recognizing", start)

        start = timed("generating")
        glb = _load_checkpoint(ckpt, "model.glb")
        obj = _load_checkpoint(ckpt, "model.obj")
        stl = _load_checkpoint(ckpt, "model.stl")
        glb_med = _load_checkpoint(ckpt, "model_med.glb")
        glb_low = _load_checkpoint(ckpt, "model_low.glb")
        match_score: dict[str, float] | None = None
        if not (glb and obj and stl):
            if pipeline == "gpu":
                best_of = max(1, int(os.environ.get("BEST_OF", "1")))
                if best_of > 1:
                    ratios = [0.80, 0.85, 0.90]
                    candidates: list[tuple[float, dict[str, float], bytes, bytes, bytes, bytes, bytes | None, bytes | None]] = []
                    for idx in range(best_of):
                        ratio = ratios[idx % len(ratios)]
                        cand_dir = work / f"cand_{idx}"
                        cand_mask, _ = preprocess_image(
                            image,
                            remove_bg=True,
                            debug_dir=cand_dir,
                            foreground_ratio=ratio,
                            padding_mode=cat_pad_mode,
                        )
                        c_glb, c_obj, c_stl = stage_generating(cand_mask, cand_dir)
                        c_med = (cand_dir / "model_med.glb").read_bytes() if (cand_dir / "model_med.glb").is_file() else None
                        c_low = (cand_dir / "model_low.glb").read_bytes() if (cand_dir / "model_low.glb").is_file() else None
                        cleaned_fg = (
                            (cand_dir / "cleaned_fg_mask.png").read_bytes()
                            if (cand_dir / "cleaned_fg_mask.png").is_file()
                            else None
                        )
                        c_score = compute_match_score(c_glb, cleaned_fg, cand_mask)
                        logger.info("Job %s BEST_OF[%d] ratio=%.2f score=%s", job_id, idx, ratio, c_score)
                        candidates.append((c_score["overall"], c_score, cand_mask, c_glb, c_obj, c_stl, c_med, c_low))
                    candidates.sort(key=lambda item: item[0], reverse=True)
                    _, match_score, mask, glb, obj, stl, glb_med, glb_low = candidates[0]
                    _save_checkpoint(ckpt, "mask.png", mask)
                    upload("mask.png", mask)
                else:
                    glb, obj, stl = stage_generating(mask, work)
                    glb_med = (work / "model_med.glb").read_bytes() if (work / "model_med.glb").is_file() else None
                    glb_low = (work / "model_low.glb").read_bytes() if (work / "model_low.glb").is_file() else None
                    cleaned_fg = (
                        (work / "cleaned_fg_mask.png").read_bytes()
                        if (work / "cleaned_fg_mask.png").is_file()
                        else None
                    )
                    match_score = compute_match_score(glb, cleaned_fg, mask)
            else:
                glb = _minimal_mock_glb()
                obj = b"o nexorra\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
                stl = b"solid nexorra\nfacet normal 0 0 1\n outer loop\n  vertex 0 0 0\n  vertex 1 0 0\n  vertex 0 1 0\n endloop\nendfacet\nendsolid nexorra\n"
                match_score = compute_match_score(glb, None, mask)
            _save_checkpoint(ckpt, "model.glb", glb)
            _save_checkpoint(ckpt, "model.obj", obj)
            _save_checkpoint(ckpt, "model.stl", stl)
            if glb_med:
                _save_checkpoint(ckpt, "model_med.glb", glb_med)
            if glb_low:
                _save_checkpoint(ckpt, "model_low.glb", glb_low)
        else:
            cleaned_fg = (
                (work / "cleaned_fg_mask.png").read_bytes()
                if (work / "cleaned_fg_mask.png").is_file()
                else None
            )
            match_score = compute_match_score(glb, cleaned_fg, mask)
        if match_score is not None:
            with db.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE jobs SET outputs = COALESCE(outputs, '{}'::jsonb) || %s::jsonb, updated_at = now() WHERE id = %s",
                        (Jsonb({"match_score": match_score}), job_id),
                    )
                conn.commit()
        upload("model.glb", glb)
        upload("model.obj", obj)
        upload("model.stl", stl)
        if glb_med:
            upload("model_med.glb", glb_med)
        if glb_low:
            upload("model_low.glb", glb_low)
        finish("generating", start)

        start = timed("postprocessing")
        if pipeline == "gpu":
            try:
                from postprocess import run_blender_postprocess

                (work / "model.glb").write_bytes(glb)
                pp_res = run_blender_postprocess(work, work / "model.glb")
                if pp_res:
                    if (work / "model.glb").is_file():
                        glb = (work / "model.glb").read_bytes()
                        _save_checkpoint(ckpt, "model.glb", glb)
                        upload("model.glb", glb)
                    if (work / "model.obj").is_file():
                        obj = (work / "model.obj").read_bytes()
                        _save_checkpoint(ckpt, "model.obj", obj)
                        upload("model.obj", obj)
                    if (work / "model.stl").is_file():
                        stl = (work / "model.stl").read_bytes()
                        _save_checkpoint(ckpt, "model.stl", stl)
                        upload("model.stl", stl)
                    if (work / "model_med.glb").is_file():
                        glb_med = (work / "model_med.glb").read_bytes()
                        _save_checkpoint(ckpt, "model_med.glb", glb_med)
                        upload("model_med.glb", glb_med)
                    if (work / "model_low.glb").is_file():
                        glb_low = (work / "model_low.glb").read_bytes()
                        _save_checkpoint(ckpt, "model_low.glb", glb_low)
                        upload("model_low.glb", glb_low)
                    if (work / "preview.png").is_file():
                        upload("preview.png", (work / "preview.png").read_bytes())
                    if (work / "mesh_stats.json").is_file():
                        upload("mesh_stats.json", (work / "mesh_stats.json").read_bytes())
            except Exception as pp_exc:
                logger.warning("Blender post-processing skipped (%s); continuing with raw mesh", pp_exc)
        finish("postprocessing", start)

        start = timed("confidence")
        blob = _load_checkpoint(ckpt, "confidence.bin")
        if blob is None:
            cleaned_fg = (
                (work / "cleaned_fg_mask.png").read_bytes()
                if (work / "cleaned_fg_mask.png").is_file()
                else None
            )
            blob = stage_confidence(glb, cleaned_fg_mask=cleaned_fg, obj=obj)
            _save_checkpoint(ckpt, "confidence.bin", blob)
        upload("confidence.bin", blob)
        finish("confidence", start)

        # Quality report (non-blocking — failure does not fail the job)
        try:
            qr = _load_checkpoint(ckpt, "quality_report.json")
            if qr is None:
                label_txt = _load_checkpoint(ckpt, "label.txt")
                category = (label_txt.decode("utf-8", errors="replace").splitlines()[0] if label_txt else "object")
                qr = stage_quality_report(glb, image, category=category)
                _save_checkpoint(ckpt, "quality_report.json", qr)
            upload("quality_report.json", qr)
        except Exception as qr_exc:
            logger.warning("Quality report skipped: %s", qr_exc)

        start = timed("uploading")
        peak = None
        try:
            import torch

            if torch.cuda.is_available():
                peak = round(torch.cuda.max_memory_allocated() / (1024 * 1024), 1)
        except Exception:
            peak = None
        with db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE jobs SET peak_gpu_mb = %s, stage_times = %s, updated_at = now() WHERE id = %s",
                    (peak, Jsonb(times), job_id),
                )
            conn.commit()
        finish("uploading", start)
        complete_job(db, job_id)
    except Exception as exc:
        if _oom(exc):
            _empty_cache()
            message = "GPU ran out of memory. The job was stopped before the next stage. Retry with a smaller photo. Completed stages stay in the checkpoint folder."
        else:
            message = f"{type(exc).__name__}: {exc}"
        fail_job(db, job_id, message, stage=job.get("stage") or "removing_background")
        traceback.print_exc()


_WORKER_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"


def _redact_url(url: str) -> str:
    import re
    import urllib.parse

    parsed = urllib.parse.urlsplit(url)
    netloc = parsed.netloc
    if "@" in netloc:
        creds, host = netloc.rsplit("@", 1)
        user = creds.split(":", 1)[0]
        netloc = f"{user}:***@{host}"
    query = re.sub(r"((?:^|&)(?:token|key|secret|auth|password)=)[^&]*", r"\1<redacted>", parsed.query, flags=re.IGNORECASE)
    return urllib.parse.urlunsplit((parsed.scheme, netloc, parsed.path, query, parsed.fragment))


def _http_request(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 120,
) -> tuple[int, bytes]:
    req_headers = {
        "User-Agent": _WORKER_USER_AGENT,
        "ngrok-skip-browser-warning": "1",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=data, method=method, headers=req_headers)
    safe_url = _redact_url(url)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            if resp.status >= 300:
                snippet = body.decode("utf-8", errors="replace")[:200]
                raise RuntimeError(f"HTTP {resp.status} for {safe_url}: {snippet}")
            return resp.status, body
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace")[:200]
        logger.error("HTTP %s for %s: %s", exc.code, safe_url, body_text)
        raise RuntimeError(f"HTTP {exc.code} for {safe_url}: {body_text}") from exc
    except urllib.error.URLError as exc:
        logger.error("Request failed for %s: %s", safe_url, exc.reason)
        raise RuntimeError(f"Request failed for {safe_url}: {exc.reason}") from exc


def preflight_backend(backend: str, token: str) -> None:
    import json
    import urllib.error

    base = backend.rstrip("/")
    health_url = f"{base}/health"
    safe_health = _redact_url(health_url)
    req = urllib.request.Request(
        health_url,
        headers={"User-Agent": _WORKER_USER_AGENT, "ngrok-skip-browser-warning": "1"},
    )
    status = 0
    body_text = ""
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            status = resp.status
            body_text = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        status = exc.code
        body_text = exc.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        print(f"Preflight failed for {safe_health} (status=0): {str(exc.reason)[:200]}")
        raise SystemExit(1)

    if "server.allowedHosts" in body_text or "Blocked request" in body_text:
        print("PUBLIC_BACKEND_URL points at the Vite frontend (port 8080). Run: ngrok http 8000")
        raise SystemExit(1)

    try:
        payload = json.loads(body_text)
    except Exception:
        payload = None
    if status != 200 or not isinstance(payload, dict) or payload.get("ok") is not True:
        print(f"Preflight failed for {safe_health} (status={status}): {body_text[:200]}")
        raise SystemExit(1)

    auth_url = f"{base}/api/internal/assets/00000000-0000-0000-0000-000000000000/input"
    safe_auth = _redact_url(auth_url)
    auth_req = urllib.request.Request(
        auth_url,
        headers={
            "X-Worker-Token": token,
            "User-Agent": _WORKER_USER_AGENT,
            "ngrok-skip-browser-warning": "1",
        },
    )
    try:
        with urllib.request.urlopen(auth_req, timeout=15) as resp:
            auth_status = resp.status
            auth_body = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        auth_status = exc.code
        auth_body = exc.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as exc:
        print(f"Preflight auth failed for {safe_auth} (status=0): {str(exc.reason)[:200]}")
        raise SystemExit(1)

    if auth_status == 403:
        print("WORKER_TOKEN mismatch between Kaggle and backend/.env")
        raise SystemExit(1)
    if auth_status == 401:
        print(f"WORKER_TOKEN mismatch between Kaggle and backend/.env (status=401): {auth_body[:200]}")
        raise SystemExit(1)
    if auth_status not in (200, 404):
        print(f"Preflight auth failed for {safe_auth} (status={auth_status}): {auth_body[:200]}")
        raise SystemExit(1)
    logger.info("Preflight OK for %s", _redact_url(base))


def _http_upload(backend: str, token: str, asset_id: str, filename: str, data: bytes) -> None:
    url = f"{backend.rstrip('/')}/api/internal/assets/{asset_id}/outputs/{filename}"
    _http_request(
        url,
        data=data,
        method="PUT",
        headers={"X-Worker-Token": token, "Content-Type": "application/octet-stream"},
        timeout=120,
    )


def _http_download(backend: str, token: str, asset_id: str) -> bytes:
    url = f"{backend.rstrip('/')}/api/internal/assets/{asset_id}/input"
    _, data = _http_request(url, headers={"X-Worker-Token": token}, timeout=120)
    return data


def _beat_loop(db, job_id, worker_id, stop: threading.Event):
    jid = str(job_id)
    while not stop.wait(HEARTBEAT_SECONDS):
        with db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT stage, percent FROM jobs WHERE id = %s AND status = 'running'", (jid,))
                current = cur.fetchone()
        if not current:
            return
        heartbeat(db, jid, current.get("stage") or "removing_background", int(current.get("percent") or 1), worker_id)


def poll_forever(db, worker_id: str, backend: str, token: str, pipeline: str = "gpu", once: bool = False):
    if pipeline == "mock":
        _require_mock_allowed()
    if not once and backend.startswith(("http://", "https://")):
        preflight_backend(backend, token)
    if pipeline == "gpu":
        _get_provider().load()
    while True:
        recover_stale(db)
        job = claim_job(db, worker_id)
        if not job:
            if once:
                return
            time.sleep(3)
            continue
        job_id = str(job["id"])
        asset_id = str(job["asset_id"])
        stop = threading.Event()
        thread = threading.Thread(target=_beat_loop, args=(db, job_id, worker_id, stop), daemon=True)
        thread.start()
        try:
            image = _http_download(backend, token, asset_id)

            def upload(name: str, data: bytes, aid=asset_id):
                _http_upload(backend, token, aid, name, data)

            run_job(db, job, image, upload, Path(tempfile.gettempdir()) / "nexorra" / job_id, pipeline=pipeline)
        except Exception as exc:
            if _oom(exc):
                _empty_cache()
                message = "GPU ran out of memory while fetching or uploading. Retry with a smaller photo."
            else:
                message = f"{type(exc).__name__}: {exc}"
            fail_job(db, job_id, message)
            traceback.print_exc()
        finally:
            stop.set()
        if once:
            return


def main():
    database_url = select_database_url()
    backend = os.environ.get("PUBLIC_BACKEND_URL") or os.environ["BACKEND_URL"]
    token = os.environ["WORKER_TOKEN"]
    worker_id = os.environ.get("WORKER_ID", "kaggle-t4")
    pool = create_pool(database_url)
    try:
        poll_forever(pool, worker_id, backend, token, pipeline=os.environ.get("NEXORRA_PIPELINE", "gpu"))
    finally:
        pool.close()


if __name__ == "__main__":
    main()
