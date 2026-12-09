"""Measurable reconstruction quality evaluation and benchmarking for GLB outputs."""

from __future__ import annotations

import io
import json
import math
import struct
from typing import Any


def parse_glb_metrics(glb_bytes: bytes) -> dict[str, Any]:
    """Parse glTF 2.0 binary (GLB) header, JSON, and bounds without external mesh libraries."""
    if len(glb_bytes) < 20 or glb_bytes[:4] != b"glTF":
        raise ValueError("Invalid GLB header: missing glTF magic bytes")
    _magic, version, total_length = struct.unpack_from("<4sII", glb_bytes, 0)
    if version != 2 or total_length != len(glb_bytes):
        raise ValueError(f"Invalid GLB metadata: version={version}, length={total_length} != {len(glb_bytes)}")

    json_len, json_type = struct.unpack_from("<II", glb_bytes, 12)
    if json_type != 0x4E4F534A:
        raise ValueError("Missing GLB JSON chunk")
    gltf = json.loads(glb_bytes[20 : 20 + json_len].decode("utf-8"))

    meshes = gltf.get("meshes") or []
    accessors = gltf.get("accessors") or []
    materials = gltf.get("materials") or []
    textures = gltf.get("textures") or []

    vertex_count = 0
    triangle_count = 0
    has_vertex_colors = False
    pos_min: list[float] | None = None
    pos_max: list[float] | None = None

    for mesh in meshes:
        for prim in mesh.get("primitives") or []:
            attrs = prim.get("attributes") or {}
            if "COLOR_0" in attrs:
                has_vertex_colors = True
            pos_idx = attrs.get("POSITION")
            if isinstance(pos_idx, int) and 0 <= pos_idx < len(accessors):
                acc = accessors[pos_idx]
                vertex_count += int(acc.get("count", 0))
                if isinstance(acc.get("min"), list) and len(acc["min"]) == 3:
                    pmin = [float(x) for x in acc["min"]]
                    pos_min = pmin if pos_min is None else [min(a, b) for a, b in zip(pos_min, pmin)]
                if isinstance(acc.get("max"), list) and len(acc["max"]) == 3:
                    pmax = [float(x) for x in acc["max"]]
                    pos_max = pmax if pos_max is None else [max(a, b) for a, b in zip(pos_max, pmax)]

            idx_acc = prim.get("indices")
            if isinstance(idx_acc, int) and 0 <= idx_acc < len(accessors):
                triangle_count += int(accessors[idx_acc].get("count", 0)) // 3
            elif isinstance(pos_idx, int) and 0 <= pos_idx < len(accessors):
                triangle_count += int(accessors[pos_idx].get("count", 0)) // 3

    size = (
        [round(mx - mn, 4) for mn, mx in zip(pos_min, pos_max)]
        if pos_min is not None and pos_max is not None
        else [0.0, 0.0, 0.0]
    )
    return {
        "version": version,
        "byte_length": len(glb_bytes),
        "mesh_count": len(meshes),
        "vertex_count": vertex_count,
        "triangle_count": triangle_count,
        "has_vertex_colors": has_vertex_colors,
        "has_textures": len(textures) > 0,
        "material_count": len(materials),
        "bounding_min": pos_min,
        "bounding_max": pos_max,
        "bounding_size": size,
    }


def _mean_foreground_rgb(image_bytes: bytes) -> tuple[float, float, float] | None:
    try:
        from PIL import Image
    except ImportError:
        return None
    with Image.open(io.BytesIO(image_bytes)) as img:
        rgba = img.convert("RGBA")
        pixels = list(rgba.getdata())
    fg = [(r, g, b) for (r, g, b, a) in pixels if a > 128]
    if not fg:
        fg = [(r, g, b) for (r, g, b, _a) in pixels]
    if not fg:
        return None
    n = len(fg)
    return (
        round(sum(p[0] for p in fg) / n / 255.0, 4),
        round(sum(p[1] for p in fg) / n / 255.0, 4),
        round(sum(p[2] for p in fg) / n / 255.0, 4),
    )


def evaluate_reconstruction(
    glb_bytes: bytes,
    input_image_bytes: bytes | None = None,
    category: str = "object",
) -> dict[str, Any]:
    """Evaluate a GLB against measurable geometry, surface, color, and category checks."""
    metrics = parse_glb_metrics(glb_bytes)
    passed: list[str] = []
    warnings: list[str] = []
    failed: list[str] = []

    if metrics["mesh_count"] >= 1 and metrics["vertex_count"] >= 3 and metrics["triangle_count"] >= 1:
        passed.append(f"Mesh integrity OK ({metrics['vertex_count']} vertices, {metrics['triangle_count']} triangles).")
    else:
        failed.append("Mesh has no valid geometry primitives.")

    sx, sy, sz = metrics["bounding_size"]
    max_dim = max(sx, sy, sz)
    min_dim = min(sx, sy, sz)
    if max_dim > 1e-4:
        passed.append(f"Non-degenerate bounding extent ({sx:.3f} x {sy:.3f} x {sz:.3f}).")
        if min_dim / max_dim < 0.05:
            warnings.append("Mesh appears unusually flat along one axis; verify silhouette proportions.")
    else:
        failed.append("Degenerate zero-volume bounding box.")

    if metrics["has_textures"] or metrics["has_vertex_colors"]:
        passed.append(
            "Surface appearance present ("
            + ("PBR texture" if metrics["has_textures"] else "vertex colors")
            + ")."
        )
    else:
        warnings.append("No PBR texture or vertex colors detected in GLB.")

    cat = category.strip().lower()
    if cat in {"human", "character", "bottle", "building"} and max_dim > 0 and sy < sx * 0.5:
        warnings.append(f"Category '{cat}' is typically upright, but Y extent ({sy:.3f}) is shorter than X ({sx:.3f}).")
    elif cat in {"vehicle"} and max_dim > 0 and max(sx, sz) <= sy:
        warnings.append("Vehicle length/width should normally exceed height.")

    fg_rgb = _mean_foreground_rgb(input_image_bytes) if input_image_bytes else None
    if fg_rgb is not None:
        metrics["input_mean_fg_rgb"] = list(fg_rgb)

    limitations = [
        "Single-view reconstruction cannot directly measure occluded back faces or deep interior cavities.",
    ]
    if not metrics["has_textures"] and metrics["has_vertex_colors"]:
        limitations.append("Model uses per-vertex colors rather than a baked UV texture atlas.")

    metrics["distance_check_finite"] = all(math.isfinite(v) for v in metrics["bounding_size"])
    return {
        "category": cat,
        "metrics": metrics,
        "passed": passed,
        "warnings": warnings,
        "failed": failed,
        "limitations": limitations,
    }
