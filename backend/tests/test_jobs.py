import sys
from datetime import timedelta
from pathlib import Path
import uuid

from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "worker")]

from conftest import make_supabase_token
from app.main import create_app
from app.services.job_queue import claim_job, complete_job, enqueue, fail_job, heartbeat, now, recover_stale
from app.services.storage import LocalStorage
from nexorra_worker import run_job

USER_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
ASSET_ID = "11111111-1111-4111-8111-111111111111"


@pytest.fixture
def db(pg_pool):
    with pg_pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO assets (id, user_id, name, status, source_filenames, input_key, label, label_locked)
                VALUES (%s, %s, %s, 'uploaded', %s, %s, %s, false)
                """,
                (ASSET_ID, USER_ID, "mug.png", Jsonb(["mug.png"]), "inputs/a.png", "mug"),
            )
        conn.commit()
    return pg_pool


def test_claim_is_atomic_and_sets_running(db):
    enqueue(db, ASSET_ID)
    job = claim_job(db, "worker-a")
    assert job["status"] == "running"
    assert job["worker_id"] == "worker-a"
    assert job["stage"] == "removing_background"
    assert claim_job(db, "worker-b") is None


def test_heartbeat_updates_stage_and_percent(db):
    queued = enqueue(db, ASSET_ID)
    running = claim_job(db, "worker-a")
    updated = heartbeat(db, running["id"], "generating", 70, "worker-a")
    assert updated["stage"] == "generating"
    assert updated["percent"] == 70
    assert updated["status"] == "running"
    assert updated["id"] == queued["id"]


def _backdate_heartbeat(db, job_id, seconds: int = 400):
    if hasattr(db, "tables"):
        db.tables["jobs"][str(job_id)]["heartbeat_at"] = now() - timedelta(seconds=seconds)
    else:
        with db.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE jobs SET heartbeat_at = %s WHERE id = %s",
                    (now() - timedelta(seconds=seconds), str(job_id)),
                )
            conn.commit()


def test_stale_recovery_requeues_then_fails(db):
    job = enqueue(db, ASSET_ID)
    claim_job(db, "worker-a")
    _backdate_heartbeat(db, job["id"], 400)
    first = recover_stale(db)
    assert first[0]["status"] == "queued"
    assert first[0]["attempts"] == 1

    claim_job(db, "worker-b")
    _backdate_heartbeat(db, job["id"], 400)
    second = recover_stale(db)
    assert second[0]["status"] == "queued"
    assert second[0]["attempts"] == 2

    claim_job(db, "worker-c")
    _backdate_heartbeat(db, job["id"], 400)
    third = recover_stale(db)
    assert third[0]["status"] == "failed"
    assert "timed out" in third[0]["error"]
    assert third[0]["attempts"] == 3


def test_complete_and_fail_transitions(db):
    job = enqueue(db, ASSET_ID)
    claim_job(db, "worker-a")
    done = complete_job(db, job["id"])
    assert done["status"] == "done"
    assert done["percent"] == 100
    assert complete_job(db, job["id"]) is None

    other = enqueue(db, ASSET_ID)
    claim_job(db, "worker-a")
    failed = fail_job(db, other["id"], "TripoSR crashed", stage="generating")
    assert failed["status"] == "failed"
    assert failed["stage"] == "generating"
    assert failed["error"] == "TripoSR crashed"


def test_generate_returns_job_id_and_serves_glb(tmp_path, db):
    storage = LocalStorage(str(tmp_path))
    storage.put("inputs/a.png", b"\x89PNG\r\n")
    app = create_app(db=db, storage=storage)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {make_supabase_token(USER_ID)}"}

    created = client.post(f"/assets/{ASSET_ID}/generate", headers=headers)
    assert created.status_code == 200
    job_id = created.json()["job_id"]
    view = client.get(f"/jobs/{job_id}")
    assert view.status_code == 200
    assert view.json()["status"] == "queued"
    assert view.json()["percent"] == 0

    blocked = client.get(f"/assets/{ASSET_ID}/model", headers=headers)
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "NOT_READY"

    jid = str(uuid.UUID(job_id))
    claim_job(db, "mock")
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM jobs WHERE id = %s", (jid,))
            job = cur.fetchone()
    uploaded = {}

    def upload(name, data):
        uploaded[name] = data
        storage.put(f"assets/{ASSET_ID}/outputs/{name}", data)

    run_job(db, job, b"\x89PNG\r\n", upload, tmp_path / "work", pipeline="mock")
    assert set(uploaded) == {"mask.png", "model.glb", "model.obj", "model.stl", "confidence.bin"}
    finished = client.get(f"/jobs/{job_id}").json()
    assert finished["status"] == "done"
    assert finished["stage"] == "uploading"
    body = client.get(f"/assets/{ASSET_ID}/model", headers=headers)
    assert body.status_code == 200
    glb_bytes = body.content
    assert glb_bytes[:4] == b"glTF"
    import json as _json
    import struct as _struct

    magic, version, total_length = _struct.unpack_from("<4sII", glb_bytes, 0)
    assert magic == b"glTF"
    assert version == 2
    assert total_length == len(glb_bytes)
    json_len, json_type = _struct.unpack_from("<II", glb_bytes, 12)
    assert json_type == 0x4E4F534A
    gltf = _json.loads(glb_bytes[20 : 20 + json_len].decode("utf-8"))
    assert len(gltf["meshes"]) == 1
    assert len(gltf["meshes"][0]["primitives"]) == 1
    conf = client.get(f"/assets/{ASSET_ID}/confidence", headers=headers)
    assert conf.status_code == 200
    assert len(conf.content) == 12
