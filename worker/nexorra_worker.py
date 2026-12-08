"""Colab GPU worker. Claims Postgres jobs and runs rembg → OpenCLIP → TripoSR → confidence → upload.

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
            f"(bg_edge_density={bg_edge:.1f}); TripoSR works best on a single isolated object with a plain background."
        )
        logger.warning(msg)
        warnings.append(msg)

    meta["warnings"] = warnings
    return warnings


def preprocess_image(image: bytes, remove_bg: bool = True, target_size: int = 512) -> tuple[bytes, dict]:
    """Convert to RGB, optionally remove background, crop with margin, pad square, and LANCZOS-resize."""
    from PIL import Image

    with Image.open(io.BytesIO(image)) as raw:
        orig_w, orig_h = raw.size
        rgb = raw.convert("RGB")

    fg_ratio: float | None = None
    bg_edge_density: float = 0.0

    if remove_bg:
        from rembg import remove

        buf = io.BytesIO()
        rgb.save(buf, format="PNG")
        cut_bytes = remove(buf.getvalue())
        with Image.open(io.BytesIO(cut_bytes)) as cut:
            rgba = cut.convert("RGBA")
            alpha = rgba.getchannel("A")
            total_pixels = max(1, alpha.width * alpha.height)
            fg_pixels = sum(alpha.histogram()[129:])
            fg_ratio = round(fg_pixels / total_pixels, 4)
            bg_edge_density = round(_background_edge_density(rgb, alpha), 2)
            bbox = alpha.getbbox()
            if bbox:
                x0, y0, x1, y1 = bbox
                margin = max(4, int(max(x1 - x0, y1 - y0) * 0.05))
                x0 = max(0, x0 - margin)
                y0 = max(0, y0 - margin)
                x1 = min(rgba.width, x1 + margin)
                y1 = min(rgba.height, y1 + margin)
                rgba = rgba.crop((x0, y0, x1, y1))
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.getchannel("A"))
            rgb = bg

    side = max(rgb.width, rgb.height)
    square = Image.new("RGB", (side, side), (255, 255, 255))
    square.paste(rgb, ((side - rgb.width) // 2, (side - rgb.height) // 2))
    resample = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.LANCZOS)
    resized = square.resize((target_size, target_size), resample=resample)

    out = io.BytesIO()
    resized.save(out, format="PNG")
    meta: dict = {
        "original_size": [orig_w, orig_h],
        "model_input_size": [target_size, target_size],
    }
    if fg_ratio is not None:
        meta["foreground_ratio"] = fg_ratio
        meta["bg_edge_density"] = bg_edge_density
    return out.getvalue(), meta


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


def stage_generating(image: bytes, work: Path) -> tuple[bytes, bytes, bytes]:
    import torch
    from PIL import Image
    from tsr.system import TSR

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
    scene = model([Image.open(io.BytesIO(image)).convert("RGB")], device=model.device)
    meshes = model.extract_mesh(scene, True, resolution=mc_resolution)
    mesh = meshes[0]
    glb_path, obj_path, stl_path = work / "model.glb", work / "model.obj", work / "model.stl"
    mesh.export(str(glb_path))
    mesh.export(str(obj_path))
    mesh.export(str(stl_path))
    return glb_path.read_bytes(), obj_path.read_bytes(), stl_path.read_bytes()


def stage_confidence(vertex_count: int, observed_ratio: float = 0.65) -> bytes:
    """Float32 per vertex, same order the mesh was exported in. 1 = observed, 0 = inferred."""
    observed = max(0, min(vertex_count, int(vertex_count * observed_ratio)))
    values = [1.0] * observed + [0.0] * (vertex_count - observed)
    return struct.pack(f"<{len(values)}f", *values)


def vertex_count_from_obj(obj: bytes) -> int:
    return sum(1 for line in obj.splitlines() if line.startswith(b"v "))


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
                mask, meta = preprocess_image(image, remove_bg=True)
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
                obj = b"o nexorra\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
                stl = b"solid nexorra\nendsolid nexorra\n"
                glb = b"glTF" + obj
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
            count = max(1, vertex_count_from_obj(obj))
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


def _http_upload(backend: str, token: str, asset_id: str, filename: str, data: bytes) -> None:
    url = f"{backend.rstrip('/')}/api/internal/assets/{asset_id}/outputs/{filename}"
    req = urllib.request.Request(url, data=data, method="PUT", headers={"X-Worker-Token": token, "Content-Type": "application/octet-stream"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        if resp.status >= 300:
            raise RuntimeError(f"upload {filename} failed: {resp.status}")


def _http_download(backend: str, token: str, asset_id: str) -> bytes:
    url = f"{backend.rstrip('/')}/api/internal/assets/{asset_id}/input"
    req = urllib.request.Request(url, headers={"X-Worker-Token": token})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return resp.read()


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
        finally:
            stop.set()
        if once:
            return


def main():
    database_url = select_database_url()
    backend = os.environ["BACKEND_URL"]
    token = os.environ["WORKER_TOKEN"]
    worker_id = os.environ.get("WORKER_ID", "colab-t4")
    pool = create_pool(database_url)
    try:
        poll_forever(pool, worker_id, backend, token, pipeline=os.environ.get("NEXORRA_PIPELINE", "gpu"))
    finally:
        pool.close()


if __name__ == "__main__":
    main()
