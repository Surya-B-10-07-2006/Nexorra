"""MongoDB jobs collection is the queue. No Redis."""

from datetime import datetime, timedelta, timezone

from bson import ObjectId
from pymongo import ReturnDocument

from app.services.job_state import MAX_RETRIES, STALE_AFTER_SECONDS


def _require_id(value, name: str = "job_id"):
    if isinstance(value, (dict, list)) or not isinstance(value, (str, ObjectId)):
        raise ValueError(f"Invalid {name}: expected str or ObjectId")
    return value


def _require_str(value, name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"Invalid {name}: expected str")
    return value


def now():
    return datetime.now(timezone.utc)


def enqueue(db, asset_id: str, request_id: str | None = None, user_id: str | None = None) -> dict:
    job = {
        "asset_id": asset_id,
        "user_id": user_id,
        "status": "queued",
        "stage": "queued",
        "percent": 0,
        "error": None,
        "retries": 0,
        "worker_id": None,
        "heartbeat": now(),
        "created_at": now(),
        "request_id": request_id,
        "stage_times": {},
        "peak_gpu_mb": None,
    }
    result = db.jobs.insert_one(job)
    job["_id"] = result.inserted_id
    return job


def claim_job(db, worker_id: str) -> dict | None:
    return db.jobs.find_one_and_update(
        {"status": "queued"},
        {
            "$set": {
                "status": "running",
                "worker_id": worker_id,
                "stage": "removing_background",
                "percent": 1,
                "heartbeat": now(),
                "error": None,
            }
        },
        sort=[("created_at", 1)],
        return_document=ReturnDocument.AFTER,
    )


def heartbeat(db, job_id, stage: str, percent: int, worker_id: str | None = None) -> dict | None:
    job_id = _require_id(job_id, "job_id")
    stage = _require_str(stage, "stage")
    query = {"_id": job_id, "status": "running"}
    if worker_id is not None:
        query["worker_id"] = _require_str(worker_id, "worker_id")
    return db.jobs.find_one_and_update(
        query,
        {"$set": {"stage": stage, "percent": percent, "heartbeat": now()}},
        return_document=ReturnDocument.AFTER,
    )


def complete_job(db, job_id) -> dict | None:
    job_id = _require_id(job_id, "job_id")
    return db.jobs.find_one_and_update(
        {"_id": job_id, "status": "running"},
        {"$set": {"status": "done", "stage": "uploading", "percent": 100, "heartbeat": now(), "error": None}},
        return_document=ReturnDocument.AFTER,
    )


def fail_job(db, job_id, message: str, stage: str | None = None) -> dict | None:
    job_id = _require_id(job_id, "job_id")
    fields = {"status": "failed", "error": message, "heartbeat": now(), "percent": 0}
    if stage:
        fields["stage"] = stage
    return db.jobs.find_one_and_update(
        {"_id": job_id},
        {"$set": fields},
        return_document=ReturnDocument.AFTER,
    )


def recover_stale(db, stale_after_seconds: int = STALE_AFTER_SECONDS) -> list[dict]:
    cutoff = now() - timedelta(seconds=stale_after_seconds)
    changed = []
    stale = list(db.jobs.find({"status": "running", "heartbeat": {"$lt": cutoff}}))
    for job in stale:
        retries = int(job.get("retries") or 0) + 1
        if retries >= MAX_RETRIES:
            updated = fail_job(db, job["_id"], "Worker heartbeat timed out.", stage=job.get("stage"))
            if updated:
                db.jobs.update_one({"_id": job["_id"]}, {"$set": {"retries": retries}})
                updated["retries"] = retries
                changed.append(updated)
        else:
            updated = db.jobs.find_one_and_update(
                {"_id": job["_id"], "status": "running"},
                {
                    "$set": {
                        "status": "queued",
                        "stage": "queued",
                        "percent": 0,
                        "worker_id": None,
                        "retries": retries,
                        "heartbeat": now(),
                        "error": "Re-queued after a stale worker.",
                    }
                },
                return_document=ReturnDocument.AFTER,
            )
            if updated:
                changed.append(updated)
    return changed


def public_job(job: dict | None) -> dict | None:
    if not job:
        return None
    return {
        "job_id": str(job["_id"]),
        "asset_id": job.get("asset_id"),
        "status": job.get("status"),
        "stage": job.get("stage"),
        "percent": job.get("percent", 0),
        "error": job.get("error"),
        "retries": job.get("retries", 0),
    }
