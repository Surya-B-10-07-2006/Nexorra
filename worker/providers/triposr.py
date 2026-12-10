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


def _dilate_rgba_seams(rgba: Any, iterations: int = 4) -> Any:
    """Fill transparent UV gutter pixels with nearest opaque neighbor colors."""
    import numpy as np

    out = rgba.copy()
    for _ in range(iterations):
        mask = out[:, :, 3] == 0
        if not np.any(mask):
            break
        acc = np.zeros((out.shape[0], out.shape[1], 3), dtype=np.float32)
        cnt = np.zeros((out.shape[0], out.shape[1]), dtype=np.float32)
        for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            shifted = np.roll(np.roll(out, dy, axis=0), dx, axis=1)
            valid = shifted[:, :, 3] > 0
            acc += shifted[:, :, :3].astype(np.float32) * valid[:, :, None]
            cnt += valid.astype(np.float32)
        fill = mask & (cnt > 0)
        if not np.any(fill):
            break
        out[fill, :3] = np.clip(acc[fill] / cnt[fill, None], 0, 255).astype(np.uint8)
        out[fill, 3] = 255
    return out


def _bake_uv_texture(mesh: Any, texture_resolution: int = 1024) -> Any | None:
    """Bake vertex colors into a UV texture atlas using xatlas and moderngl.

    Returns a new Trimesh with TextureVisuals + PBRMaterial, or None if
    xatlas/moderngl cannot be imported or no GL context is available.
    """
    try:
        import moderngl
        import xatlas
    except ImportError as exc:
        logger.warning("UV texture baking skipped (missing dependency: %s); falling back to vertex colors", exc)
        return None

    try:
        import numpy as np
        import trimesh
        from PIL import Image
    except ImportError as exc:
        logger.warning("UV texture baking skipped (missing mesh/image dependency: %s); falling back to vertex colors", exc)
        return None

    vc = getattr(getattr(mesh, "visual", None), "vertex_colors", None)
    if vc is None or len(vc) != len(mesh.vertices) or len(mesh.faces) == 0:
        logger.warning("UV texture baking skipped (no valid vertex colors); falling back to vertex colors")
        return None

    ctx = None
    try:
        try:
            ctx = moderngl.create_standalone_context()
        except Exception:
            ctx = moderngl.create_standalone_context(backend="egl")
    except Exception as exc:
        logger.warning("UV texture baking skipped (no GL context available: %s); falling back to vertex colors", exc)
        return None

    try:
        size = max(256, int(texture_resolution or 1024))
        verts = np.asarray(mesh.vertices, dtype=np.float32)
        faces = np.asarray(mesh.faces, dtype=np.uint32)
        colors_rgb = np.asarray(vc[:, :3], dtype=np.float32)
        if colors_rgb.max() > 1.0:
            colors_rgb = colors_rgb / 255.0

        vmapping, indices, uvs = xatlas.parametrize(verts, faces)
        mapped_colors = colors_rgb[vmapping]

        v_data = np.hstack([uvs.astype(np.float32), mapped_colors.astype(np.float32)]).tobytes()
        i_data = np.asarray(indices, dtype=np.uint32).tobytes()

        prog = ctx.program(
            vertex_shader="""
                #version 330
                in vec2 in_uv;
                in vec3 in_color;
                out vec3 v_color;
                void main() {
                    gl_Position = vec4(in_uv * 2.0 - 1.0, 0.0, 1.0);
                    v_color = in_color;
                }
            """,
            fragment_shader="""
                #version 330
                in vec3 v_color;
                out vec4 f_color;
                void main() {
                    f_color = vec4(v_color, 1.0);
                }
            """,
        )
        vbo = ctx.buffer(v_data)
        ibo = ctx.buffer(i_data)
        vao = ctx.vertex_array(prog, [(vbo, "2f 3f", "in_uv", "in_color")], index_buffer=ibo)
        tex = ctx.texture((size, size), 4)
        fbo = ctx.framebuffer(color_attachments=[tex])
        fbo.use()
        ctx.viewport = (0, 0, size, size)
        ctx.clear(0.0, 0.0, 0.0, 0.0)
        vao.render(moderngl.TRIANGLES)

        raw = fbo.read(components=4)
        rgba = np.frombuffer(raw, dtype=np.uint8).reshape((size, size, 4))
        rgba = np.flipud(rgba)
        rgba = _dilate_rgba_seams(rgba)
        atlas_img = Image.fromarray(rgba[:, :, :3], mode="RGB")

        fbo.release()
        tex.release()
        vao.release()
        ibo.release()
        vbo.release()
        prog.release()

        material = trimesh.visual.material.PBRMaterial(
            baseColorTexture=atlas_img,
            metallicFactor=0.05,
            roughnessFactor=0.65,
        )
        visual = trimesh.visual.TextureVisuals(uv=uvs.astype(np.float32), material=material)
        baked = trimesh.Trimesh(
            vertices=verts[vmapping],
            faces=indices,
            visual=visual,
            process=False,
        )
        logger.info("Baked %dx%d UV texture atlas via xatlas + moderngl (%d UV vertices)", size, size, len(uvs))
        return baked
    except Exception as exc:
        logger.warning("UV texture baking failed (%s); falling back to vertex colors", exc)
        return None
    finally:
        if ctx is not None:
            try:
                ctx.release()
            except Exception:
                pass


