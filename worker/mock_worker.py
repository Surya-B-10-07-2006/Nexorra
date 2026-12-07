"""Same claim / heartbeat / upload contract as the GPU worker, without torch."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from pymongo import MongoClient

from nexorra_worker import poll_forever


def _load_root_env() -> None:
    env_path = ROOT / ".env"
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


def main():
    _load_root_env()
    uri = os.environ["MONGODB_URI"]
    backend = os.environ.get("BACKEND_URL", "http://127.0.0.1:8000")
    token = os.environ["WORKER_TOKEN"]
    db = MongoClient(uri)["nexorra"]
    poll_forever(db, os.environ.get("WORKER_ID", "mock"), backend, token, pipeline="mock", once=os.environ.get("MOCK_ONCE") == "1")


if __name__ == "__main__":
    main()
