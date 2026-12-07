import sys
from datetime import timedelta
from pathlib import Path

import mongomock
import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "worker")]

from app.main import create_app
from app.services.job_queue import claim_job, complete_job, enqueue, fail_job, heartbeat, now, recover_stale
from app.services.storage import LocalStorage
from nexorra_worker import run_job


@pytest.fixture
def db():
    client = mongomock.MongoClient()
    database = client["nexorra"]
    database.assets.insert_one({"_id": "asset-1", "label_locked": False, "label": "mug", "input_key": "inputs/a.png"})
    return database


def test_claim_is_atomic_and_sets_running(db):
    enqueue(db, "asset-1")
    job = claim_job(db, "worker-a")
    assert job["status"] == "running"
    assert job["worker_id"] == "worker-a"
    assert job["stage"] == "removing_background"
    assert claim_job(db, "worker-b") is None


def test_heartbeat_updates_stage_and_percent(db):
    queued = enqueue(db, "asset-1")
    running = claim_job(db, "worker-a")
    updated = heartbeat(db, running["_id"], "generating", 70, "worker-a")
    assert updated["stage"] == "generating"
    assert updated["percent"] == 70
    assert updated["status"] == "running"
    assert updated["_id"] == queued["_id"]


def test_stale_recovery_requeues_then_fails(db):
    job = enqueue(db, "asset-1")
    claim_job(db, "worker-a")
    db.jobs.update_one({"_id": job["_id"]}, {"$set": {"heartbeat": now() - timedelta(seconds=400), "retries": 0}})
    first = recover_stale(db)
    assert first[0]["status"] == "queued"
    assert first[0]["retries"] == 1

    claim_job(db, "worker-b")
    db.jobs.update_one({"_id": job["_id"]}, {"$set": {"heartbeat": now() - timedelta(seconds=400)}})
    second = recover_stale(db)
    assert second[0]["status"] == "queued"
    assert second[0]["retries"] == 2

    claim_job(db, "worker-c")
    db.jobs.update_one({"_id": job["_id"]}, {"$set": {"heartbeat": now() - timedelta(seconds=400)}})
    third = recover_stale(db)
    assert third[0]["status"] == "failed"
    assert "timed out" in third[0]["error"]
    assert third[0]["retries"] == 3


def test_complete_and_fail_transitions(db):
    job = enqueue(db, "asset-1")
    claim_job(db, "worker-a")
    done = complete_job(db, job["_id"])
    assert done["status"] == "done"
    assert done["percent"] == 100
    assert complete_job(db, job["_id"]) is None

    other = enqueue(db, "asset-1")
    claim_job(db, "worker-a")
    failed = fail_job(db, other["_id"], "TripoSR crashed", stage="generating")
    assert failed["status"] == "failed"
    assert failed["stage"] == "generating"
    assert failed["error"] == "TripoSR crashed"


def test_generate_returns_job_id_and_serves_glb(tmp_path, db):
    storage = LocalStorage(str(tmp_path))
    storage.put("inputs/a.png", b"\x89PNG\r\n")
    app = create_app(db=db, storage=storage)
    client = TestClient(app)
    created = client.post("/assets/asset-1/generate")
    assert created.status_code == 200
    job_id = created.json()["job_id"]
    view = client.get(f"/jobs/{job_id}")
    assert view.status_code == 200
    assert view.json()["status"] == "queued"
    assert view.json()["percent"] == 0

    blocked = client.get("/assets/asset-1/model")
    assert blocked.status_code == 409
    assert blocked.json()["error"]["code"] == "NOT_READY"

    oid = ObjectId(job_id)
    claim_job(db, "mock")
    job = db.jobs.find_one({"_id": oid})
    uploaded = {}

    def upload(name, data):
        uploaded[name] = data
        storage.put(f"assets/asset-1/outputs/{name}", data)

    run_job(db, job, b"\x89PNG\r\n", upload, tmp_path / "work", pipeline="mock")
    assert set(uploaded) == {"mask.png", "model.glb", "model.obj", "model.stl", "confidence.bin"}
    finished = client.get(f"/jobs/{job_id}").json()
    assert finished["status"] == "done"
    assert finished["stage"] == "uploading"
    body = client.get("/assets/asset-1/model")
    assert body.status_code == 200
    assert body.content.startswith(b"glTF")
    conf = client.get("/assets/asset-1/confidence")
    assert conf.status_code == 200
    assert len(conf.content) == 12
