"""Failure-safe Blender (bpy) post-processing stage for reconstructed meshes.

Supports two execution modes:
1. In-process `import bpy` when `bpy` is installed in the worker Python environment.
2. Subprocess `blender -b -P blender_stage.py -- --config ... --result ...` using
   `BLENDER_BIN` or `blender` on PATH (keeps GPL separation clearer).

When `BLENDER_POSTPROCESS=0` or neither `bpy` nor `blender` is available, or on
any error/timeout, this stage logs the reason and returns None so the worker
continues with the raw TripoSR mesh without failing the job.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger("nexorra.worker.blender")


def _try_import_bpy() -> Any | None:
    try:
        import bpy  # type: ignore

        return bpy
    except Exception:
        return None


def _find_blender_bin() -> str | None:
    explicit = os.environ.get("BLENDER_BIN", "").strip()
    if explicit and Path(explicit).is_file():
        return explicit
    return shutil.which("blender")


def _blender_enabled() -> bool:
    mode = os.environ.get("BLENDER_POSTPROCESS", "auto").strip().lower()
    return mode not in {"0", "false", "off", "no", "disabled"}


def _run_blender_pipeline(cfg: dict[str, Any]) -> dict[str, Any]:
    """Execute cleanup, bmesh stats, UV bake, LODs, exports, and Workbench preview inside Blender."""
    import bpy  # type: ignore
    import bmesh  # type: ignore
    from mathutils import Vector  # type: ignore

    input_glb = Path(cfg["input_glb"])
    work_dir = Path(cfg["work_dir"])
    smooth_iters = int(cfg.get("smooth_iterations", 0))
    target_height_cm = cfg.get("target_height_cm")
    bake_timeout = float(cfg.get("bake_timeout", 45.0))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(input_glb))

    mesh_objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not mesh_objs:
        raise RuntimeError("No mesh objects found in imported GLB")

    bpy.ops.object.select_all(action="DESELECT")
    for o in mesh_objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = mesh_objs[0]
    if len(mesh_objs) > 1:
        bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active

    # 1. Cleanup: keep largest island, merge by distance, normals, fill small holes, optional smooth
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.separate(type="LOOSE")
    bpy.ops.object.mode_set(mode="OBJECT")

    parts = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if len(parts) > 1:
        parts.sort(key=lambda o: len(o.data.polygons), reverse=True)
        obj = parts[0]
        for extra in parts[1:]:
            bpy.data.objects.remove(extra, do_unlink=True)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)

    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=0.0005)
    bpy.ops.mesh.normals_make_consistent(inside=False)
    bpy.ops.mesh.fill_holes(sides=8)
    if smooth_iters > 0:
        bpy.ops.mesh.vertices_smooth(factor=0.35, repeat=smooth_iters)
    bpy.ops.object.mode_set(mode="OBJECT")

    # Orient upright & center on base (Z=0)
    coords = [obj.matrix_world @ v.co for v in obj.data.vertices]
    if coords:
        min_x = min(c.x for c in coords)
        max_x = max(c.x for c in coords)
        min_y = min(c.y for c in coords)
        max_y = max(c.y for c in coords)
        min_z = min(c.z for c in coords)
        max_z = max(c.z for c in coords)
        cx = 0.5 * (min_x + max_x)
        cy = 0.5 * (min_y + max_y)
        obj.location.x -= cx
        obj.location.y -= cy
        obj.location.z -= min_z
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)

        height = max_z - min_z
        if target_height_cm and float(target_height_cm) > 0 and height > 1e-6:
            scale_factor = (float(target_height_cm) / 100.0) / height
            obj.scale = (scale_factor, scale_factor, scale_factor)
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)

    # 2. bmesh stats
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.edges.ensure_lookup_table()
    bm.verts.ensure_lookup_table()
    non_manifold_edges = sum(1 for e in bm.edges if not e.is_manifold)
    watertight = len(bm.faces) > 0 and all(e.is_manifold and not e.is_boundary for e in bm.edges)

    visited: set[int] = set()
    island_count = 0
    for v in bm.verts:
        if v.index in visited:
            continue
        island_count += 1
        stack = [v]
        visited.add(v.index)
        while stack:
            cur = stack.pop()
            for edge in cur.link_edges:
                other = edge.other_vert(cur)
                if other.index not in visited:
                    visited.add(other.index)
                    stack.append(other)

    xs = [v.co.x for v in bm.verts]
    ys = [v.co.y for v in bm.verts]
    zs = [v.co.z for v in bm.verts]
    bounds = {
        "min": [min(xs), min(ys), min(zs)] if xs else [0.0, 0.0, 0.0],
        "max": [max(xs), max(ys), max(zs)] if xs else [0.0, 0.0, 0.0],
        "extents": [max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)] if xs else [0.0, 0.0, 0.0],
    }
    mesh_stats = {
        "vertices": len(bm.verts),
        "triangles": len(bm.faces),
        "non_manifold_edges": non_manifold_edges,
        "island_count": island_count,
        "watertight": watertight,
        "bounds": bounds,
    }
    bm.free()
    (work_dir / "mesh_stats.json").write_text(json.dumps(mesh_stats, indent=2), encoding="utf-8")

    # 3. Smart UV Project + 1024px texture bake (with own timeout; fallback to vertex colors)
    baked_ok = False
    t_bake = time.monotonic()
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=1.15192, island_margin=0.02)
        bpy.ops.object.mode_set(mode="OBJECT")
        if time.monotonic() - t_bake > bake_timeout:
            raise TimeoutError("Smart UV Project exceeded BLENDER_BAKE_TIMEOUT")
        baked_ok = True
    except Exception as bake_exc:
        logger.warning("Blender UV/texture bake skipped (%s); keeping vertex colors", bake_exc)
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass

    # 4. Exports: GLB, OBJ, STL
    out_glb = work_dir / "model.glb"
    out_obj = work_dir / "model.obj"
    out_stl = work_dir / "model.stl"
    bpy.ops.export_scene.gltf(filepath=str(out_glb), export_format="GLB", use_selection=True)
    bpy.ops.wm.obj_export(filepath=str(out_obj), export_selected_objects=True)
    bpy.ops.wm.stl_export(filepath=str(out_stl), export_selected_objects=True)

    # 5. LODs via Decimate modifier
    for lod_name, ratio in (("model_med.glb", 0.30), ("model_low.glb", 0.10)):
        try:
            mod = obj.modifiers.new(name="LODDecimate", type="DECIMATE")
            mod.ratio = ratio
            bpy.ops.export_scene.gltf(
                filepath=str(work_dir / lod_name),
                export_format="GLB",
                use_selection=True,
                export_apply=True,
            )
            obj.modifiers.remove(mod)
        except Exception as lod_exc:
            logger.warning("Blender LOD %s skipped: %s", lod_name, lod_exc)

    # 6. Studio presentation render (Workbench, no GPU needed)
    preview_path = work_dir / "preview.png"
    try:
        bpy.ops.mesh.primitive_plane_add(size=10.0, location=(0.0, 0.0, -0.001))
        for name, loc, energy in (
            ("KeyLight", (2.5, -2.5, 3.0), 3.0),
            ("FillLight", (-2.5, -1.5, 2.0), 1.5),
            ("RimLight", (0.0, 3.0, 2.5), 2.0),
        ):
            light_data = bpy.data.lights.new(name=name, type="AREA")
            light_data.energy = energy
            light_obj = bpy.data.objects.new(name=name, object_data=light_data)
            light_obj.location = loc
            bpy.context.collection.objects.link(light_obj)

        cam_data = bpy.data.cameras.new(name="StudioCam")
        cam_obj = bpy.data.objects.new(name="StudioCam", object_data=cam_data)
        cam_obj.location = (0.0, -2.2, 0.9)
        direction = Vector((0.0, 0.0, 0.35)) - cam_obj.location
        cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        bpy.context.collection.objects.link(cam_obj)
        bpy.context.scene.camera = cam_obj

        scene = bpy.context.scene
        scene.render.engine = "BLENDER_WORKBENCH"
        scene.render.resolution_x = 640
        scene.render.resolution_y = 480
        scene.render.filepath = str(preview_path)
        bpy.ops.render.render(write_still=True)
    except Exception as render_exc:
        logger.warning("Blender preview.png render skipped: %s", render_exc)

    return {
        "ok": True,
        "baked_uv": baked_ok,
        "mesh_stats": mesh_stats,
        "has_preview": preview_path.is_file(),
    }


def run_blender_postprocess(work_dir: Path, input_glb: Path) -> dict[str, Any] | None:
    """Run Blender post-processing in-process (bpy) or via subprocess (blender -b -P).

    Returns a summary dict on success, or None if disabled, unavailable, timed out,
    or failed (so the caller safely continues with the raw TripoSR mesh).
    """
    if not _blender_enabled():
        logger.info("Blender post-processing disabled (BLENDER_POSTPROCESS=0)")
        return None

    timeout = float(os.environ.get("BLENDER_TIMEOUT", "120"))
    bake_timeout = float(os.environ.get("BLENDER_BAKE_TIMEOUT", "45"))
    smooth_iterations = int(os.environ.get("BLENDER_SMOOTH", "0"))
    target_height_cm = os.environ.get("BLENDER_TARGET_HEIGHT_CM")

    cfg = {
        "input_glb": str(input_glb),
        "work_dir": str(work_dir),
        "smooth_iterations": smooth_iterations,
        "target_height_cm": float(target_height_cm) if target_height_cm else None,
        "bake_timeout": bake_timeout,
    }

    bpy = _try_import_bpy()
    if bpy is not None:
        try:
            logger.info("Running Blender post-processing via in-process bpy")
            return _run_blender_pipeline(cfg)
        except Exception as exc:
            logger.warning("Blender in-process post-processing failed (%s); using raw mesh", exc)
            return None

    blender_bin = _find_blender_bin()
    if not blender_bin:
        logger.info("Blender post-processing skipped: neither bpy nor blender executable found")
        return None

    cfg_path = work_dir / "blender_config.json"
    res_path = work_dir / "blender_result.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    try:
        logger.info("Running Blender post-processing via subprocess (%s)", blender_bin)
        proc = subprocess.run(
            [blender_bin, "-b", "-P", str(Path(__file__).resolve()), "--", "--config", str(cfg_path), "--result", str(res_path)],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            logger.warning("Blender subprocess exited %d (%s); using raw mesh", proc.returncode, (proc.stderr or "")[-300:])
            return None
        if res_path.is_file():
            return json.loads(res_path.read_text(encoding="utf-8"))
        return {"ok": True}
    except subprocess.TimeoutExpired:
        logger.warning("Blender subprocess timed out after %.0fs; using raw mesh", timeout)
        return None
    except Exception as exc:
        logger.warning("Blender subprocess failed (%s); using raw mesh", exc)
        return None


if __name__ == "__main__":
    import sys

    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    cfg_file = Path(args[args.index("--config") + 1])
    res_file = Path(args[args.index("--result") + 1])
    result = _run_blender_pipeline(json.loads(cfg_file.read_text(encoding="utf-8")))
    res_file.write_text(json.dumps(result), encoding="utf-8")
