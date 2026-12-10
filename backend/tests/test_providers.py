import io
import sys
import types
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
WORKER_DIR = ROOT / "worker"
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from conftest import make_supabase_token
from app.main import create_app
from app.services.job_queue import claim_job
from app.services.storage import LocalStorage
from nexorra_worker import _minimal_mock_glb, run_job, stage_generating
from providers import (
    DEFAULT_MODEL_BACKEND,
    GeneratedMesh,
    ImageTo3DProvider,
    TripoSRProvider,
    active_backend_name,
    get_provider,
    register_provider,
    registered_providers,
)

USER_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


class _StubProvider(ImageTo3DProvider):
    name = "stub3d"

    def __init__(self, should_fail: bool = False):
        self.should_fail = should_fail
        self.loaded = False

    def load(self):
        self.loaded = True
        return self

    def preprocess(self, image: bytes, bg_color=(127, 127, 127)):
        return image

    def export_glb(self, mesh, path: Path) -> bytes:
        data = _minimal_mock_glb()
        path.write_bytes(data)
        return data

    def generate(self, image: bytes, work: Path, bg_color=(127, 127, 127)) -> GeneratedMesh:
        self.load()
        if self.should_fail:
            raise RuntimeError("Simulated provider inference error")
        work.mkdir(parents=True, exist_ok=True)
        glb = self.export_glb(None, work / "model.glb")
        obj = b"o stub\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
        stl = b"solid stub\nendsolid stub\n"
        return GeneratedMesh(glb_bytes=glb, obj_bytes=obj, stl_bytes=stl, vertex_count=3)


def _sample_png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), (200, 30, 30)).save(buf, format="PNG")
    return buf.getvalue()


def test_default_backend_is_triposr(monkeypatch):
    monkeypatch.delenv("MODEL_BACKEND", raising=False)
    assert DEFAULT_MODEL_BACKEND == "triposr"
    assert active_backend_name() == "triposr"
    assert "triposr" in registered_providers()
    assert "sf3d" not in registered_providers()
    assert isinstance(get_provider("triposr"), TripoSRProvider)

    with pytest.raises(ValueError, match="Unsupported MODEL_BACKEND"):
        get_provider("nonexistent_model")


def test_stage_generating_uses_registered_mock_provider(monkeypatch, tmp_path: Path):
    class _WorkingStub(_StubProvider):
        pass

    register_provider("stub_ok", _WorkingStub)
    monkeypatch.setenv("MODEL_BACKEND", "stub_ok")

    glb, obj, stl = stage_generating(b"fake-rgba", tmp_path)
    assert glb[:4] == b"glTF"
    assert b"v 0 0 0" in obj
    assert b"solid stub" in stl


def test_run_job_gpu_with_mocked_provider_and_failure_handling(monkeypatch, tmp_path: Path, pg_pool):
    storage = LocalStorage(str(tmp_path / "storage"))
    app = create_app(db=pg_pool, storage=storage)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {make_supabase_token(USER_ID, 'p@nexorra.local')}"}

    pid = client.post("/projects", json={"name": "Provider Test"}, headers=headers).json()["id"]
    raw_png = _sample_png()

    # Fake rembg so gpu pipeline preprocess_image runs without onnxruntime
    rgba = Image.new("RGBA", (256, 256), (200, 30, 30, 255))
    buf = io.BytesIO()
    rgba.save(buf, format="PNG")
    fake_rembg = types.ModuleType("rembg")
    fake_rembg.remove = lambda _raw: buf.getvalue()
    monkeypatch.setitem(sys.modules, "rembg", fake_rembg)

    # 1) Success path with mocked provider
    up1 = client.post(
        f"/projects/{pid}/assets",
        headers=headers,
        files=[("files", ("mug.png", raw_png, "image/png"))],
    ).json()
    asset_id = up1["assets"][0]["id"]
    client.post(f"/assets/{asset_id}/label", json={"label": "mug"}, headers=headers)
    job_id = client.post(f"/assets/{asset_id}/generate", headers=headers).json()["job_id"]

    register_provider("stub_run_ok", _StubProvider)
    monkeypatch.setenv("MODEL_BACKEND", "stub_run_ok")
    job = claim_job(pg_pool, "test-worker")
    assert job is not None

    uploaded = {}

    def upload(name: str, data: bytes):
        uploaded[name] = data
        storage.put(f"assets/{asset_id}/outputs/{name}", data)

    run_job(pg_pool, job, raw_png, upload, tmp_path / "work1", pipeline="gpu")

    assert set(uploaded) >= {"mask.png", "model.glb", "model.obj", "model.stl", "confidence.bin"}
    assert uploaded["model.glb"][:4] == b"glTF"
    model_resp = client.get(f"/assets/{asset_id}/model", headers=headers)
    assert model_resp.status_code == 200 and model_resp.content[:4] == b"glTF"
    assert client.get(f"/jobs/{job_id}", headers=headers).json()["status"] == "done"

    # 2) Failure path with failing mocked provider
    class _FailingStub(_StubProvider):
        def __init__(self):
            super().__init__(should_fail=True)

    up2 = client.post(
        f"/projects/{pid}/assets",
        headers=headers,
        files=[("files", ("mug2.png", raw_png, "image/png"))],
    ).json()
    asset_id_2 = up2["assets"][0]["id"]
    client.post(f"/assets/{asset_id_2}/label", json={"label": "mug"}, headers=headers)
    job_id_2 = client.post(f"/assets/{asset_id_2}/generate", headers=headers).json()["job_id"]

    register_provider("stub_fail", _FailingStub)
    monkeypatch.setenv("MODEL_BACKEND", "stub_fail")
    job2 = claim_job(pg_pool, "test-worker")
    assert job2 is not None

    run_job(pg_pool, job2, raw_png, lambda _n, _d: None, tmp_path / "work2", pipeline="gpu")
    view2 = client.get(f"/jobs/{job_id_2}", headers=headers).json()
    assert view2["status"] == "failed"
    assert "Simulated provider inference error" in view2["error"]


