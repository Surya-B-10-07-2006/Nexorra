from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import uuid

from cryptography.hazmat.primitives.asymmetric import rsa
import httpx
import jwt
from psycopg.types.json import Jsonb
import pytest

os.environ.setdefault("WORKER_TOKEN", "test-worker-token-that-is-at-least-32-chars-long")
os.environ.setdefault("DATABASE_URL", "postgresql://postgres:postgres@127.0.0.1:5432/nexorra")
os.environ.setdefault("SUPABASE_URL", "https://test-project.supabase.co")
os.environ.setdefault("NEXORRA_ALLOW_MOCK", "1")

_RSA_PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_RSA_PUBLIC_JWK = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(_RSA_PRIVATE_KEY.public_key()))
_RSA_PUBLIC_JWK["kid"] = "test-kid-1"
_RSA_PUBLIC_JWK["use"] = "sig"
_RSA_PUBLIC_JWK["alg"] = "RS256"
_TEST_JWKS = {"keys": [_RSA_PUBLIC_JWK]}


def make_supabase_token(
    user_id: str,
    email: str = "user@example.com",
    aud: str = "authenticated",
    expires_delta: timedelta = timedelta(hours=1),
    private_key=None,
    kid: str = "test-kid-1",
) -> str:
    payload = {
        "sub": str(user_id),
        "email": email,
        "aud": aud,
        "exp": datetime.now(timezone.utc) + expires_delta,
        "user_metadata": {"display_name": email.split("@")[0]},
    }
    return jwt.encode(
        payload,
        private_key or _RSA_PRIVATE_KEY,
        algorithm="RS256",
        headers={"kid": kid},
    )


@pytest.fixture(autouse=True)
def mock_supabase_jwks(monkeypatch):
    from app.services import auth as auth_svc

    auth_svc.clear_jwks_cache()

    def fake_get(url: str, **kwargs):
        req = httpx.Request("GET", url)
        if url.endswith("/.well-known/jwks.json"):
            return httpx.Response(200, json=_TEST_JWKS, request=req)
        return httpx.Response(401, json={"error": "unauthorized"}, request=req)

    monkeypatch.setattr(httpx, "get", fake_get)


def _unwrap(val):
    if isinstance(val, Jsonb):
        return val.obj
    return val


