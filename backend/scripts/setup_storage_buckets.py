"""Create private Supabase Storage buckets (`photos` and `outputs`) if missing."""

from __future__ import annotations

import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.main import load_root_env
from app.services.storage import SupabaseStorage


def main() -> None:
    load_root_env()
    storage = SupabaseStorage(
        supabase_url=os.environ.get("SUPABASE_URL", ""),
        service_role_key=os.environ.get("SUPABASE_SERVICE_ROLE_KEY", ""),
    )
    storage.ensure_buckets()
    print("Verified private Supabase Storage buckets: photos, outputs")


if __name__ == "__main__":
    main()
