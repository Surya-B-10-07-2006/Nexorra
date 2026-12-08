#!/usr/bin/env python3
"""Write colab_worker.ipynb. Run with: npm run notebook"""

import json
from pathlib import Path

cells = []

HF_REVISION = "main"  # kept in sync with nexorra_worker.py / stage_generating


def md(source: str):
    cells.append({"cell_type": "markdown", "metadata": {}, "source": source.splitlines(keepends=True)})


def code(source: str):
    cells.append({
        "cell_type": "code",
        "execution_count": None,
        "metadata": {},
        "outputs": [],
        "source": source.splitlines(keepends=True),
    })


# ── Cell 1 ── Header markdown ────────────────────────────────────────────────
md(
    "# Nexorra GPU worker\n\n"
    "Runs the full rembg → OpenCLIP → TripoSR pipeline and polls the Supabase jobs table.\n\n"
    "**Requirements**\n"
    "- Runtime → Change runtime type → **T4 GPU** (or better)\n"
    "- Run cells top-to-bottom. After Cell 4 installs the version pins you **must restart the runtime** "
    "(`Runtime → Restart runtime`) and then re-run from Cell 4 before continuing.\n"
)

# ── Cell 2 ── Runtime check ───────────────────────────────────────────────────
code(
    """\
import sys, torch
print("Python :", sys.version)
print("PyTorch:", torch.__version__)
print("CUDA   :", torch.cuda.is_available())
if torch.cuda.is_available():
    print("GPU    :", torch.cuda.get_device_name(0))
else:
    raise SystemExit("No CUDA device found. Switch to a GPU runtime and re-run.")
"""
)

# ── Cell 3 ── Install base deps + clone TripoSR ───────────────────────────────
code(
    """\
import os, subprocess, sys

def pip(*args):
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", *args])

# Base deps (Pillow unpinned for Python 3.13 compatibility)
pip("rembg[cpu]>=2.0.61", "open_clip_torch>=2.26.1",
    "trimesh==4.0.5", "psycopg[binary,pool]",
    "imageio", "scikit-build-core", "pybind11", "ninja")

# Clone TripoSR at the pinned commit (idempotent)
if not os.path.isdir("/content/TripoSR"):
    subprocess.check_call(["git", "clone",
        "https://github.com/VAST-AI-Research/TripoSR.git", "/content/TripoSR"])
    subprocess.check_call(["git", "-C", "/content/TripoSR", "checkout", "d26c50a"])

# torchmcubes must be built against the already-installed torch
pip("--no-build-isolation", "git+https://github.com/tatsy/torchmcubes.git")

print("base deps ready")
"""
)

# ── Cell 4 ── Version pins (restart required if transformers was wrong) ────────
code(
    """\
import subprocess, sys

def pip(*args):
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", *args])

# These pins must be active before any TSR import.
pip(
    "transformers==4.35.0",
    "huggingface-hub>=0.16.4,<1.0",
    "omegaconf==2.3.0",
    "einops==0.7.0",
)

import importlib, importlib.metadata
for pkg in ("transformers", "huggingface_hub", "omegaconf", "einops"):
    try:
        ver = importlib.metadata.version(pkg)
    except importlib.metadata.PackageNotFoundError:
        ver = "NOT FOUND"
    print(f"{pkg}: {ver}")

import transformers
if transformers.__version__ != "4.35.0":
    raise RuntimeError(
        f"transformers is {transformers.__version__}, need 4.35.0. "
        "Go to Runtime → Restart runtime, then re-run this cell."
    )
print("version pins OK")
"""
)

# ── Cell 5 ── Secrets ─────────────────────────────────────────────────────────
code(
    """\
import getpass, os

def _secret(env_key: str, prompt: str) -> str:
    # Try Colab Secrets first (no-op outside Colab)
    try:
        from google.colab import userdata
        val = userdata.get(env_key) or ""
    except Exception:
        val = ""
    if not val:
        val = getpass.getpass(prompt).strip()
    if not val:
        raise RuntimeError(f"{env_key} is required")
    os.environ[env_key] = val

_secret("DATABASE_URL",
        "DATABASE_URL (Supabase Session pooler, port 5432, sslmode=require): ")
_secret("BACKEND_URL",
        "BACKEND_URL (tunnel URL, e.g. https://xxxx.trycloudflare.com): ")
_secret("WORKER_TOKEN", "WORKER_TOKEN: ")

os.environ.setdefault("MC_RESOLUTION", "256")
os.environ["WORKER_ID"] = "colab-t4"
os.environ["NEXORRA_PIPELINE"] = "gpu"
print("secrets loaded (values hidden)")
"""
)

