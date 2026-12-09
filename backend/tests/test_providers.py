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
    StableFast3DProvider,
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


def test_default_backend_is_triposr_and_sf3d_disabled(monkeypatch):
    monkeypatch.delenv("MODEL_BACKEND", raising=False)
    monkeypatch.delenv("SF3D_ENABLED", raising=False)
    assert DEFAULT_MODEL_BACKEND == "triposr"
    assert active_backend_name() == "triposr"
    assert set(registered_providers()) >= {"triposr", "sf3d"}
    assert isinstance(get_provider("triposr"), TripoSRProvider)

    with pytest.raises(RuntimeError, match="disabled"):
        get_provider("sf3d")

    monkeypatch.setenv("SF3D_ENABLED", "1")
    assert isinstance(get_provider("sf3d"), StableFast3DProvider)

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

    assert set(uploaded) == {"mask.png", "model.glb", "model.obj", "model.stl", "confidence.bin"}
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
