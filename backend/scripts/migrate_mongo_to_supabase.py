"""Migrate exported Nexorra MongoDB JSON files into Supabase Postgres."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any
import uuid

import psycopg
from psycopg.types.json import Jsonb

TABLES = ("users", "projects", "assets", "jobs", "versions")
ID_NAMESPACE = uuid.UUID("7f3b5c1a-4d2e-4f8b-9a1c-0e2d3f4a5b6c")


def to_uuid(raw_id: Any, mapping: dict[str, str]) -> str | None:
    """Convert an ObjectId / hex string / UUID into a canonical UUID string and record it."""
    if raw_id is None:
        return None
    if isinstance(raw_id, dict) and "$oid" in raw_id:
        raw_str = str(raw_id["$oid"])
    else:
        raw_str = str(raw_id).strip()
    if not raw_str:
        return None
    if raw_str in mapping:
        return mapping[raw_str]
    try:
        parsed = uuid.UUID(raw_str)
        canonical = str(parsed)
    except ValueError:
        canonical = str(uuid.uuid5(ID_NAMESPACE, raw_str))
    mapping[raw_str] = canonical
    return canonical


def to_timestamptz(value: Any, default_now: datetime) -> datetime:
    if value is None:
        return default_now
    if isinstance(value, dict) and "$date" in value:
        value = value["$date"]
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return default_now


def _load_json(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"Expected JSON array in {path}")
    return data


def _table_counts(cur: psycopg.Cursor) -> dict[str, int]:
    counts: dict[str, int] = {}
    for table in TABLES:
        cur.execute(f"SELECT COUNT(*) FROM {table}")
        counts[table] = int(cur.fetchone()[0])
    return counts


def migrate(export_dir: Path, database_url: str, mapping_file: Path) -> None:
    mapping: dict[str, str] = {}
    if mapping_file.is_file():
        mapping = json.loads(mapping_file.read_text(encoding="utf-8"))

    docs_by_table = {table: _load_json(export_dir / f"{table}.json") for table in TABLES}
    now = datetime.now(timezone.utc)

    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            before = _table_counts(cur)
            print("Row counts BEFORE migration:")
            for table, count in before.items():
                print(f"  {table}: {count}")

        with conn.transaction():
            with conn.cursor() as cur:
                for doc in docs_by_table["users"]:
                    uid = to_uuid(doc.get("_id"), mapping)
                    cur.execute(
                        """
                        INSERT INTO users (id, name, email, password_hash, units, created_at)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                            name = EXCLUDED.name,
                            email = EXCLUDED.email,
                            password_hash = EXCLUDED.password_hash,
                            units = EXCLUDED.units
                        """,
                        (
                            uid,
                            doc.get("name", ""),
                            str(doc.get("email", "")).strip().lower(),
                            doc.get("password_hash", ""),
                            doc.get("units", "cm"),
                            to_timestamptz(doc.get("created_at"), now),
                        ),
                    )

                for doc in docs_by_table["projects"]:
                    pid = to_uuid(doc.get("_id"), mapping)
                    uid = to_uuid(doc.get("user_id"), mapping)
                    asset_ids = [to_uuid(aid, mapping) for aid in (doc.get("asset_ids") or []) if aid]
                    cur.execute(
                        """
                        INSERT INTO projects (id, user_id, name, asset_ids, created_at)
                        VALUES (%s, %s, %s, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                            user_id = EXCLUDED.user_id,
                            name = EXCLUDED.name,
                            asset_ids = EXCLUDED.asset_ids
                        """,
                        (
                            pid,
                            uid,
                            doc.get("name", ""),
                            Jsonb(asset_ids),
                            to_timestamptz(doc.get("created_at"), now),
                        ),
                    )

                for doc in docs_by_table["assets"]:
                    aid = to_uuid(doc.get("_id"), mapping)
                    pid = to_uuid(doc.get("project_id"), mapping)
                    uid = to_uuid(doc.get("user_id"), mapping)
                    source_filenames = doc.get("source_filenames")
                    if source_filenames is None and doc.get("name"):
                        source_filenames = [doc["name"]]
                    cur.execute(
                        """
                        INSERT INTO assets (
                            id, project_id, user_id, name, status, source_filenames,
                            input_key, width, height, scores, label, label_locked,
                            label_confidence, created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                            project_id = EXCLUDED.project_id,
                            user_id = EXCLUDED.user_id,
                            name = EXCLUDED.name,
                            status = EXCLUDED.status,
                            source_filenames = EXCLUDED.source_filenames,
                            input_key = EXCLUDED.input_key,
                            width = EXCLUDED.width,
                            height = EXCLUDED.height,
                            scores = EXCLUDED.scores,
                            label = EXCLUDED.label,
                            label_locked = EXCLUDED.label_locked,
                            label_confidence = EXCLUDED.label_confidence,
                            updated_at = EXCLUDED.updated_at
                        """,
                        (
                            aid,
                            pid,
                            uid,
                            doc.get("name"),
                            doc.get("status", "uploaded"),
                            Jsonb(source_filenames or []),
                            doc.get("input_key"),
                            doc.get("width"),
                            doc.get("height"),
                            Jsonb(doc["scores"]) if doc.get("scores") is not None else None,
                            doc.get("label", "object"),
                            bool(doc.get("label_locked", False)),
                            doc.get("label_confidence"),
                            to_timestamptz(doc.get("created_at"), now),
                            to_timestamptz(doc.get("updated_at"), now),
                        ),
                    )

                for doc in docs_by_table["jobs"]:
                    jid = to_uuid(doc.get("_id"), mapping)
                    aid = to_uuid(doc.get("asset_id"), mapping)
                    uid = to_uuid(doc.get("user_id"), mapping)
                    attempts = doc.get("attempts", doc.get("retries", 0))
                    created_at = to_timestamptz(doc.get("created_at"), now)
                    heartbeat_at = to_timestamptz(doc.get("heartbeat_at") or doc.get("heartbeat"), created_at)
                    updated_at = to_timestamptz(doc.get("updated_at"), heartbeat_at)
                    cur.execute(
                        """
                        INSERT INTO jobs (
                            id, asset_id, user_id, status, stage, percent,
                            worker_id, heartbeat_at, attempts, error, request_id,
                            stage_times, peak_gpu_mb, input_width, input_height,
                            outputs, created_at, updated_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                            status = EXCLUDED.status,
                            stage = EXCLUDED.stage,
                            percent = EXCLUDED.percent,
                            worker_id = EXCLUDED.worker_id,
                            heartbeat_at = EXCLUDED.heartbeat_at,
                            attempts = EXCLUDED.attempts,
                            error = EXCLUDED.error,
                            stage_times = EXCLUDED.stage_times,
                            peak_gpu_mb = EXCLUDED.peak_gpu_mb,
                            input_width = EXCLUDED.input_width,
                            input_height = EXCLUDED.input_height,
                            outputs = EXCLUDED.outputs,
                            updated_at = EXCLUDED.updated_at
                        """,
                        (
                            jid,
                            aid,
                            uid,
                            doc.get("status", "queued"),
                            doc.get("stage", "queued"),
                            int(doc.get("percent", 0)),
                            doc.get("worker_id"),
                            heartbeat_at,
                            int(attempts or 0),
                            doc.get("error"),
                            doc.get("request_id"),
                            Jsonb(doc.get("stage_times") or {}),
                            doc.get("peak_gpu_mb"),
                            doc.get("input_width"),
                            doc.get("input_height"),
                            Jsonb(doc.get("outputs") or {}),
                            created_at,
                            updated_at,
                        ),
                    )

                for doc in docs_by_table["versions"]:
                    vid = to_uuid(doc.get("_id"), mapping)
                    aid = to_uuid(doc.get("asset_id"), mapping)
                    uid = to_uuid(doc.get("user_id"), mapping)
                    cur.execute(
                        """
                        INSERT INTO versions (id, asset_id, user_id, material, glb_key, note, created_at)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (id) DO UPDATE SET
                            material = EXCLUDED.material,
                            glb_key = EXCLUDED.glb_key,
                            note = EXCLUDED.note
                        """,
                        (
                            vid,
                            aid,
                            uid,
                            Jsonb(doc.get("material") or {}),
                            doc.get("glb_key", ""),
                            doc.get("note"),
                            to_timestamptz(doc.get("created_at"), now),
                        ),
                    )

        mapping_file.parent.mkdir(parents=True, exist_ok=True)
        mapping_file.write_text(json.dumps(mapping, indent=2), encoding="utf-8")

        with conn.cursor() as cur:
            after = _table_counts(cur)
            print("\nRow counts AFTER migration (source -> postgres):")
            for table in TABLES:
                src = len(docs_by_table[table])
                print(f"  {table}: source={src}, postgres={after[table]}")

            print("\nSample (up to 5 rows per table):")
            for table in TABLES:
                cur.execute(f"SELECT * FROM {table} LIMIT 5")
                cols = [desc.name for desc in cur.description]
                rows = cur.fetchall()
                print(f"  [{table}] ({len(rows)} rows shown)")
                for row in rows:
                    record = dict(zip(cols, row))
                    print("   ", json.dumps(record, default=str))


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate exported MongoDB JSON to Supabase Postgres.")
    parser.add_argument("--export-dir", type=Path, default=Path(__file__).resolve().parent / "mongo_export")
    parser.add_argument("--database-url", default=os.environ.get("DATABASE_URL", ""))
    parser.add_argument("--mapping-file", type=Path, default=Path(__file__).resolve().parent / "id_mapping.json")
    args = parser.parse_args()

    if not args.database_url:
        raise SystemExit("DATABASE_URL is required (pass --database-url or set DATABASE_URL).")

    migrate(args.export_dir, args.database_url, args.mapping_file)


if __name__ == "__main__":
    main()
