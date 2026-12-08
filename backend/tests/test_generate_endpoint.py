"""
Focused test: POST /assets/{asset_id}/generate returns 200 with a job_id,
and the job is immediately stored with status='queued'.
"""
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend"), str(ROOT / "worker")]

from conftest import make_supabase_token
from app.main import create_app
from app.services.storage import LocalStorage

USER_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
ASSET_ID = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def db_with_asset(pg_pool):
    with pg_pool.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO assets (id, user_id, name, status, source_filenames, input_key, label, label_locked)
                VALUES (%s, %s, %s, 'uploaded', %s, %s, %s, false)
                """,
                (ASSET_ID, USER_ID, "cup.png", Jsonb(["cup.png"]), "inputs/cup.png", "cup"),
            )
        conn.commit()
    return pg_pool


def test_generate_returns_200_job_id_and_queued_status(tmp_path, db_with_asset):
    storage = LocalStorage(str(tmp_path))
    storage.put("inputs/cup.png", b"\x89PNG\r\n")
    app = create_app(db=db_with_asset, storage=storage)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {make_supabase_token(USER_ID)}"}

    resp = client.post(f"/assets/{ASSET_ID}/generate", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert "job_id" in data
    job_id = data["job_id"]
    assert job_id  # non-empty string

    job_resp = client.get(f"/jobs/{job_id}")
    assert job_resp.status_code == 200
    job = job_resp.json()
    assert job["status"] == "queued"
    assert job["percent"] == 0
