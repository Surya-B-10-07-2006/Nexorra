"""Export MongoDB collections to JSON files for migration to Supabase Postgres."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any

from bson import ObjectId
from pymongo import MongoClient

COLLECTIONS = ("users", "projects", "assets", "jobs", "versions")


def _json_default(value: Any) -> Any:
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def export_collections(mongo_uri: str, out_dir: Path, db_name: str = "nexorra") -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    client = MongoClient(mongo_uri)
    try:
        db = client[db_name]
        for name in COLLECTIONS:
            docs = list(db[name].find({}))
            counts[name] = len(docs)
            target = out_dir / f"{name}.json"
            target.write_text(
                json.dumps(docs, default=_json_default, indent=2),
                encoding="utf-8",
            )
    finally:
        client.close()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Export Nexorra MongoDB collections to JSON.")
    parser.add_argument("--uri", default=os.environ.get("MONGODB_URI", "mongodb://127.0.0.1:27017/nexorra"))
    parser.add_argument("--db", default="nexorra")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "mongo_export")
    args = parser.parse_args()

    counts = export_collections(args.uri, args.out_dir, db_name=args.db)
    for name, count in counts.items():
        print(f"{name}: {count} documents -> {args.out_dir / f'{name}.json'}")


if __name__ == "__main__":
    main()
