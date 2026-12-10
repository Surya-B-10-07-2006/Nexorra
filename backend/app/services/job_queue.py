"""Postgres jobs table is the queue. No Redis."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import uuid

from psycopg.types.json import Jsonb

from app.services.job_state import MAX_RETRIES, STALE_AFTER_SECONDS


def _require_id(value, name: str = "job_id") -> str:
    if isinstance(value, (dict, list)) or not isinstance(value, (str, uuid.UUID)):
        raise ValueError(f"Invalid {name}: expected str or UUID")
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError) as exc:
        raise ValueError(f"Invalid {name}: malformed UUID") from exc


def _require_str(value, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Invalid {name}: expected str")
    return value


def now() -> datetime:
    return datetime.now(timezone.utc)


def enqueue(db, asset_id: str, request_id: str | None = None, user_id: str | None = None) -> dict:
    asset_uuid = _require_id(asset_id, "asset_id")
    user_uuid = _require_id(user_id, "user_id") if user_id is not None else None
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO jobs (
                    asset_id, user_id, status, stage, percent, error,
                    attempts, worker_id, heartbeat_at, request_id, stage_times, outputs
                )
                VALUES (%s, %s, 'queued', 'queued', 0, NULL, 0, NULL, now(), %s, %s, %s)
                RETURNING *
                """,
                (asset_uuid, user_uuid, request_id, Jsonb({}), Jsonb({})),
            )
            row = cur.fetchone()
        conn.commit()
    return row


def claim_job(db, worker_id: str) -> dict | None:
    worker_id = _require_str(worker_id, "worker_id")
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE jobs
                SET status = 'running',
                    worker_id = %s,
                    stage = 'removing_background',
                    percent = 1,
                    heartbeat_at = now(),
                    error = NULL,
                    updated_at = now()
                WHERE id = (
                    SELECT id
                    FROM jobs
                    WHERE status = 'queued'
                    ORDER BY created_at ASC
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                )
                RETURNING *
                """,
                (worker_id,),
            )
            row = cur.fetchone()
        conn.commit()
    return row


def heartbeat(db, job_id, stage: str, percent: int, worker_id: str | None = None) -> dict | None:
    jid = _require_id(job_id, "job_id")
    stage = _require_str(stage, "stage")
    if worker_id is not None:
        worker_id = _require_str(worker_id, "worker_id")
    with db.connection() as conn:
        with conn.cursor() as cur:
            if worker_id is not None:
                cur.execute(
                    """
                    UPDATE jobs
                    SET stage = %s, percent = %s, heartbeat_at = now(), updated_at = now()
                    WHERE id = %s AND status = 'running' AND worker_id = %s
                    RETURNING *
                    """,
                    (stage, int(percent), jid, worker_id),
                )
            else:
                cur.execute(
                    """
                    UPDATE jobs
                    SET stage = %s, percent = %s, heartbeat_at = now(), updated_at = now()
                    WHERE id = %s AND status = 'running'
                    RETURNING *
                    """,
                    (stage, int(percent), jid),
                )
            row = cur.fetchone()
        conn.commit()
    return row


def complete_job(db, job_id) -> dict | None:
    jid = _require_id(job_id, "job_id")
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE jobs
                SET status = 'done',
                    stage = 'uploading',
                    percent = 100,
                    heartbeat_at = now(),
                    error = NULL,
                    updated_at = now()
                WHERE id = %s AND status = 'running'
                RETURNING *
                """,
                (jid,),
            )
            row = cur.fetchone()
        conn.commit()
    return row


def fail_job(db, job_id, message: str, stage: str | None = None) -> dict | None:
    jid = _require_id(job_id, "job_id")
    message = _require_str(message, "message")
    if stage is not None:
        stage = _require_str(stage, "stage")
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE jobs
                SET status = 'failed',
                    error = %s,
                    heartbeat_at = now(),
                    percent = 0,
                    stage = COALESCE(%s, stage),
                    updated_at = now()
                WHERE id = %s
                RETURNING *
                """,
                (message, stage, jid),
            )
            row = cur.fetchone()
        conn.commit()
    return row


def recover_stale(db, stale_after_seconds: int = STALE_AFTER_SECONDS) -> list[dict]:
    cutoff = now() - timedelta(seconds=stale_after_seconds)
    changed: list[dict] = []
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, stage, attempts
                FROM jobs
                WHERE status = 'running' AND heartbeat_at < %s
                """,
                (cutoff,),
            )
            stale = cur.fetchall()
            for job in stale:
                attempts = int(job.get("attempts") or 0) + 1
                if attempts >= MAX_RETRIES:
                    cur.execute(
                        """
                        UPDATE jobs
                        SET status = 'failed',
                            error = %s,
                            attempts = %s,
                            percent = 0,
                            stage = COALESCE(%s, stage),
                            heartbeat_at = now(),
                            updated_at = now()
                        WHERE id = %s AND status = 'running'
                        RETURNING *
                        """,
                        ("Worker heartbeat timed out.", attempts, job.get("stage"), str(job["id"])),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE jobs
                        SET status = 'queued',
                            stage = 'queued',
                            percent = 0,
                            worker_id = NULL,
                            attempts = %s,
                            heartbeat_at = now(),
                            error = %s,
                            updated_at = now()
                        WHERE id = %s AND status = 'running'
                        RETURNING *
                        """,
                        (attempts, "Re-queued after a stale worker.", str(job["id"])),
                    )
                updated = cur.fetchone()
                if updated:
                    changed.append(updated)
        conn.commit()
    return changed


def public_job(job: dict | None) -> dict | None:
    if not job:
        return None
    return {
        "job_id": str(job["id"]),
        "asset_id": str(job["asset_id"]),
        "status": job.get("status"),
        "stage": job.get("stage"),
        "percent": job.get("percent", 0),
        "error": job.get("error"),
        "retries": job.get("attempts", 0),
        "match_score": (job.get("outputs") or {}).get("match_score"),
    }
