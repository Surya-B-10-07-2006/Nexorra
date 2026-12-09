"""TripoSR Image-to-3D provider (active default backend)."""

from __future__ import annotations

import io
import logging
import os
from pathlib import Path
from typing import Any

from .base import GeneratedMesh, ImageTo3DProvider

logger = logging.getLogger("nexorra.worker.triposr")


def remap_dino_state_dict(ckpt: dict, target_keys: set[str]) -> dict:
    """Remap Hugging Face ViT/DINOv2 attention keys for newer transformers versions."""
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

        chunk_size = int(os.environ.get("TRIPOSR_CHUNK_SIZE", "8192"))
        model.renderer.set_chunk_size(chunk_size)
        device = "cuda" if torch.cuda.is_available() else "cpu"
        model.to(device)
        self._model = model
        self._device = device
        logger.info("TripoSR model loaded on %s (chunk_size=%d)", device, chunk_size)
        return self._model, self._device

    def preprocess(self, image: bytes, bg_color: tuple[int, int, int] = (127, 127, 127)) -> Any:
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
        mc_resolution = int(os.environ.get("MC_RESOLUTION", "256"))

        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        with torch.no_grad():
            scene = model([rgb_img], device=device)
            meshes = model.extract_mesh(scene, True, resolution=mc_resolution)

        mesh = meshes[0]
        if os.environ.get("TRIPOSR_SMOOTH", "1") == "1" and hasattr(mesh, "vertices") and len(mesh.vertices) > 0:
            try:
                import trimesh.smoothing as _tsmooth

                _tsmooth.filter_taubin(mesh, lamb=0.5, nu=-0.53, iterations=3)
            except Exception as smooth_exc:
                logger.warning("Taubin smoothing skipped: %s", smooth_exc)

        v_count = len(mesh.vertices) if hasattr(mesh, "vertices") else 0
        bounds = mesh.bounds.tolist() if hasattr(mesh, "bounds") and mesh.bounds is not None else None
        logger.info("TripoSR mesh generated: vertices=%d bounds=%s", v_count, bounds)

        glb_path, obj_path, stl_path = work / "model.glb", work / "model.obj", work / "model.stl"
        glb_bytes = self.export_glb(mesh, glb_path)
        mesh.export(str(obj_path))
        mesh.export(str(stl_path))
        return GeneratedMesh(
            glb_bytes=glb_bytes,
            obj_bytes=obj_path.read_bytes(),
            stl_bytes=stl_path.read_bytes(),
            vertex_count=v_count,
            bounds=bounds,
        )
