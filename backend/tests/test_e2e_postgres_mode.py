import io
import sys
from pathlib import Path
import uuid

from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
WORKER_DIR = ROOT / "worker"
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from app.db import select_database_url
from app.main import create_app
from app.services.job_queue import claim_job
from app.services.storage import LocalStorage
from nexorra_worker import run_job


def _jpg_bytes(w: int, h: int) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (90, 140, 190)).save(buf, format="JPEG")
    return buf.getvalue()


def test_e2e_postgres_mode_with_mock_worker_and_exports(tmp_path, monkeypatch, pg_pool):
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres.proj:pw@aws-0-us-east-1.pooler.supabase.com:6543/postgres")
    assert select_database_url().startswith("postgresql://")

    storage = LocalStorage(str(tmp_path))
    app = create_app(db=pg_pool, storage=storage)
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"ok": True, "db": "postgres"}

    token = client.post(
        "/auth/signup",
        json={"name": "Supabase E2E", "email": "supabase@nexorra.local", "password": "Password123!"},
    ).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    pid = client.post("/projects", json={"name": "Supabase Project"}, headers=headers).json()["id"]
    upload_res = client.post(
        f"/projects/{pid}/assets",
        headers=headers,
        files=[("files", ("Thor 2.jpg", _jpg_bytes(480, 639), "image/jpeg"))],
    )
    assert upload_res.status_code == 200
    asset_id = upload_res.json()["assets"][0]["id"]

    job_id = client.post(f"/assets/{asset_id}/generate", headers=headers).json()["job_id"]
    claimed = claim_job(pg_pool, "mock-supabase")
    assert str(claimed["id"]) == job_id

    def upload(name: str, data: bytes):
        storage.put(f"assets/{asset_id}/outputs/{name}", data)

    jid = str(uuid.UUID(job_id))
    with pg_pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM jobs WHERE id = %s", (jid,))
            job = cur.fetchone()
    run_job(pg_pool, job, _jpg_bytes(480, 639), upload, tmp_path / "work", pipeline="mock")

    job_view = client.get(f"/jobs/{job_id}", headers=headers).json()
    assert job_view["status"] == "done"
    assert job_view["percent"] == 100

    glb = client.get(f"/assets/{asset_id}/model", headers=headers)
    obj = client.get(f"/assets/{asset_id}/export/model.obj", headers=headers)
    stl = client.get(f"/assets/{asset_id}/export/model.stl", headers=headers)
    conf = client.get(f"/assets/{asset_id}/confidence", headers=headers)
    assert glb.status_code == 200 and glb.content.startswith(b"glTF")
    assert obj.status_code == 200 and b"v " in obj.content
    assert stl.status_code == 200 and stl.content.startswith(b"solid ")
    assert conf.status_code == 200 and len(conf.content) > 0 and len(conf.content) % 4 == 0
