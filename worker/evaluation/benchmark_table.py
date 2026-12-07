#!/usr/bin/env python3
"""Print a markdown table of stage time and peak GPU memory from the jobs table.

    DATABASE_URL=... python3 worker/evaluation/benchmark_table.py
"""

from collections import defaultdict
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db import create_pool, select_database_url
from app.services.job_state import STAGES


def main():
    pool = create_pool(select_database_url())
    groups = defaultdict(list)
    try:
        with pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT j.stage_times, j.peak_gpu_mb, a.width, a.height
                    FROM jobs j
                    LEFT JOIN assets a ON a.id = j.asset_id
                    WHERE j.status = 'done'
                    """
                )
                for row in cur.fetchall():
                    key = (row.get("width") or 0, row.get("height") or 0, 1)
                    groups[key].append(row)
    finally:
        pool.close()

    print("| resolution | jobs | " + " | ".join(STAGES) + " | peak GPU MB |")
    print("|---|---|" + "---|" * (len(STAGES) + 1))
    for (w, h, _n), jobs in sorted(groups.items()):
        cells = []
        for stage in STAGES:
            vals = [
                (j.get("stage_times") or {}).get(stage)
                for j in jobs
                if (j.get("stage_times") or {}).get(stage) is not None
            ]
            cells.append(f"{sum(vals)/len(vals):.2f}s" if vals else "—")
        peaks = [j.get("peak_gpu_mb") for j in jobs if j.get("peak_gpu_mb") is not None]
        peak = f"{sum(peaks)/len(peaks):.1f}" if peaks else "—"
        print(f"| {w}×{h} | {len(jobs)} | " + " | ".join(cells) + f" | {peak} |")


if __name__ == "__main__":
    main()
