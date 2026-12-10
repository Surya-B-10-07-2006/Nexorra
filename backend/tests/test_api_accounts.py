from datetime import timedelta
import struct
import sys
import zlib
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import httpx
from psycopg.types.json import Jsonb
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "worker")]

from conftest import make_supabase_token
from app.main import create_app
from app.services import auth as auth_svc
from app.services.meshops import export_checks, parse_obj
from app.services.storage import LocalStorage

USER_A = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
USER_B = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"


def png(w: int, h: int) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + (b"\x10\x20\x30" * w) for _ in range(h))
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


@pytest.fixture
def client(tmp_path, pg_pool):
    app = create_app(db=pg_pool, storage=LocalStorage(str(tmp_path)))
    return TestClient(app), pg_pool


def test_supabase_token_validation_cases(client):
    http, _ = client

    # Missing token -> 401
    assert http.get("/projects").status_code == 401
    assert http.get("/auth/me").status_code == 401

    # Valid token -> 200
    valid = make_supabase_token(USER_A, "ada@example.com")
    me = http.get("/auth/me", headers={"Authorization": f"Bearer {valid}"})
    assert me.status_code == 200
    assert me.json()["id"] == USER_A
    assert me.json()["email"] == "ada@example.com"

    # Expired token -> 401
    expired = make_supabase_token(USER_A, expires_delta=timedelta(minutes=-5))
    assert http.get("/projects", headers={"Authorization": f"Bearer {expired}"}).status_code == 401

    # Wrong audience -> 401
    wrong_aud = make_supabase_token(USER_A, aud="anon")
    assert http.get("/projects", headers={"Authorization": f"Bearer {wrong_aud}"}).status_code == 401

    # Bad signature -> 401
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    bad_sig = make_supabase_token(USER_A, private_key=other_key)
    assert http.get("/projects", headers={"Authorization": f"Bearer {bad_sig}"}).status_code == 401


def test_supabase_user_endpoint_fallback(client, monkeypatch):
    http, _ = client
    auth_svc.clear_jwks_cache()
    monkeypatch.setenv("SUPABASE_PUBLISHABLE_KEY", "sb_publishable_test")

    def fake_get(url: str, headers=None, **kwargs):
        req = httpx.Request("GET", url)
        if url.endswith("/.well-known/jwks.json"):
            raise httpx.ConnectError("jwks unreachable", request=req)
        if url.endswith("/auth/v1/user") and headers and headers.get("Authorization") == "Bearer fallback-tok":
            return httpx.Response(200, json={"id": USER_A, "email": "fb@example.com", "user_metadata": {"display_name": "FB"}}, request=req)
        return httpx.Response(401, json={"error": "invalid"}, request=req)

    monkeypatch.setattr(httpx, "get", fake_get)
    res = http.get("/auth/me", headers={"Authorization": "Bearer fallback-tok"})
    assert res.status_code == 200
    assert res.json()["id"] == USER_A
    assert res.json()["display_name"] == "FB"


def test_project_upload_ownership_and_rate_limit(client):
    http, db = client
    headers_a = {"Authorization": f"Bearer {make_supabase_token(USER_A, 'ada@example.com')}"}
    headers_b = {"Authorization": f"Bearer {make_supabase_token(USER_B, 'bea@example.com')}"}

    project = http.post("/projects", json={"name": "Mug"}, headers=headers_a)
    assert project.status_code == 200
    pid = project.json()["id"]

    files = [("files", ("a.png", png(512, 512), "image/png"))]
    uploaded = http.post(f"/projects/{pid}/assets", files=files, headers=headers_a)
    assert uploaded.status_code == 200, uploaded.text
    asset_id = uploaded.json()["assets"][0]["id"]

    quality = http.get(f"/assets/{asset_id}/quality", headers=headers_a)
    assert quality.json()["scores"]["resolution"] >= 25
    labeled = http.post(f"/assets/{asset_id}/label", json={"label": "ceramic mug"}, headers=headers_a)
    assert labeled.json()["label_locked"] is True

    # User B cannot read or modify User A's project or asset
    assert http.post(f"/projects/{pid}/assets", files=files, headers=headers_b).status_code == 404
    assert http.get(f"/assets/{asset_id}/quality", headers=headers_b).status_code == 404
    assert http.post(f"/assets/{asset_id}/label", json={"label": "hijack"}, headers=headers_b).status_code == 404
    assert http.post(f"/assets/{asset_id}/generate", headers=headers_b).status_code == 404

    for _ in range(8):
        assert http.post(f"/assets/{asset_id}/generate", headers=headers_a).status_code == 200
    limited = http.post(f"/assets/{asset_id}/generate", headers=headers_a)
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMIT"
    if hasattr(db, "tables"):
        assert any(j["request_id"] for j in db.tables["jobs"].values())
    else:
        with db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT request_id FROM jobs LIMIT 1")
                assert cur.fetchone()["request_id"]


