"""Export checks. OBJ/STL text is enough; binary GLB falls back to stored triangle counts."""

import json
import struct

UNITY_TRIANGLE_BUDGET = 100_000
UNREAL_TRIANGLE_BUDGET = 250_000


def parse_glb_summary(glb_bytes: bytes) -> dict:
    """Inspect a GLB header and JSON chunk for vertex/triangle counts and texture presence."""
    if len(glb_bytes) < 20 or glb_bytes[:4] != b"glTF":
        raise ValueError("Invalid GLB bytes")
    _magic, version, total_len = struct.unpack_from("<4sII", glb_bytes, 0)
    json_len, json_type = struct.unpack_from("<II", glb_bytes, 12)
    if json_type != 0x4E4F534A:
        raise ValueError("Missing GLB JSON chunk")
    gltf = json.loads(glb_bytes[20 : 20 + json_len].decode("utf-8"))
    accessors = gltf.get("accessors") or []
    vertices = 0
    triangles = 0
    has_vertex_colors = False
    for mesh in gltf.get("meshes") or []:
        for prim in mesh.get("primitives") or []:
            attrs = prim.get("attributes") or {}
            if "COLOR_0" in attrs:
                has_vertex_colors = True
            p_idx = attrs.get("POSITION")
            if isinstance(p_idx, int) and 0 <= p_idx < len(accessors):
                vertices += int(accessors[p_idx].get("count", 0))
            i_idx = prim.get("indices")
            if isinstance(i_idx, int) and 0 <= i_idx < len(accessors):
                triangles += int(accessors[i_idx].get("count", 0)) // 3
            elif isinstance(p_idx, int) and 0 <= p_idx < len(accessors):
                triangles += int(accessors[p_idx].get("count", 0)) // 3
    return {
        "version": version,
        "byte_length": total_len,
        "vertices": vertices,
        "triangles": triangles,
        "has_textures": bool(gltf.get("textures")),
        "has_vertex_colors": has_vertex_colors,
    }


def parse_obj(text: str) -> tuple[int, int, bool]:
    verts = 0
    faces = []
    for line in text.splitlines():
        if line.startswith("v "):
            verts += 1
        elif line.startswith("f "):
            idx = []
            for part in line.split()[1:]:
                idx.append(int(part.split("/")[0]))
            if len(idx) >= 3:
                for i in range(1, len(idx) - 1):
                    faces.append((idx[0], idx[i], idx[i + 1]))
    edges: dict[tuple[int, int], int] = {}
    for a, b, c in faces:
        for u, v in ((a, b), (b, c), (c, a)):
            key = (u, v) if u < v else (v, u)
            edges[key] = edges.get(key, 0) + 1
    watertight = bool(faces) and all(count == 2 for count in edges.values())
    return verts, len(faces), watertight


def export_checks(obj_text: str | None, stl_bytes: bytes | None, units: str = "cm") -> list[dict]:
    notes = []
    triangles = 0
    watertight = False
    if obj_text:
        _verts, triangles, watertight = parse_obj(obj_text)
    if watertight:
        notes.append({"level": "pass", "target": "print", "text": "Mesh looks watertight (every edge is shared by two triangles)."})
    else:
        notes.append({"level": "warning", "target": "print", "text": "Not watertight. A slicer may refuse this mesh or fill holes on its own."})
    if triangles <= UNITY_TRIANGLE_BUDGET:
        notes.append({"level": "pass", "target": "unity", "text": f"{triangles} triangles, inside the Unity budget of {UNITY_TRIANGLE_BUDGET}."})
    else:
        notes.append({"level": "warning", "target": "unity", "text": f"{triangles} triangles exceeds the Unity budget of {UNITY_TRIANGLE_BUDGET}."})
    if triangles <= UNREAL_TRIANGLE_BUDGET:
        notes.append({"level": "pass", "target": "unreal", "text": f"{triangles} triangles, inside the Unreal budget of {UNREAL_TRIANGLE_BUDGET}."})
    else:
        notes.append({"level": "warning", "target": "unreal", "text": f"{triangles} triangles exceeds the Unreal budget of {UNREAL_TRIANGLE_BUDGET}."})
    if stl_bytes is not None:
        if units not in {"mm", "cm", "in"}:
            notes.append({"level": "warning", "target": "stl", "text": "STL has no unit field. Set mm, cm, or in before printing."})
        else:
            notes.append({"level": "pass", "target": "stl", "text": f"STL is unitless on disk. This project is tagged as {units}."})
    notes.append({"level": "warning", "target": "ar", "text": "Scale is an estimate. Measure the real object before AR placement."})
    return notes
