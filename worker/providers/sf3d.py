"""Stable Fast 3D (SF3D) provider — preserved and interchangeable, disabled by default."""

from __future__ import annotations

import io
import logging
import os
import sys
import types
from contextlib import nullcontext
from pathlib import Path
from typing import Any

from .base import GeneratedMesh, ImageTo3DProvider

logger = logging.getLogger("nexorra.worker.sf3d")


class StableFast3DProvider(ImageTo3DProvider):
    name = "sf3d"

    def __init__(self) -> None:
        self._model = None
        self._device: str | None = None

    @property
    def enabled(self) -> bool:
        return os.environ.get("SF3D_ENABLED", "0").strip().lower() in ("1", "true", "yes")

    def _ensure_enabled(self) -> None:
        if not self.enabled:
            raise RuntimeError(
                "Provider 'sf3d' is disabled by configuration (set SF3D_ENABLED=1 to enable)."
            )

    def load(self) -> tuple[Any, str]:
        self._ensure_enabled()
        if self._model is not None and self._device is not None:
            return self._model, self._device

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
        self._model = model
        self._device = device
        logger.info("SF3D model loaded on %s", device)
        return self._model, self._device

    def preprocess(self, image: bytes, bg_color: tuple[int, int, int] = (127, 127, 127)) -> Any:
        from PIL import Image

        with Image.open(io.BytesIO(image)) as raw_img:
            return raw_img.convert("RGBA")

    def export_glb(self, mesh: Any, path: Path) -> bytes:
        mesh.export(str(path), include_normals=True)
        return path.read_bytes()

    def generate(
        self,
        image: bytes,
        work: Path,
        bg_color: tuple[int, int, int] = (127, 127, 127),
    ) -> GeneratedMesh:
        self._ensure_enabled()
        import torch
        import torch.nn.functional as F
        import trimesh

        work.mkdir(parents=True, exist_ok=True)
        model, device = self.load()
        pil_image = self.preprocess(image, bg_color=bg_color)

        bake_resolution = int(os.environ.get("SF3D_TEXTURE_RESOLUTION", "1024"))
        remesh_option = os.environ.get("SF3D_REMESH", "none")
        target_vertex_count = int(os.environ.get("SF3D_VERTEX_COUNT", "-1"))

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
        glb_bytes = self.export_glb(mesh, glb_path)

        loaded = trimesh.load(str(glb_path), force="mesh")
        obj_path, stl_path = work / "model.obj", work / "model.stl"
        loaded.export(str(obj_path))
        loaded.export(str(stl_path))
        return GeneratedMesh(
            glb_bytes=glb_bytes,
            obj_bytes=obj_path.read_bytes(),
            stl_bytes=stl_path.read_bytes(),
            vertex_count=v_count,
            bounds=bounds,
        )