class _InMemoryCursor:
    def __init__(self, tables: dict[str, dict[str, dict]]):
        self._tables = tables
        self._rows: list[dict] = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql: str, params=()):
        q = " ".join(sql.split())
        p = [_unwrap(x) for x in (params or ())]
        self._rows = self._run(q, p)

    def fetchone(self):
        return dict(self._rows[0]) if self._rows else None

    def fetchall(self):
        return [dict(r) for r in self._rows]

    def _run(self, q: str, p: list) -> list[dict]:
        now = datetime.now(timezone.utc)

        # PROFILES
        if q.startswith("SELECT id, display_name, units FROM profiles WHERE id ="):
            r = self._tables["profiles"].get(str(p[0]))
            return [r] if r else []
        if q.startswith("SELECT units FROM profiles WHERE id ="):
            r = self._tables["profiles"].get(str(p[0]))
            return [{"units": r["units"]}] if r else []
        if q.startswith("INSERT INTO profiles "):
            pid, display_name, units = str(p[0]), p[1], p[2]
            row = {"id": pid, "display_name": display_name, "units": units, "created_at": now}
            self._tables["profiles"][pid] = row
            return [row]

        # PROJECTS
        if q.startswith("SELECT * FROM projects WHERE id ="):
            r = self._tables["projects"].get(str(p[0]))
            return [r] if r else []
        if q.startswith("INSERT INTO projects "):
            pid, uid, name, asset_ids = str(p[0]), str(p[1]), p[2], list(p[3])
            row = {"id": pid, "user_id": uid, "name": name, "asset_ids": asset_ids, "created_at": now}
            self._tables["projects"][pid] = row
            return [{"id": pid, "name": name}]
        if q.startswith("SELECT id, name, asset_ids FROM projects WHERE user_id ="):
            rows = [r for r in self._tables["projects"].values() if r["user_id"] == str(p[0])]
            rows.sort(key=lambda r: r["created_at"])
            return rows
        if q.startswith("UPDATE projects SET asset_ids = COALESCE( (SELECT"):
            aid, pid = str(p[0]), str(p[1])
            row = self._tables["projects"].get(pid)
            if row:
                row["asset_ids"] = [x for x in (row.get("asset_ids") or []) if x != aid]
            return []
        if q.startswith("UPDATE projects SET asset_ids ="):
            new_ids, pid = list(p[0]), str(p[1])
            row = self._tables["projects"].get(pid)
            if row:
                row["asset_ids"] = list(row.get("asset_ids") or []) + new_ids
            return []
        if q.startswith("DELETE FROM projects WHERE id ="):
            pid = str(p[0])
            self._tables["projects"].pop(pid, None)
            removed_aids = [aid for aid, a in self._tables["assets"].items() if a.get("project_id") == pid]
            for aid in removed_aids:
                self._tables["assets"].pop(aid, None)
                for jid in [j for j, row in self._tables["jobs"].items() if row.get("asset_id") == aid]:
                    self._tables["jobs"].pop(jid, None)
                for vid in [v for v, row in self._tables["versions"].items() if row.get("asset_id") == aid]:
                    self._tables["versions"].pop(vid, None)
            return []

        # ASSETS
        if q.startswith("INSERT INTO assets "):
            if len(p) == 9:
                aid, pid, uid, name, src_files, input_key, w, h, scores = p
                label = "object"
            elif len(p) == 6:
                aid, uid, name, src_files, input_key, label = p
                pid = w = h = scores = None
            elif len(p) == 5:
                aid, uid, name, src_files, input_key = p
                pid = w = h = scores = None
                label = "object"
            elif len(p) == 4:
                aid, name, src_files, input_key = p
                pid = uid = w = h = scores = None
                label = "object"
            else:
                raise ValueError(f"Unexpected INSERT INTO assets params: {len(p)}")
            row = {
                "id": str(aid),
                "project_id": str(pid) if pid else None,
                "user_id": str(uid) if uid else None,
                "name": name,
                "status": "uploaded",
                "source_filenames": list(src_files),
                "input_key": input_key,
                "width": w,
                "height": h,
                "scores": scores,
                "label": label,
                "label_locked": False,
                "label_confidence": None,
                "created_at": now,
                "updated_at": now,
            }
            self._tables["assets"][row["id"]] = row
            return []
        if q.startswith("SELECT id, user_id, project_id, input_key FROM assets WHERE id ="):
            r = self._tables["assets"].get(str(p[0]))
            return [r] if r else []
        if q.startswith("SELECT id, input_key FROM assets WHERE project_id ="):
            pid = str(p[0])
            return [
                {"id": r["id"], "input_key": r["input_key"]}
                for r in self._tables["assets"].values()
                if r.get("project_id") == pid
            ]
        if q.startswith("DELETE FROM assets WHERE id ="):
            aid = str(p[0])
            self._tables["assets"].pop(aid, None)
            for jid in [j for j, row in self._tables["jobs"].items() if row.get("asset_id") == aid]:
                self._tables["jobs"].pop(jid, None)
            for vid in [v for v, row in self._tables["versions"].items() if row.get("asset_id") == aid]:
                self._tables["versions"].pop(vid, None)
            return []
        if q.startswith("SELECT id, user_id, scores FROM assets WHERE id ="):
            r = self._tables["assets"].get(str(p[0]))
            return [r] if r else []
        if q.startswith("SELECT id, user_id FROM assets WHERE id ="):
            r = self._tables["assets"].get(str(p[0]))
            return [r] if r else []
        if q.startswith("SELECT * FROM assets WHERE id ="):
            r = self._tables["assets"].get(str(p[0]))
            return [r] if r else []
        if q.startswith("SELECT input_key FROM assets WHERE id ="):
            r = self._tables["assets"].get(str(p[0]))
            return [{"input_key": r["input_key"]}] if r else []
        if q.startswith("UPDATE assets SET label = %s, label_locked = true"):
            r = self._tables["assets"].get(str(p[1]))
            if r:
                r["label"] = p[0]
                r["label_locked"] = True
                r["updated_at"] = now
            return []
        if q.startswith("UPDATE assets SET label = %s, label_confidence = %s"):
            r = self._tables["assets"].get(str(p[2]))
            if r:
                r["label"] = p[0]
                r["label_confidence"] = p[1]
                r["updated_at"] = now
            return []

        # JOBS
        if q.startswith("INSERT INTO jobs "):
            jid = str(uuid.uuid4())
            asset_id, user_id, request_id, stage_times, outputs = p
            row = {
                "id": jid,
                "asset_id": str(asset_id),
                "user_id": str(user_id) if user_id else None,
                "status": "queued",
                "stage": "queued",
                "percent": 0,
                "worker_id": None,
                "heartbeat_at": now,
                "attempts": 0,
                "error": None,
                "request_id": request_id,
                "stage_times": dict(stage_times),
                "peak_gpu_mb": None,
                "input_width": None,
                "input_height": None,
                "outputs": dict(outputs),
                "created_at": now,
                "updated_at": now,
            }
            self._tables["jobs"][jid] = row
            return [row]
        if "FOR UPDATE SKIP LOCKED" in q:
            queued = [r for r in self._tables["jobs"].values() if r["status"] == "queued"]
            if not queued:
                return []
            queued.sort(key=lambda r: r["created_at"])
            job = queued[0]
            job.update({
                "status": "running",
                "worker_id": p[0],
                "stage": "removing_background",
                "percent": 1,
                "heartbeat_at": now,
                "error": None,
                "updated_at": now,
            })
            return [job]
        if q.startswith("UPDATE jobs SET stage = %s, percent = %s"):
            stage, percent, jid = p[0], p[1], str(p[2])
            job = self._tables["jobs"].get(jid)
            if not job or job["status"] != "running":
                return []
            if len(p) == 4 and job.get("worker_id") != p[3]:
                return []
            job.update({"stage": stage, "percent": percent, "heartbeat_at": now, "updated_at": now})
            return [job]
        if q.startswith("UPDATE jobs SET status = 'done'"):
            job = self._tables["jobs"].get(str(p[0]))
            if not job or job["status"] != "running":
                return []
            job.update({
                "status": "done",
                "stage": "uploading",
                "percent": 100,
                "heartbeat_at": now,
                "error": None,
                "updated_at": now,
            })
            return [job]
        if q.startswith("UPDATE jobs SET status = 'failed', error = %s, heartbeat_at = now()"):
            msg, stage, jid = p[0], p[1], str(p[2])
            job = self._tables["jobs"].get(jid)
            if not job:
                return []
            job.update({
                "status": "failed",
                "error": msg,
                "heartbeat_at": now,
                "percent": 0,
                "stage": stage if stage is not None else job["stage"],
                "updated_at": now,
            })
            return [job]
        if q.startswith("SELECT id, stage, attempts FROM jobs WHERE status = 'running' AND heartbeat_at <"):
            cutoff = p[0]
            return [
                {"id": r["id"], "stage": r["stage"], "attempts": r["attempts"]}
                for r in self._tables["jobs"].values()
                if r["status"] == "running" and r["heartbeat_at"] < cutoff
            ]
        if q.startswith("UPDATE jobs SET status = 'failed', error = %s, attempts = %s"):
            msg, attempts, stage, jid = p[0], p[1], p[2], str(p[3])
            job = self._tables["jobs"].get(jid)
            if not job or job["status"] != "running":
                return []
            job.update({
                "status": "failed",
                "error": msg,
                "attempts": attempts,
                "percent": 0,
                "stage": stage if stage is not None else job["stage"],
                "heartbeat_at": now,
                "updated_at": now,
            })
            return [job]
        if q.startswith("UPDATE jobs SET status = 'queued', stage = 'queued'"):
            attempts, err, jid = p[0], p[1], str(p[2])
            job = self._tables["jobs"].get(jid)
            if not job or job["status"] != "running":
                return []
            job.update({
                "status": "queued",
                "stage": "queued",
                "percent": 0,
                "worker_id": None,
                "attempts": attempts,
                "heartbeat_at": now,
                "error": err,
                "updated_at": now,
            })
            return [job]
        if q.startswith("SELECT id FROM jobs WHERE asset_id = %s AND status IN ('queued', 'running')"):
            return [
                {"id": r["id"]}
                for r in self._tables["jobs"].values()
                if r["asset_id"] == str(p[0]) and r["status"] in ("queued", "running")
            ]
        if q.startswith("SELECT * FROM jobs WHERE id ="):
            r = self._tables["jobs"].get(str(p[0]))
            return [r] if r else []
        if q.startswith("SELECT id FROM jobs WHERE asset_id = %s AND status = 'done'"):
            return [
                {"id": r["id"]}
                for r in self._tables["jobs"].values()
                if r["asset_id"] == str(p[0]) and r["status"] == "done"
            ][:1]
        if q.startswith("SELECT stage, percent FROM jobs WHERE id = %s AND status = 'running'"):
            r = self._tables["jobs"].get(str(p[0]))
            return [{"stage": r["stage"], "percent": r["percent"]}] if (r and r["status"] == "running") else []
        if q.startswith("UPDATE jobs SET stage_times = COALESCE(stage_times"):
            patch, jid = dict(p[0]), str(p[1])
            job = self._tables["jobs"].get(jid)
            if job:
                job["stage_times"] = {**(job.get("stage_times") or {}), **patch}
                job["updated_at"] = now
            return []
        if q.startswith("UPDATE jobs SET outputs = COALESCE(outputs"):
            patch, jid = dict(p[0]), str(p[1])
            job = self._tables["jobs"].get(jid)
            if job:
                job["outputs"] = {**(job.get("outputs") or {}), **patch}
                job["updated_at"] = now
            return []
        if q.startswith("UPDATE jobs SET input_width ="):
            w, h, jid = p[0], p[1], str(p[2])
            job = self._tables["jobs"].get(jid)
            if job:
                job["input_width"] = w
                job["input_height"] = h
                job["updated_at"] = now
            return []
        if q.startswith("UPDATE jobs SET peak_gpu_mb ="):
            peak, times, jid = p[0], dict(p[1]), str(p[2])
            job = self._tables["jobs"].get(jid)
            if job:
                job["peak_gpu_mb"] = peak
                job["stage_times"] = times
                job["updated_at"] = now
            return []

        # VERSIONS
        if q.startswith("INSERT INTO versions "):
            vid, aid, uid, material, glb_key, note = p
            row = {
                "id": str(vid),
                "asset_id": str(aid),
                "user_id": str(uid) if uid else None,
                "material": dict(material),
                "glb_key": glb_key,
                "note": note,
                "created_at": now,
            }
            self._tables["versions"][row["id"]] = row
            return []
        if q.startswith("SELECT * FROM versions WHERE id ="):
            r = self._tables["versions"].get(str(p[0]))
            return [r] if r else []

        normalized = re.sub(r"\s+", " ", q)
        raise NotImplementedError(f"InMemoryPgPool does not implement SQL: {normalized}")


