#!/usr/bin/env python3
"""Ghost Reveal evaluation.

Looks for a ground-truth folder (Google Scanned Objects or an Objaverse subset):

    samples/ghost/<id>/pred_mask.png
    samples/ghost/<id>/gt_mask.png
    samples/ghost/<id>/pred_depth.npy   optional float32 HxW
    samples/ghost/<id>/gt_depth.npy
    samples/ghost/<id>/confidence.npy    float32 per vertex, 1 = observed
    samples/ghost/<id>/observed.npy      bool per vertex

If that folder is missing, a tiny synthetic set is written so the report still runs.
Outputs results/ghost_eval.csv and results/ghost_eval.md.
"""

import csv
from pathlib import Path

import numpy as np

ROOT = Path("samples/ghost")
OUT = Path("results")


def iou(pred: np.ndarray, gt: np.ndarray) -> float:
    pred = pred.astype(bool)
    gt = gt.astype(bool)
    union = np.logical_or(pred, gt).sum()
    if union == 0:
        return 1.0
    return float(np.logical_and(pred, gt).sum() / union)


def ensure_synthetic():
    if any(ROOT.glob("*/gt_mask.npy")):
        return
    ROOT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(0)
    for name in ("mug", "shoe"):
        folder = ROOT / name
        folder.mkdir(exist_ok=True)
        gt = rng.random((32, 32)) > 0.45
        pred = gt.copy()
        pred[0:4, :] = False
        np.save(folder / "gt_mask.npy", gt)
        np.save(folder / "pred_mask.npy", pred)
        depth = rng.random((32, 32)).astype(np.float32)
        np.save(folder / "gt_depth.npy", depth)
        np.save(folder / "pred_depth.npy", depth + 0.02)
        observed = rng.random(100) > 0.4
        confidence = np.clip(observed.astype(np.float32) * 0.8 + 0.1, 0, 1)
        np.save(folder / "observed.npy", observed)
        np.save(folder / "confidence.npy", confidence)


def auc(scores: np.ndarray, labels: np.ndarray) -> float:
    order = np.argsort(-scores)
    labels = labels[order].astype(np.float64)
    if labels.sum() == 0 or labels.sum() == len(labels):
        return 0.5
    tps = np.cumsum(labels)
    fps = np.cumsum(1 - labels)
    tpr = tps / labels.sum()
    fpr = fps / (len(labels) - labels.sum())
    return float(np.trapz(tpr, fpr))


def main():
    ensure_synthetic()
    OUT.mkdir(exist_ok=True)
    rows = []
    for folder in sorted(p for p in ROOT.iterdir() if p.is_dir()):
        gt = np.load(folder / "gt_mask.npy")
        pred = np.load(folder / "pred_mask.npy")
        depth_err = ""
        if (folder / "gt_depth.npy").exists() and (folder / "pred_depth.npy").exists():
            depth_err = f"{float(np.mean(np.abs(np.load(folder / 'pred_depth.npy') - np.load(folder / 'gt_depth.npy')))):.4f}"
        score = ""
        if (folder / "confidence.npy").exists() and (folder / "observed.npy").exists():
            score = f"{auc(np.load(folder / 'confidence.npy'), np.load(folder / 'observed.npy')):.4f}"
        rows.append({
            "id": folder.name,
            "silhouette_iou": f"{iou(pred, gt):.4f}",
            "depth_mae": depth_err,
            "confidence_auc": score,
        })
    csv_path = OUT / "ghost_eval.csv"
    with csv_path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["id", "silhouette_iou", "depth_mae", "confidence_auc"])
        writer.writeheader()
        writer.writerows(rows)
    lines = ["# Ghost Reveal evaluation", "", "| id | silhouette IoU | depth MAE | confidence AUC |", "|---|---|---|---|"]
    for row in rows:
        lines.append(f"| {row['id']} | {row['silhouette_iou']} | {row['depth_mae']} | {row['confidence_auc']} |")
    lines.append("")
    lines.append("Point `samples/ghost` at Google Scanned Objects or an Objaverse subset with the same filenames to replace the synthetic set.")
    (OUT / "ghost_eval.md").write_text("\n".join(lines) + "\n")
    print(csv_path)


if __name__ == "__main__":
    main()
