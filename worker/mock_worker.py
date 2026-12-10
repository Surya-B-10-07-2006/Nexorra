"""Same claim / heartbeat / upload contract as the GPU worker, without torch."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db import create_pool, select_database_url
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
    if os.environ.get("NEXORRA_ALLOW_MOCK") != "1":
        raise SystemExit("mock_worker.py is for tests/CI only. Set NEXORRA_ALLOW_MOCK=1 to run.")
    database_url = select_database_url()
    backend = os.environ.get("BACKEND_URL", "http://127.0.0.1:8000")
    token = os.environ["WORKER_TOKEN"]
    pool = create_pool(database_url)
    try:
        poll_forever(
            pool,
            os.environ.get("WORKER_ID", "mock"),
            backend,
            token,
            pipeline="mock",
            once=os.environ.get("MOCK_ONCE") == "1",
        )
    finally:
        pool.close()


if __name__ == "__main__":
    main()