def _export_glb_with_texture(mesh: Any, path: Path, texture_resolution: int, source_image: Any | None) -> bytes:
    """Export GLB with baked UV texture atlas (1024px default), falling back to vertex colors."""
    try:
        # If mesh already has a texture material, export directly
        if hasattr(mesh, "visual") and hasattr(mesh.visual, "material"):
            mat = mesh.visual.material
            if hasattr(mat, "image") and mat.image is not None:
                mesh.export(str(path))
                return path.read_bytes()

        baked = _bake_uv_texture(mesh, texture_resolution=texture_resolution or 1024)
        if baked is not None:
            baked.export(str(path))
            return path.read_bytes()

        # Vertex colors fallback: export directly — Three.js reads COLOR_0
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


def _decimate_lod_glb(
    mesh: Any,
    face_ratio: float,
    path: Path,
    texture_resolution: int,
    source_image: Any | None,
) -> bytes | None:
    """Create a decimated LOD GLB using trimesh quadric decimation (fast-simplification).

    Returns None if decimation fails or produces a degenerate mesh, so LODs are
    safely skipped while keeping the full-resolution GLB.
    """
    try:
        faces = getattr(mesh, "faces", None)
        if faces is None or len(faces) < 12:
            return None
        target_faces = max(4, int(round(len(faces) * face_ratio)))
        if target_faces >= len(faces):
            return None
        try:
            decimated = mesh.simplify_quadric_decimation(face_count=target_faces)
        except TypeError:
            decimated = mesh.simplify_quadric_decimation(1.0 - face_ratio)
        if getattr(decimated, "faces", None) is None or len(decimated.faces) < 4:
            return None
        data = _export_glb_with_texture(decimated, path, texture_resolution, source_image)
        if len(data) < 20 or data[:4] != b"glTF":
            return None
        return data
    except Exception as exc:
        logger.warning("LOD decimation (ratio=%.2f) skipped: %s", face_ratio, exc)
        return None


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
        lod_med_bytes = _decimate_lod_glb(mesh, 0.30, work / "model_med.glb", texture_resolution, rgb_img)
        lod_low_bytes = _decimate_lod_glb(mesh, 0.10, work / "model_low.glb", texture_resolution, rgb_img)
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
            lod_med_bytes=lod_med_bytes,
            lod_low_bytes=lod_low_bytes,
        )


class _null_ctx:
    """Minimal no-op context manager for CPU inference path."""
    def __enter__(self): return self
    def __exit__(self, *_): pass
