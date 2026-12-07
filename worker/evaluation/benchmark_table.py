#!/usr/bin/env python3
"""Print a markdown table of stage time and peak GPU memory from the jobs collection.

    MONGODB_URI=... python3 scripts/benchmark_table.py
"""

import os
from collections import defaultdict

from pymongo import MongoClient

from app.services.job_state import STAGES


def main():
    uri = os.environ.get("MONGODB_URI", "mongodb://127.0.0.1:27017")
    db = MongoClient(uri)["nexorra"]
    groups = defaultdict(list)
    for job in db.jobs.find({"status": "done"}):
        asset = db.assets.find_one({"_id": job.get("asset_id")}) or {}
        key = (asset.get("width") or 0, asset.get("height") or 0, 1)
        groups[key].append(job)
    print("| resolution | jobs | " + " | ".join(STAGES) + " | peak GPU MB |")
    print("|---|---|" + "---|" * (len(STAGES) + 1))
    for (w, h, _n), jobs in sorted(groups.items()):
        cells = []
        for stage in STAGES:
            vals = [j.get("stage_times", {}).get(stage) for j in jobs if j.get("stage_times", {}).get(stage) is not None]
            cells.append(f"{sum(vals)/len(vals):.2f}s" if vals else "—")
        peaks = [j.get("peak_gpu_mb") for j in jobs if j.get("peak_gpu_mb") is not None]
        peak = f"{sum(peaks)/len(peaks):.1f}" if peaks else "—"
        print(f"| {w}×{h} | {len(jobs)} | " + " | ".join(cells) + f" | {peak} |")


if __name__ == "__main__":
    main()
