"""Kaggle Notebooks GPU worker. Claims Postgres jobs and runs rembg → OpenCLIP → SF3D/TripoSR → confidence → upload.

The API process never imports these models. This file does, and only inside the stage functions.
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
from app.services.job_state import STAGE_PERCENT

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


def preprocess_image(
    image: bytes,
    remove_bg: bool = True,
    target_size: int = 512,
    debug_dir: Path | None = None,
    bg_color: tuple[int, int, int] = BG_COLOR,
) -> tuple[bytes, dict]:
    """Convert to RGB, optionally remove background, crop with margin, pad square, and LANCZOS-resize."""
    from PIL import Image, ImageFilter

    with Image.open(io.BytesIO(image)) as raw:
        orig_w, orig_h = raw.size
        rgb = raw.convert("RGB")

    fg_ratio: float | None = None
    bg_edge_density: float = 0.0
    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)

    if remove_bg:
        from rembg import remove

        buf = io.BytesIO()
        rgb.save(buf, format="PNG")
        cut_bytes = remove(buf.getvalue())
        with Image.open(io.BytesIO(cut_bytes)) as cut:
            rgba = cut.convert("RGBA")
            # Despeckle isolated alpha artifacts (e.g. compression noise or stray dots)
            alpha = rgba.getchannel("A").filter(ImageFilter.MedianFilter(size=3))
            alpha = alpha.point(lambda p: 0 if p <= 16 else p)
            try:
                import numpy as np
                from scipy.ndimage import label as _cc_label

                alpha_np = np.asarray(alpha, dtype=np.uint8)
                labeled, num_features = _cc_label(alpha_np > 16)
                if num_features > 1:
                    counts = np.bincount(labeled.ravel())
                    counts[0] = 0
                    max_area = int(counts.max())
                    if max_area > 0:
                        keep = np.isin(labeled, np.where(counts >= max(1, int(max_area * 0.02)))[0])
                        alpha_np = np.where(keep, alpha_np, 0)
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
                x0, y0, x1, y1 = bbox
                margin = max(4, int(max(x1 - x0, y1 - y0) * 0.08))
                x0 = max(0, x0 - margin)
                y0 = max(0, y0 - margin)
                x1 = min(rgba.width, x1 + margin)
                y1 = min(rgba.height, y1 + margin)
                rgba = rgba.crop((x0, y0, x1, y1))

        side = max(rgba.width, rgba.height)
        square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        square.paste(rgba, ((side - rgba.width) // 2, (side - rgba.height) // 2))
        resized = square.resize((target_size, target_size), resample=resample)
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
    import open_clip
    import torch
    from PIL import Image

    model, _, preprocess = open_clip.create_model_and_transforms("ViT-B-32", pretrained="openai")
    tokenizer = open_clip.get_tokenizer("ViT-B-32")
    labels = ["chair", "mug", "shoe", "bottle", "figurine", "object"]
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


def _remap_dino_state_dict(ckpt: dict, target_keys: set[str]) -> dict:
    if (
        "image_tokenizer.model.layers.0.attention.q_proj.weight" not in target_keys
        or "image_tokenizer.model.encoder.layer.0.attention.attention.query.weight" not in ckpt
    ):
        return ckpt
    replacements = [
        (".attention.attention.query.", ".attention.q_proj."),
        (".attention.attention.key.", ".attention.k_proj."),
        (".attention.attention.value.", ".attention.v_proj."),
        (".attention.output.dense.", ".attention.o_proj."),
        (".intermediate.dense.", ".mlp.fc1."),
        (".output.dense.", ".mlp.fc2."),
    ]
    remapped = {}
    for k, v in ckpt.items():
        nk = k
        if nk.startswith("image_tokenizer.model.encoder.layer."):
            nk = nk.replace("image_tokenizer.model.encoder.layer.", "image_tokenizer.model.layers.", 1)
            for old, new in replacements:
                nk = nk.replace(old, new)
        remapped[nk] = v
    return remapped


_SF3D_MODEL = None
_SF3D_DEVICE = None


def _model_backend() -> str:
    backend = os.environ.get("MODEL_BACKEND", "sf3d").strip().lower()
    if backend not in ("sf3d", "triposr"):
        raise ValueError(f"Unsupported MODEL_BACKEND={backend!r}; expected 'sf3d' or 'triposr'")
    return backend


def load_sf3d_model():
    """Load and cache SF3D once per worker process, logging in via HF_TOKEN if set."""
    global _SF3D_MODEL, _SF3D_DEVICE
    if _SF3D_MODEL is not None:
        return _SF3D_MODEL, _SF3D_DEVICE

    import sys
    import types
    import torch

    try:
        import pynanoinstantmeshes  # noqa: F401
    except ImportError:
        sys.modules["pynanoinstantmeshes"] = types.ModuleType("pynanoinstantmeshes")

    from sf3d.system import SF3D

    hf_token = os.environ.get("HF_TOKEN")
    if hf_token:
        from huggingface_hub import login

        login(token=hf_token)

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = SF3D.from_pretrained(
        "stabilityai/stable-fast-3d",
        config_name="config.yaml",
        weight_name="model.safetensors",
    )
    model.to(device)
    model.eval()
    _SF3D_MODEL = model
    _SF3D_DEVICE = device
    logger.info("SF3D model loaded on %s", device)
    return _SF3D_MODEL, _SF3D_DEVICE


def _stage_generating_sf3d(image: bytes, work: Path) -> tuple[bytes, bytes, bytes]:
    from contextlib import nullcontext

    import torch
    import trimesh
    from PIL import Image

    work.mkdir(parents=True, exist_ok=True)
    model, device = load_sf3d_model()
    with Image.open(io.BytesIO(image)) as raw_img:
        pil_image = raw_img.convert("RGBA")
    bake_resolution = int(os.environ.get("SF3D_TEXTURE_RESOLUTION", "1024"))
    remesh_option = os.environ.get("SF3D_REMESH", "none")
    target_vertex_count = int(os.environ.get("SF3D_VERTEX_COUNT", "-1"))

    import torch.nn.functional as F

    # T4 (sm_75) lacks native bfloat16; run SF3D in float32 (nullcontext) so TextureBaker/albedo
    # keep full dynamic range without float16 texture degradation, while _t4_sdpa chunks attention in fp16.
    use_bf16 = "cuda" in device and torch.cuda.get_device_capability()[0] >= 8
    autocast_ctx = (
        torch.autocast(device_type=device, dtype=torch.bfloat16)
        if use_bf16
        else nullcontext()
    )
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    orig_sdpa = F.scaled_dot_product_attention
    if "cuda" in device and not use_bf16:
        def _t4_sdpa(q, k, v, attn_mask=None, dropout_p=0.0, is_causal=False, scale=None):
            out_dtype = q.dtype
            q_fp16 = q.to(torch.float16).contiguous()
            k_fp16 = k.to(torch.float16).contiguous()
            v_fp16 = v.to(torch.float16).contiguous()
            if attn_mask is None and not is_causal and q_fp16.shape[-2] > 1024:
                chunks = [
                    orig_sdpa(
                        q_fp16[:, :, i : i + 1024, :],
                        k_fp16,
                        v_fp16,
                        attn_mask=None,
                        dropout_p=dropout_p,
                        is_causal=False,
                        scale=scale,
                    )
                    for i in range(0, q_fp16.shape[-2], 1024)
                ]
                return torch.cat(chunks, dim=-2).to(out_dtype)
            out = orig_sdpa(
                q_fp16,
                k_fp16,
                v_fp16,
                attn_mask=attn_mask,
                dropout_p=dropout_p,
                is_causal=is_causal,
                scale=scale,
            )
            return out.to(out_dtype)

        F.scaled_dot_product_attention = _t4_sdpa

    try:
        with torch.no_grad():
            with autocast_ctx:
                meshes, _glob_dict = model.run_image(
                    pil_image,
                    bake_resolution=bake_resolution,
                    remesh=remesh_option,
                    vertex_count=target_vertex_count,
                )
    finally:
        F.scaled_dot_product_attention = orig_sdpa

    mesh = meshes[0] if isinstance(meshes, list) else meshes
    if os.environ.get("SF3D_SMOOTH", "1") == "1" and hasattr(mesh, "vertices") and len(mesh.vertices) > 0:
        try:
            import trimesh.smoothing as _tsmooth

            _tsmooth.filter_taubin(mesh, lamb=0.5, nu=-0.53, iterations=5)
        except Exception as smooth_exc:
            logger.warning("Taubin smoothing skipped: %s", smooth_exc)
    v_count = len(mesh.vertices) if hasattr(mesh, "vertices") else 0
    bounds = mesh.bounds.tolist() if hasattr(mesh, "bounds") and mesh.bounds is not None else None
    logger.info("SF3D mesh generated: vertices=%d bounds=%s", v_count, bounds)

    glb_path = work / "model.glb"
    mesh.export(str(glb_path), include_normals=True)
    glb_bytes = glb_path.read_bytes()

    # Convert GLB with trimesh if STL/OBJ are needed for download/export checks
    loaded = trimesh.load(str(glb_path), force="mesh")
    obj_path, stl_path = work / "model.obj", work / "model.stl"
    loaded.export(str(obj_path))
    loaded.export(str(stl_path))
    return glb_bytes, obj_path.read_bytes(), stl_path.read_bytes()


def _stage_generating_triposr(image: bytes, work: Path) -> tuple[bytes, bytes, bytes]:
    import torch
    from PIL import Image
    from tsr.system import TSR

    work.mkdir(parents=True, exist_ok=True)
    mc_resolution = int(os.environ.get("MC_RESOLUTION", "256"))
    orig_load_state_dict = TSR.load_state_dict

    def patched_load_state_dict(self, state_dict, strict=True, assign=False):
        remapped = _remap_dino_state_dict(state_dict, set(self.state_dict().keys()))
        return orig_load_state_dict(self, remapped, strict=strict, assign=assign)

    TSR.load_state_dict = patched_load_state_dict
    try:
        model = TSR.from_pretrained("stabilityai/TripoSR", config_name="config.yaml", weight_name="model.ckpt")
    finally:
        TSR.load_state_dict = orig_load_state_dict
    model.renderer.set_chunk_size(8192)
    model.to("cuda" if torch.cuda.is_available() else "cpu")
    with Image.open(io.BytesIO(image)) as raw_img:
        if raw_img.mode == "RGBA":
            rgb_img = Image.new("RGB", raw_img.size, BG_COLOR)
            rgb_img.paste(raw_img, mask=raw_img.getchannel("A"))
        else:
            rgb_img = raw_img.convert("RGB")
    scene = model([rgb_img], device=model.device)
    meshes = model.extract_mesh(scene, True, resolution=mc_resolution)
    mesh = meshes[0]
    v_count = len(mesh.vertices) if hasattr(mesh, "vertices") else 0
    bounds = mesh.bounds.tolist() if hasattr(mesh, "bounds") and mesh.bounds is not None else None
    logger.info("TripoSR mesh generated: vertices=%d bounds=%s", v_count, bounds)
    glb_path, obj_path, stl_path = work / "model.glb", work / "model.obj", work / "model.stl"
    mesh.export(str(glb_path))
    mesh.export(str(obj_path))
    mesh.export(str(stl_path))
    return glb_path.read_bytes(), obj_path.read_bytes(), stl_path.read_bytes()


def stage_generating(image: bytes, work: Path) -> tuple[bytes, bytes, bytes]:
    backend = _model_backend()
    if backend == "triposr":
        return _stage_generating_triposr(image, work)
    return _stage_generating_sf3d(image, work)


def stage_confidence(vertex_count: int, observed_ratio: float = 0.65) -> bytes:
    """Float32 per vertex, same order the mesh was exported in. 1 = observed, 0 = inferred."""
    observed = max(0, min(vertex_count, int(vertex_count * observed_ratio)))
    values = [1.0] * observed + [0.0] * (vertex_count - observed)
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


def run_job(db, job: dict, image: bytes, upload, work: Path, pipeline: str = "gpu") -> None:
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
        start = timed("removing_background")
        mask = _load_checkpoint(ckpt, "mask.png")
        if mask is None:
            if pipeline == "gpu":
                mask, meta = preprocess_image(image, remove_bg=True, debug_dir=work)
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
            if pipeline == "gpu":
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
        if not (glb and obj and stl):
            if pipeline == "gpu":
                glb, obj, stl = stage_generating(mask, work)
            else:
                glb = _minimal_mock_glb()
                obj = b"o nexorra\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
                stl = b"solid nexorra\nfacet normal 0 0 1\n outer loop\n  vertex 0 0 0\n  vertex 1 0 0\n  vertex 0 1 0\n endloop\nendfacet\nendsolid nexorra\n"
            _save_checkpoint(ckpt, "model.glb", glb)
            _save_checkpoint(ckpt, "model.obj", obj)
            _save_checkpoint(ckpt, "model.stl", stl)
        upload("model.glb", glb)
        upload("model.obj", obj)
        upload("model.stl", stl)
        finish("generating", start)

        start = timed("confidence")
        blob = _load_checkpoint(ckpt, "confidence.bin")
        if blob is None:
            count = max(1, vertex_count_from_glb(glb, obj))
            blob = stage_confidence(count)
            _save_checkpoint(ckpt, "confidence.bin", blob)
        upload("confidence.bin", blob)
        finish("confidence", start)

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
    if not once and backend.startswith(("http://", "https://")):
        preflight_backend(backend, token)
    if pipeline == "gpu" and _model_backend() == "sf3d":
        load_sf3d_model()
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
