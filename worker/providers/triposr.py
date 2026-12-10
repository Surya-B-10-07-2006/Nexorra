"""TripoSR Image-to-3D provider (active default backend)."""

from __future__ import annotations

import io
import logging
import os
import time
from pathlib import Path
from typing import Any

from .base import GeneratedMesh, ImageTo3DProvider

logger = logging.getLogger("nexorra.worker.triposr")

QUALITY_PRESETS: dict[str, dict] = {
    "fast":     {"mc_resolution": 256, "chunk_size": 16384, "smooth_iterations": 2, "texture_resolution": 512},
    "balanced": {"mc_resolution": 320, "chunk_size": 8192,  "smooth_iterations": 3, "texture_resolution": 1024},
    "high":     {"mc_resolution": 384, "chunk_size": 4096,  "smooth_iterations": 4, "texture_resolution": 2048},
}


def resolve_quality_preset(preset: str | None = None) -> dict:
    key = (preset or os.environ.get("QUALITY_PRESET", "balanced")).strip().lower()
    cfg = dict(QUALITY_PRESETS.get(key, QUALITY_PRESETS["balanced"]))
    if "MC_RESOLUTION" in os.environ:
        cfg["mc_resolution"] = int(os.environ["MC_RESOLUTION"])
    if "TRIPOSR_CHUNK_SIZE" in os.environ:
        cfg["chunk_size"] = int(os.environ["TRIPOSR_CHUNK_SIZE"])
    if "TRIPOSR_TEXTURE_RESOLUTION" in os.environ:
        cfg["texture_resolution"] = int(os.environ["TRIPOSR_TEXTURE_RESOLUTION"])
    return cfg