def test_category_aware_preprocess_params():
    from nexorra_worker import preprocess_params_for_label

    assert preprocess_params_for_label("mug") == (0.85, "square")
    assert preprocess_params_for_label("chair") == (0.85, "square")
    assert preprocess_params_for_label("character") == (0.90, "tight")
    assert preprocess_params_for_label("figurine") == (0.90, "tight")
    assert preprocess_params_for_label("person") == (0.90, "tight")


def test_texture_baking_and_lod_fallbacks_never_fail(monkeypatch, tmp_path):
    from providers.triposr import _bake_uv_texture, _decimate_lod_glb, _export_glb_with_texture

    # Missing xatlas/moderngl must log and return None cleanly (fallback to vertex colors)
    monkeypatch.setitem(sys.modules, "moderngl", None)
    monkeypatch.setitem(sys.modules, "xatlas", None)

    class _FakeMesh:
        vertices = [[0, 0, 0], [1, 0, 0], [0, 1, 0]]
        faces = [[0, 1, 2]] * 16

        class visual:
            vertex_colors = [[255, 0, 0, 255]] * 3

        def simplify_quadric_decimation(self, *args, **kwargs):
            raise RuntimeError("fast-simplification not installed")

        def export(self, path):
            Path(path).write_bytes(_minimal_mock_glb())

    mesh = _FakeMesh()
    assert _bake_uv_texture(mesh, texture_resolution=1024) is None
    glb_bytes = _export_glb_with_texture(mesh, tmp_path / "model.glb", 1024, None)
    assert glb_bytes[:4] == b"glTF"
    # Decimation failure skips LODs cleanly without raising
    assert _decimate_lod_glb(mesh, 0.30, tmp_path / "model_med.glb", 1024, None) is None
    assert _decimate_lod_glb(mesh, 0.10, tmp_path / "model_low.glb", 1024, None) is None


def test_stage_confidence_uses_normals_and_foreground_mask():
    import json
    import struct
    from nexorra_worker import stage_confidence

    # Build a 2-triangle GLB:
    # Triangle 0: vertices 0..2 facing +Z (camera-facing)
    # Triangle 1: vertices 3..5 facing -Z (back-facing, inferred)
    positions = struct.pack(
        "<18f",
        0.0, 0.0, 0.1,  1.0, 0.0, 0.1,  0.0, 1.0, 0.1,
        0.0, 0.0, -0.1, 0.0, 1.0, -0.1, 1.0, 0.0, -0.1,
    )
    indices = struct.pack("<6H", 0, 1, 2, 3, 4, 5)
    bin_chunk = positions + indices
    while len(bin_chunk) % 4:
        bin_chunk += b"\x00"
    gltf = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin_chunk)}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": len(positions)},
            {"buffer": 0, "byteOffset": len(positions), "byteLength": len(indices)},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": 6, "type": "VEC3"},
            {"bufferView": 1, "componentType": 5123, "count": 6, "type": "SCALAR"},
        ],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
    }
    json_bytes = json.dumps(gltf).encode("utf-8")
    while len(json_bytes) % 4:
        json_bytes += b" "
    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_chunk)
    glb = (
        struct.pack("<4sII", b"glTF", 2, total_len)
        + struct.pack("<II", len(json_bytes), 0x4E4F534A)
        + json_bytes
        + struct.pack("<II", len(bin_chunk), 0x004E4942)
        + bin_chunk
    )

    # Full foreground mask -> front-facing vertices (0..2) are seen (1.0), back-facing (3..5) are inferred (0.0)
    fg_buf = io.BytesIO()
    Image.new("L", (64, 64), 255).save(fg_buf, format="PNG")
    vals = struct.unpack("<6f", stage_confidence(glb, cleaned_fg_mask=fg_buf.getvalue()))
    assert vals[:3] == (1.0, 1.0, 1.0)
    assert vals[3:] == (0.0, 0.0, 0.0)

    # Empty background mask -> nothing projects inside foreground, all inferred (0.0)
    bg_buf = io.BytesIO()
    Image.new("L", (64, 64), 0).save(bg_buf, format="PNG")
    vals_empty = struct.unpack("<6f", stage_confidence(glb, cleaned_fg_mask=bg_buf.getvalue()))
    assert vals_empty == (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)


