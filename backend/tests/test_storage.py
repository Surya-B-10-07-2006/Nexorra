import httpx
import pytest

from app.services.storage import LocalStorage, SupabaseStorage, select_storage


def test_select_storage_defaults_to_local(tmp_path):
    s = select_storage({"STORAGE_ROOT": str(tmp_path)})
    assert isinstance(s, LocalStorage)


def test_select_storage_supabase_requires_env():
    with pytest.raises(RuntimeError, match="SUPABASE_URL"):
        select_storage({"STORAGE_BACKEND": "supabase"})
    with pytest.raises(RuntimeError, match="SUPABASE_SERVICE_ROLE_KEY"):
        select_storage({"STORAGE_BACKEND": "supabase", "SUPABASE_URL": "https://proj.supabase.co"})


def test_supabase_storage_routes_photos_and_outputs_privately():
    store: dict[str, bytes] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "POST" and path.endswith("/bucket"):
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

    s.put("assets/123/input", b"png-bytes")
    s.put("assets/123/outputs/model.glb", b"glTF-bytes")

    assert "photos/assets/123/input" in store
    assert "outputs/assets/123/outputs/model.glb" in store
    assert s.get("assets/123/input") == b"png-bytes"
    assert s.get("assets/123/outputs/model.glb") == b"glTF-bytes"
    assert s.get("assets/123/outputs/missing.stl") is None