class _InMemoryConnection:
    def __init__(self, tables: dict[str, dict[str, dict]]):
        self._tables = tables

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def cursor(self):
        return _InMemoryCursor(self._tables)

    def commit(self):
        pass


class InMemoryPgPool:
    """Test double matching psycopg_pool.ConnectionPool when TEST_DATABASE_URL is unset."""

    def __init__(self):
        self.tables: dict[str, dict[str, dict]] = {
            "profiles": {},
            "projects": {},
            "assets": {},
            "jobs": {},
            "versions": {},
        }

    @contextmanager
    def connection(self):
        yield _InMemoryConnection(self.tables)


_SUPABASE_HOSTS = ("supabase.co", "supabase.com")


def _check_not_supabase(url: str) -> None:
    """Refuse to run destructive test migrations against a real Supabase project."""
    from urllib.parse import urlparse
    host = (urlparse(url).hostname or "").lower()
    for suffix in _SUPABASE_HOSTS:
        if host == suffix or host.endswith(f".{suffix}"):
            msg = (
                f"Refusing to run tests: TEST_DATABASE_URL points to a real Supabase host ({host}). "
                "Use a local throwaway database instead."
            )
            print(msg)
            raise RuntimeError(msg)


def _check_test_db_name(url: str) -> None:
    """Refuse to run destructive test resets unless the database name contains 'test'."""
    from urllib.parse import urlparse
    dbname = (urlparse(url).path or "").lstrip("/").lower()
    if "test" not in dbname:
        msg = (
            f"Refusing to run tests: database name '{dbname}' does not contain 'test'. "
            "Use a throwaway database whose name contains 'test' (e.g. nexorra_test)."
        )
        print(msg)
        raise RuntimeError(msg)


