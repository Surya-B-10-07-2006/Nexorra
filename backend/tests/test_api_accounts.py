import secrets
import sys
import struct
import zlib
from pathlib import Path

from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "worker")]

from app.main import create_app
from app.services.meshops import export_checks, parse_obj
from app.services.storage import LocalStorage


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


@pytest.fixture
def test_password():
    return secrets.token_urlsafe(16)


def test_signup_project_upload_and_rate_limit(client, test_password):
    http, db = client
    signup = http.post("/auth/signup", json={"name": "Ada", "email": "ada@example.com", "password": test_password})
    assert signup.status_code == 200
    token = signup.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    project = http.post("/projects", json={"name": "Mug"}, headers=headers)
    assert project.status_code == 200
    pid = project.json()["id"]
    files = [("files", ("a.png", png(512, 512), "image/png"))]
    uploaded = http.post(f"/projects/{pid}/assets", files=files, headers=headers)
    assert uploaded.status_code == 200, uploaded.text
    asset_id = uploaded.json()["assets"][0]["id"]
    quality = http.get(f"/assets/{asset_id}/quality", headers=headers)
    assert quality.json()["scores"]["resolution"] >= 25
    labeled = http.post(f"/assets/{asset_id}/label", json={"label": "ceramic mug"}, headers=headers)
    assert labeled.json()["label_locked"] is True
    other = http.post("/auth/signup", json={"name": "Bea", "email": "bea@example.com", "password": test_password})
    denied = http.get(f"/assets/{asset_id}/quality", headers={"Authorization": "Bearer " + other.json()["token"]})
    assert denied.status_code == 404
    for _ in range(8):
        assert http.post(f"/assets/{asset_id}/generate", headers=headers).status_code == 200
    limited = http.post(f"/assets/{asset_id}/generate", headers=headers)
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
    obj = "o x\nv 0 0 0\nv 1 0 0\nv 0 1 0\nv 1 1 0\nf 1 2 3\nf 2 4 3\n"
    verts, tris, watertight = parse_obj(obj)
    assert verts == 4 and tris == 2 and watertight is False
    notes = export_checks(obj, b"solid x\nendsolid x\n", "mm")
    assert any(n["target"] == "unity" and n["level"] == "pass" for n in notes)

    loose_id = "22222222-2222-4222-8222-222222222222"
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO assets (id, name, status, source_filenames, input_key, label, label_locked)
                VALUES (%s, %s, 'uploaded', %s, %s, 'object', false)
                """,
                (loose_id, "a.png", Jsonb(["a.png"]), "inputs/a.png"),
            )
        conn.commit()
    http.app.state.storage.put(f"assets/{loose_id}/outputs/model.obj", obj.encode())
    http.app.state.storage.put(f"assets/{loose_id}/outputs/model.stl", b"solid x\nendsolid x\n")
    http.app.state.storage.put(f"assets/{loose_id}/outputs/model.glb", b"glTF-mesh")

    from app.services.job_queue import claim_job, complete_job, enqueue

    job = enqueue(db, loose_id)
    claim_job(db, "w")
    complete_job(db, job["id"])
    check = http.get(f"/assets/{loose_id}/export-check")
    assert check.status_code == 200
    version = http.post(f"/assets/{loose_id}/versions", json={"tint": "#112233", "roughness": 0.4, "metalness": 0.1})
    assert version.status_code == 200
    if hasattr(db, "tables"):
        assert len(db.tables["versions"]) == 1
    else:
        with db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS cnt FROM versions")
                assert cur.fetchone()["cnt"] == 1


def test_jwt_rejects_wrong_algorithm_or_key(client):
    import jwt as pyjwt

    http, _ = client
    wrong_key_token = pyjwt.encode({"sub": "user-1"}, "wrong-secret-key-at-least-32-bytes!", algorithm="HS256")
    assert http.get("/projects", headers={"Authorization": f"Bearer {wrong_key_token}"}).status_code == 401

    wrong_alg_token = pyjwt.encode({"sub": "user-1"}, "wrong-secret-key-at-least-32-bytes!", algorithm="HS384")
    assert http.get("/projects", headers={"Authorization": f"Bearer {wrong_alg_token}"}).status_code == 401

    none_alg_token = pyjwt.encode({"sub": "user-1"}, "", algorithm="none")
    assert http.get("/projects", headers={"Authorization": f"Bearer {none_alg_token}"}).status_code == 401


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