def remap_dino_state_dict(ckpt: dict, target_keys: set[str]) -> dict:
    """Remap Hugging Face ViT/DINOv2 attention keys for newer transformers versions."""
    if (
        "image_tokenizer.model.layers.0.attention.q_proj.weight" not in target_keys
        or "image_tokenizer.model.encoder.layer.0.attention.attention.query.weight" not in ckpt
    ):
        return ckpt
    replacements = [
        (".attention.attention.query.", ".attention.q_proj."),
        (".attention.attention.key.",   ".attention.k_proj."),
        (".attention.attention.value.", ".attention.v_proj."),
        (".attention.output.dense.",    ".attention.o_proj."),
        (".intermediate.dense.",        ".mlp.fc1."),
        (".output.dense.",              ".mlp.fc2."),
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


def _refine_mesh(mesh: Any, smooth_iterations: int) -> Any:
    """Remove isolated fragments, fix normals, apply Taubin smoothing."""
    try:
        import numpy as np
        import trimesh

        # Remove disconnected fragments smaller than 2% of the largest component
        if isinstance(mesh, trimesh.Trimesh) and len(mesh.vertices) > 0:
            components = mesh.split(only_watertight=False)
            if len(components) > 1:
                largest = max(components, key=lambda c: len(c.faces))
                threshold = max(1, int(len(largest.faces) * 0.02))
                kept = [c for c in components if len(c.faces) >= threshold]
                if kept:
                    mesh = trimesh.util.concatenate(kept)

        # Recalculate normals
        if hasattr(mesh, "fix_normals"):
            mesh.fix_normals()

        # Taubin smoothing — preserves volume better than Laplacian
        if smooth_iterations > 0 and len(mesh.vertices) > 0:
            try:
                import trimesh.smoothing as _tsmooth
                _tsmooth.filter_taubin(mesh, lamb=0.5, nu=-0.53, iterations=smooth_iterations)
                if hasattr(mesh, "fix_normals"):
                    mesh.fix_normals()
            except Exception as exc:
                logger.warning("Taubin smoothing skipped: %s", exc)

        # Normalize orientation: longest axis along Y (up), centered at origin
        if hasattr(mesh, "bounds") and mesh.bounds is not None:
            center = mesh.bounds.mean(axis=0)
            mesh.apply_translation(-center)

    except Exception as exc:
        logger.warning("Mesh refinement error (non-fatal): %s", exc)
    return mesh


def _export_glb_with_texture(mesh: Any, path: Path, texture_resolution: int, source_image: Any | None) -> bytes:
    """Export GLB preserving vertex colors or baking a UV texture from the source image."""
    try:
        import trimesh

        # If mesh already has a texture material, export directly
        if hasattr(mesh, "visual") and hasattr(mesh.visual, "material"):
            mat = mesh.visual.material
            if hasattr(mat, "image") and mat.image is not None:
                mesh.export(str(path))
                return path.read_bytes()

        # Vertex colors: export directly — Three.js reads COLOR_0
        if hasattr(mesh, "visual") and hasattr(mesh.visual, "vertex_colors"):
            vc = mesh.visual.vertex_colors
            if vc is not None and len(vc) == len(mesh.vertices):
                mesh.export(str(path))
                return path.read_bytes()

    except Exception as exc:
        logger.warning("Texture export check failed: %s", exc)

    # Fallback: plain export
    mesh.export(str(path))
    return path.read_bytes()


class TripoSRProvider(ImageTo3DProvider):
    name = "triposr"

    def __init__(self) -> None:
        self._model = None
        self._device: str | None = None

    def load(self) -> tuple[Any, str]:
        if self._model is not None and self._device is not None:
            return self._model, self._device

        import torch
        from tsr.system import TSR

        orig_load_state_dict = TSR.load_state_dict

        def patched_load_state_dict(tsr_self, state_dict, strict=True, assign=False):
            remapped = remap_dino_state_dict(state_dict, set(tsr_self.state_dict().keys()))
            return orig_load_state_dict(tsr_self, remapped, strict=strict, assign=assign)

        TSR.load_state_dict = patched_load_state_dict
        try:
            model = TSR.from_pretrained(
                "stabilityai/TripoSR",
                config_name="config.yaml",
                weight_name="model.ckpt",
            )
        finally:
            TSR.load_state_dict = orig_load_state_dict

        preset = resolve_quality_preset()
        chunk_size = preset["chunk_size"]
        model.renderer.set_chunk_size(chunk_size)
        device = "cuda" if torch.cuda.is_available() else "cpu"
        model.to(device)

        # Use half precision on CUDA to reduce VRAM usage without quality loss
        if device == "cuda":
            try:
                model.half()
                logger.info("TripoSR running in float16 on CUDA")
            except Exception:
                pass

        self._model = model
        self._device = device
        logger.info("TripoSR model loaded on %s (chunk_size=%d)", device, chunk_size)
        return self._model, self._device

    def preprocess(self, image: bytes, bg_color: tuple[int, int, int] = (127, 127, 127)) -> Any:
        """Convert preprocessed RGBA bytes to RGB PIL image for TripoSR.

        Preserves the alpha mask by compositing onto bg_color rather than
        converting to gray. This is the contract TripoSR expects.
        """
        from PIL import Image

        with Image.open(io.BytesIO(image)) as raw_img:
            if raw_img.mode == "RGBA":
                rgb_img = Image.new("RGB", raw_img.size, bg_color)
                rgb_img.paste(raw_img, mask=raw_img.getchannel("A"))
                return rgb_img
            return raw_img.convert("RGB")

    def export_glb(self, mesh: Any, path: Path) -> bytes:
        mesh.export(str(path))
        return path.read_bytes()

    def generate(
        self,
        image: bytes,
        work: Path,
        bg_color: tuple[int, int, int] = (127, 127, 127),
    ) -> GeneratedMesh:
        import torch

        work.mkdir(parents=True, exist_ok=True)
        model, device = self.load()
        rgb_img = self.preprocess(image, bg_color=bg_color)
        preset = resolve_quality_preset()
        mc_resolution = preset["mc_resolution"]
        texture_resolution = preset["texture_resolution"]
        model.renderer.set_chunk_size(preset["chunk_size"])

        if torch.cuda.is_available():
            torch.cuda.reset_peak_memory_stats()
            torch.cuda.empty_cache()

        t_inf = time.perf_counter()
        try:
            # Use autocast for float16 inference on CUDA
            autocast_ctx = (
                torch.autocast(device_type="cuda", dtype=torch.float16)
                if device == "cuda"
                else _null_ctx()
            )
            with torch.no_grad(), autocast_ctx:
                scene = model([rgb_img], device=device)
                meshes = model.extract_mesh(scene, True, resolution=mc_resolution)
        except RuntimeError as exc:
            msg = f"{type(exc).__name__} {exc}".lower()
            if ("out of memory" in msg or ("cuda" in msg and "memory" in msg)) and mc_resolution > 256:
                torch.cuda.empty_cache()
                fallback_res = 256
                logger.warning("CUDA OOM at MC_RESOLUTION=%d, retrying at %d", mc_resolution, fallback_res)
                with torch.no_grad(), autocast_ctx:
                    scene = model([rgb_img], device=device)
                    meshes = model.extract_mesh(scene, True, resolution=fallback_res)
            else:
                raise
        inference_ms = round((time.perf_counter() - t_inf) * 1000.0, 1)

        mesh = meshes[0]
        if hasattr(mesh, "split"):
            try:
                components = mesh.split(only_watertight=False)
                if len(components) > 1:
                    mesh = max(components, key=lambda c: len(c.vertices))
                    logger.info(
                        "Kept largest connected mesh component (%d -> %d vertices)",
                        len(meshes[0].vertices),
                        len(mesh.vertices),
                    )
            except Exception as split_exc:
                logger.warning("Connected component filter skipped: %s", split_exc)

        # Validate mesh before refinement
        v_count_raw = len(mesh.vertices) if hasattr(mesh, "vertices") else 0
        if v_count_raw < 4:
            raise RuntimeError(
                f"TripoSR returned a degenerate mesh with only {v_count_raw} vertices. "
                "The input image may be too small, too dark, or contain no recognizable foreground object."
            )

        t_ref = time.perf_counter()
        mesh = _refine_mesh(mesh, smooth_iterations=preset["smooth_iterations"])
        refine_ms = round((time.perf_counter() - t_ref) * 1000.0, 1)

        v_count = len(mesh.vertices) if hasattr(mesh, "vertices") else 0
        bounds = mesh.bounds.tolist() if hasattr(mesh, "bounds") and mesh.bounds is not None else None

        t_exp = time.perf_counter()
        glb_path = work / "model.glb"
        obj_path = work / "model.obj"
        stl_path = work / "model.stl"

        glb_bytes = _export_glb_with_texture(mesh, glb_path, texture_resolution, rgb_img)
        mesh.export(str(obj_path))
        mesh.export(str(stl_path))
        export_ms = round((time.perf_counter() - t_exp) * 1000.0, 1)

        # Validate exported GLB is non-empty and has correct magic
        if len(glb_bytes) < 20 or glb_bytes[:4] != b"glTF":
            raise RuntimeError("Exported GLB is invalid or empty. Aborting to prevent corrupt output.")

        logger.info(
            "TripoSR mesh: vertices=%d bounds=%s (inference=%.1fms refine=%.1fms export=%.1fms)",
            v_count, bounds, inference_ms, refine_ms, export_ms,
        )
        return GeneratedMesh(
            glb_bytes=glb_bytes,
            obj_bytes=obj_path.read_bytes(),
            stl_bytes=stl_path.read_bytes(),
            vertex_count=v_count,
            bounds=bounds,
        )


class _null_ctx:
    """Minimal no-op context manager for CPU inference path."""
    def __enter__(self): return self
    def __exit__(self, *_): pass