@pytest.fixture
def pg_pool():
    test_url = os.environ.get("TEST_DATABASE_URL", "").strip()
    if test_url:
        _check_not_supabase(test_url)
        _check_test_db_name(test_url)
        from app.db import create_pool

        pool = create_pool(test_url)
        stub = Path(__file__).resolve().parent / "supabase_auth_stub.sql"
        m1 = Path(__file__).resolve().parents[1] / "migrations" / "0001_init.sql"
        m2 = Path(__file__).resolve().parents[1] / "migrations" / "0002_supabase_auth.sql"
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(stub.read_text(encoding="utf-8"))
                cur.execute(m1.read_text(encoding="utf-8"))
                cur.execute(m2.read_text(encoding="utf-8"))
                cur.execute("TRUNCATE auth.users CASCADE")
                # Seed the canonical test user used across all test modules.
                # display_name is NULL so /auth/me falls through to user_metadata.
                cur.execute(
                    "INSERT INTO auth.users (id, email, raw_user_meta_data) "
                    "VALUES ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa', 'test@nexorra.local', '{}')"
                )
                cur.execute(
                    "UPDATE profiles SET display_name = NULL "
                    "WHERE id = 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'"
                )
            conn.commit()
        try:
            yield pool
        finally:
            pool.close()
    else:
        yield InMemoryPgPool()