# ── Cell 6 ── Load models ─────────────────────────────────────────────────────
code(
    """\
import sys, time, torch

if "/content/TripoSR" not in sys.path:
    sys.path.insert(0, "/content/TripoSR")

device = "cuda" if torch.cuda.is_available() else "cpu"
print("device:", device)

# rembg session
t0 = time.perf_counter()
from rembg import new_session
_rembg_session = new_session("u2net")
print(f"rembg  loaded in {time.perf_counter()-t0:.1f}s")

# OpenCLIP ViT-B-32
t0 = time.perf_counter()
import open_clip
_clip_model, _, _clip_preprocess = open_clip.create_model_and_transforms(
    "ViT-B-32", pretrained="openai"
)
_clip_model = _clip_model.to(device)
print(f"OpenCLIP loaded in {time.perf_counter()-t0:.1f}s")

# TripoSR — load from the LOCAL clone so it uses the pinned transformers 4.35.0
# class definitions, not the HF hub's latest config.
# hf_hub_download fetches only the weight file; config comes from the local clone.
t0 = time.perf_counter()
from huggingface_hub import hf_hub_download
from tsr.system import TSR

HF_REVISION = "main"
weight_path = hf_hub_download(
    "stabilityai/TripoSR", "model.ckpt", revision=HF_REVISION
)
# from_pretrained with a local dir reads config.yaml from /content/TripoSR/tsr/
# and loads the weight file we just downloaded.
_tsr_model = TSR.from_pretrained(
    "/content/TripoSR",
    config_name="tsr/configs/triposr-config.yaml",
    weight_name=weight_path,
)
_tsr_model.renderer.set_chunk_size(8192)
_tsr_model = _tsr_model.to(device)
print(f"TripoSR loaded in {time.perf_counter()-t0:.1f}s on {device}")
"""
)

# ── Cell 7 ── Smoke test ──────────────────────────────────────────────────────
code(
    """\
import io, os, sys, torch
from pathlib import Path
from PIL import Image

if "/content/TripoSR" not in sys.path:
    sys.path.insert(0, "/content/TripoSR")

SAMPLE = Path("/content/sample.jpg")
OUT_DIR = Path("/content/outputs")
OUT_DIR.mkdir(exist_ok=True)

if not SAMPLE.exists():
    # Create a plain white 256×256 JPEG as a minimal stand-in
    Image.new("RGB", (256, 256), (200, 200, 200)).save(str(SAMPLE))
    print("Created placeholder sample.jpg (upload a real photo for a meaningful test)")

# --- foreground ratio via rembg ---
from rembg import remove as _rembg_remove
raw = SAMPLE.read_bytes()
cut = _rembg_remove(raw)
with Image.open(io.BytesIO(cut)) as rgba:
    alpha = rgba.getchannel("A")
    fg_ratio = sum(alpha.histogram()[129:]) / max(1, alpha.width * alpha.height)
print(f"foreground ratio: {fg_ratio:.3f}")

# --- TripoSR mesh ---
device = "cuda" if torch.cuda.is_available() else "cpu"
mc_res = int(os.environ.get("MC_RESOLUTION", "256"))

with Image.open(io.BytesIO(cut)) as rgba:
    bg = Image.new("RGB", rgba.size, (255, 255, 255))
    bg.paste(rgba, mask=rgba.getchannel("A"))
    rgb_img = bg

scene = _tsr_model([rgb_img], device=device)
meshes = _tsr_model.extract_mesh(scene, resolution=mc_res)
mesh = meshes[0]

glb_path = OUT_DIR / "smoke_test.glb"
mesh.export(str(glb_path))

vertex_count = len(mesh.vertices)
print(f"mesh vertices : {vertex_count}")
print(f"GLB size      : {glb_path.stat().st_size:,} bytes")
print("smoke test PASSED")
"""
)

# ── Cell 8 ── Start worker ────────────────────────────────────────────────────
code(
    """\
import sys, os

for p in ["/content/nexorra/backend", "/content/nexorra/worker", "/content/TripoSR"]:
    if p not in sys.path:
        sys.path.insert(0, p)

from nexorra_worker import poll_forever
from app.db import create_pool, select_database_url

pool = create_pool(select_database_url())
print("Connected to Supabase Postgres. Polling for jobs…")
print("(claimed / completed / failed jobs will be printed below)")

try:
    poll_forever(
        pool,
        worker_id=os.environ["WORKER_ID"],
        backend=os.environ["BACKEND_URL"],
        token=os.environ["WORKER_TOKEN"],
        pipeline="gpu",
    )
finally:
    pool.close()
"""
)

# ── Write notebook ─────────────────────────────────────────────────────────────
nb = {
    "nbformat": 4,
    "nbformat_minor": 5,
    "metadata": {
        "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
        "accelerator": "GPU",
        "language_info": {"name": "python"},
    },
    "cells": cells,
}

out = Path(__file__).resolve().parent / "colab_worker.ipynb"
out.write_text(json.dumps(nb, indent=2) + "\n")
print(out)