def test_meshops_and_version(client):
    http, db = client
    headers = {"Authorization": f"Bearer {make_supabase_token(USER_A, 'ada@example.com')}"}
    obj = "o x\nv 0 0 0\nv 1 0 0\nv 0 1 0\nv 1 1 0\nf 1 2 3\nf 2 4 3\n"
    verts, tris, watertight = parse_obj(obj)
    assert verts == 4 and tris == 2 and watertight is False
    notes = export_checks(obj, b"solid x\nendsolid x\n", "mm")
    assert any(n["target"] == "unity" and n["level"] == "warning" for n in notes)

    loose_id = "22222222-2222-4222-8222-222222222222"
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO assets (id, user_id, name, status, source_filenames, input_key, label, label_locked)
                VALUES (%s, %s, %s, 'uploaded', %s, %s, 'object', false)
                """,
                (loose_id, USER_A, "a.png", Jsonb(["a.png"]), "inputs/a.png"),
            )
        conn.commit()
    http.app.state.storage.put(f"assets/{loose_id}/outputs/model.obj", obj.encode())
    http.app.state.storage.put(f"assets/{loose_id}/outputs/model.stl", b"solid x\nendsolid x\n")
    http.app.state.storage.put(f"assets/{loose_id}/outputs/model.glb", b"glTF-mesh")

    from app.services.job_queue import claim_job, complete_job, enqueue

    job = enqueue(db, loose_id, user_id=USER_A)
    claim_job(db, "w")
    complete_job(db, job["id"])
    check = http.get(f"/assets/{loose_id}/export-check", headers=headers)
    assert check.status_code == 200
    version = http.post(f"/assets/{loose_id}/versions", json={"tint": "#112233", "roughness": 0.4, "metalness": 0.1}, headers=headers)
    assert version.status_code == 200
    if hasattr(db, "tables"):
        assert len(db.tables["versions"]) == 1
    else:
        with db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS cnt FROM versions")
                assert cur.fetchone()["cnt"] == 1


def test_job_queue_rejects_invalid_ids(client):
    from app.services.job_queue import complete_job, fail_job, heartbeat

    _, db = client
    with pytest.raises(ValueError):
        heartbeat(db, {"$ne": None}, "stage", 10)
    with pytest.raises(ValueError):
        heartbeat(db, "00000000-0000-4000-8000-000000000001", "stage", 10, worker_id={"$ne": None})
    with pytest.raises(ValueError):
        complete_job(db, {"$ne": None})
    with pytest.raises(ValueError):
        fail_job(db, {"$gt": ""}, "err")


def test_storage_rejects_path_traversal(tmp_path):
    s = LocalStorage(str(tmp_path))
    for bad_key in [
        "../../etc/passwd",
        "/etc/passwd",
        "..%2f..%2fetc%2fpasswd",
        "foo/../../bar",
        "C:\\Windows\\System32\\cmd.exe",
    ]:
        with pytest.raises(ValueError):
            s.put(bad_key, b"data")
        with pytest.raises(ValueError):
            s.get(bad_key)
