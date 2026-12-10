import httpx
import pytest

from app.services.storage import LocalStorage, SupabaseStorage, select_storage


def test_select_storage_defaults_to_local(tmp_path):
    s = select_storage({"STORAGE_ROOT": str(tmp_path)})
    assert isinstance(s, LocalStorage)


def test_local_storage_default_root_is_repo_absolute(monkeypatch, tmp_path):
    from pathlib import Path

    monkeypatch.chdir(tmp_path)
    s = select_storage({})
    assert isinstance(s, LocalStorage)
    expected = Path(__file__).resolve().parents[2] / "backend" / "storage"
    assert s.root.is_absolute()
    assert s.root == expected


def test_select_storage_supabase_requires_env():
    with pytest.raises(RuntimeError, match="SUPABASE_URL"):
        select_storage({"STORAGE_BACKEND": "supabase"})
    with pytest.raises(RuntimeError, match="SUPABASE_SERVICE_ROLE_KEY"):
        select_storage({"STORAGE_BACKEND": "supabase", "SUPABASE_URL": "https://proj.supabase.co"})


def test_supabase_storage_routes_photos_and_outputs_privately():
    store: dict[str, bytes] = {}
    created_buckets: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path.endswith("/bucket"):
            import json
            created_buckets.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(201, json={"name": "ok"})
        if "/object/" in path:
            key = path.split("/object/", 1)[1]
            if request.method == "POST":
                store[key] = request.content
                return httpx.Response(200, json={"Key": key})
            if request.method == "GET":
                if key not in store:
                    return httpx.Response(404, json={"error": "not_found"})
                return httpx.Response(200, content=store[key])
        return httpx.Response(400)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    s = SupabaseStorage("https://proj.supabase.co", "service-role-key", client=client)
    s.ensure_buckets()
    assert {(b["name"], b["public"]) for b in created_buckets} == {("photos", False), ("outputs", False)}

    s.put("assets/123/input", b"png-bytes")
    s.put("assets/123/outputs/model.glb", b"glTF-bytes")

    assert "photos/assets/123/input" in store
    assert "outputs/assets/123/outputs/model.glb" in store
    assert s.get("assets/123/input") == b"png-bytes"
    assert s.get("assets/123/outputs/model.glb") == b"glTF-bytes"
    assert s.get("assets/123/outputs/missing.stl") is None


def test_assets_download_and_model_proxy_through_supabase_storage(pg_pool):
    import io
    import uuid
    from fastapi.testclient import TestClient
    from PIL import Image
    from conftest import make_supabase_token
    from app.main import create_app
    from app.services.job_queue import claim_job, complete_job

    store: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if "/object/" in path:
            key = path.split("/object/", 1)[1]
            if request.method == "POST":
                store[key] = request.content
                return httpx.Response(200, json={"Key": key})
            if request.method == "GET":
                if key not in store:
                    return httpx.Response(404, json={"error": "not_found"})
                return httpx.Response(200, content=store[key])
        return httpx.Response(400)

    storage = SupabaseStorage(
        "https://proj.supabase.co",
        "service-role-key",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    app = create_app(db=pg_pool, storage=storage)
    client = TestClient(app)
    uid = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    headers = {"Authorization": f"Bearer {make_supabase_token(uid, 's@nexorra.local')}"}

    pid = client.post("/projects", json={"name": "SB Storage"}, headers=headers).json()["id"]
    buf = io.BytesIO()
    Image.new("RGB", (256, 256), (200, 30, 30)).save(buf, format="PNG")
    aid = client.post(
        f"/projects/{pid}/assets",
        headers=headers,
        files=[("files", ("mug.png", buf.getvalue(), "image/png"))],
    ).json()["assets"][0]["id"]
    assert f"photos/assets/{aid}/input" in store

    job_id = client.post(f"/assets/{aid}/generate", headers=headers).json()["job_id"]
    claim_job(pg_pool, "sb-worker")
    storage.put(f"assets/{aid}/outputs/model.glb", b"glTF-sb")
    storage.put(f"assets/{aid}/outputs/model.stl", b"solid sb\nendsolid sb\n")
    storage.put(f"assets/{aid}/outputs/confidence.bin", b"\x00\x00\x80\x3f")
    complete_job(pg_pool, str(uuid.UUID(job_id)))

    assert client.get(f"/assets/{aid}/model", headers=headers).content == b"glTF-sb"
    assert client.get(f"/assets/{aid}/export/model.stl", headers=headers).content.startswith(b"solid ")
    assert len(client.get(f"/assets/{aid}/confidence", headers=headers).content) == 4
