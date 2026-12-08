import io
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend")]

from conftest import make_supabase_token
from app.main import create_app
from app.services.storage import LocalStorage

USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def _png_bytes(w: int = 200, h: int = 200) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (100, 140, 180)).save(buf, format="PNG")
    return buf.getvalue()


def _setup(tmp_path, pg_pool):
    storage = LocalStorage(str(tmp_path))
    app = create_app(db=pg_pool, storage=storage)
    client = TestClient(app)
    headers_a = {"Authorization": f"Bearer {make_supabase_token(USER_A, 'a@nexorra.local')}"}
    headers_b = {"Authorization": f"Bearer {make_supabase_token(USER_B, 'b@nexorra.local')}"}

    pid = client.post("/projects", json={"name": "Delete Test"}, headers=headers_a).json()["id"]
    res = client.post(
        f"/projects/{pid}/assets",
        headers=headers_a,
        files=[("files", ("obj.png", _png_bytes(), "image/png"))],
    )
    assert res.status_code == 200
    aid = res.json()["assets"][0]["id"]
    storage.put(f"assets/{aid}/outputs/model.glb", b"glb-bytes")
    storage.put(f"assets/{aid}/outputs/model.obj", b"obj-bytes")
    return client, storage, headers_a, headers_b, pid, aid


def test_delete_asset_owner_and_non_owner(tmp_path, pg_pool):
    client, storage, headers_a, headers_b, pid, aid = _setup(tmp_path, pg_pool)

    # Non-owner gets 404 and files remain
    assert client.delete(f"/assets/{aid}", headers=headers_b).status_code == 404
    assert storage.get(f"assets/{aid}/input") is not None
    assert storage.get(f"assets/{aid}/outputs/model.glb") is not None

    # Owner gets 204, row removed, and storage files removed
    res = client.delete(f"/assets/{aid}", headers=headers_a)
    assert res.status_code == 204
    assert storage.get(f"assets/{aid}/input") is None
    assert storage.get(f"assets/{aid}/outputs/model.glb") is None
    assert storage.get(f"assets/{aid}/outputs/model.obj") is None
    assert client.get(f"/assets/{aid}/quality", headers=headers_a).status_code == 404

    projects = client.get("/projects", headers=headers_a).json()
    target = next(p for p in projects if p["id"] == pid)
    assert aid not in target["asset_ids"]


def test_delete_project_owner_and_non_owner(tmp_path, pg_pool):
    client, storage, headers_a, headers_b, pid, aid = _setup(tmp_path, pg_pool)

    # Non-owner gets 404 and files remain
    assert client.delete(f"/projects/{pid}", headers=headers_b).status_code == 404
    assert storage.get(f"assets/{aid}/input") is not None
    assert storage.get(f"assets/{aid}/outputs/model.glb") is not None

    # Owner gets 204, project + asset rows removed, and storage files removed
    res = client.delete(f"/projects/{pid}", headers=headers_a)
    assert res.status_code == 204
    assert storage.get(f"assets/{aid}/input") is None
    assert storage.get(f"assets/{aid}/outputs/model.glb") is None
    assert client.get("/projects", headers=headers_a).json() == []
    assert client.get(f"/assets/{aid}/quality", headers=headers_a).status_code == 404