def test_export_checks_rejects_coarse_or_degenerate_meshes():
    from app.services.meshops import export_checks

    # 1-triangle mesh must NOT pass print, unity, or unreal checks
    tiny_obj = "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
    checks = export_checks(tiny_obj, None, "cm")
    by_target = {c["target"]: c for c in checks}
    assert by_target["print"]["level"] == "warning"
    assert by_target["unity"]["level"] == "warning"
    assert by_target["unreal"]["level"] == "warning"

    # A closed grid / cylinder with >= 100 watertight triangles and plausible bounds passes
    # Build a closed 10-sided prism extruded over 6 rings (watertight: 120 side + 20 cap = 140 tris)
    import math

    lines = []
    rings = 7
    sides = 10
    for r in range(rings):
        z = (r / (rings - 1)) * 0.5
        for s in range(sides):
            ang = 2 * math.pi * s / sides
            lines.append(f"v {0.2 * math.cos(ang):.4f} {0.2 * math.sin(ang):.4f} {z:.4f}")
    # bottom & top centers
    lines.append("v 0 0 0")
    lines.append("v 0 0 0.5")
    bot_c = rings * sides + 1
    top_c = rings * sides + 2
    for r in range(rings - 1):
        for s in range(sides):
            s2 = (s + 1) % sides
            a = r * sides + s + 1
            b = r * sides + s2 + 1
            c = (r + 1) * sides + s + 1
            d = (r + 1) * sides + s2 + 1
            lines.append(f"f {a} {b} {d}")
            lines.append(f"f {a} {d} {c}")
    for s in range(sides):
        s2 = (s + 1) % sides
        lines.append(f"f {bot_c} {s2 + 1} {s + 1}")
        top_off = (rings - 1) * sides
        lines.append(f"f {top_c} {top_off + s + 1} {top_off + s2 + 1}")

    good_checks = export_checks("\n".join(lines), b"solid ok\n", "cm")
    good_by_target = {c["target"]: c for c in good_checks}
    assert good_by_target["print"]["level"] == "pass"
    assert good_by_target["unity"]["level"] == "pass"
    assert good_by_target["unreal"]["level"] == "pass"


def test_mock_pipeline_requires_env_flag(monkeypatch, tmp_path):
    from nexorra_worker import poll_forever, run_job

    monkeypatch.delenv("NEXORRA_ALLOW_MOCK", raising=False)
    with pytest.raises(RuntimeError, match="NEXORRA_ALLOW_MOCK=1"):
        run_job(None, {"id": "j1", "asset_id": "a1"}, b"", lambda *_: None, tmp_path, pipeline="mock")
    with pytest.raises(RuntimeError, match="NEXORRA_ALLOW_MOCK=1"):
        poll_forever(None, "w1", "http://127.0.0.1:8000", "tok", pipeline="mock", once=True)


def test_blender_stage_order_and_fallbacks(monkeypatch, tmp_path):
    import subprocess
    from app.services.job_state import STAGES
    from postprocess.blender_stage import run_blender_postprocess

    # Stage order: postprocessing sits between generating and confidence
    assert STAGES.index("generating") < STAGES.index("postprocessing") < STAGES.index("confidence")

    glb = tmp_path / "model.glb"
    glb.write_bytes(_minimal_mock_glb())

    # Disabled via env
    monkeypatch.setenv("BLENDER_POSTPROCESS", "0")
    assert run_blender_postprocess(tmp_path, glb) is None

    # Auto mode skips cleanly when neither bpy nor blender binary exists
    monkeypatch.setenv("BLENDER_POSTPROCESS", "auto")
    monkeypatch.setattr("postprocess.blender_stage._try_import_bpy", lambda: None)
    monkeypatch.setattr("postprocess.blender_stage._find_blender_bin", lambda: None)
    assert run_blender_postprocess(tmp_path, glb) is None

    # Subprocess error falls back cleanly without raising
    monkeypatch.setattr("postprocess.blender_stage._find_blender_bin", lambda: "blender")
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *a, **kw: subprocess.CompletedProcess(a[0], 1, "", "boom"),
    )
    assert run_blender_postprocess(tmp_path, glb) is None

    # Subprocess timeout falls back cleanly without raising
    def _raise_timeout(*a, **kw):
        raise subprocess.TimeoutExpired(a[0], 120)

    monkeypatch.setattr(subprocess, "run", _raise_timeout)
    assert run_blender_postprocess(tmp_path, glb) is None


def test_blender_integration_if_available(tmp_path):
    from postprocess.blender_stage import _find_blender_bin, _try_import_bpy, run_blender_postprocess

    if _try_import_bpy() is None and _find_blender_bin() is None:
        pytest.skip("Blender (bpy or blender binary) not installed")
    glb = tmp_path / "model.glb"
    glb.write_bytes(_minimal_mock_glb())
    res = run_blender_postprocess(tmp_path, glb)
    assert res is not None and res.get("ok") is True
