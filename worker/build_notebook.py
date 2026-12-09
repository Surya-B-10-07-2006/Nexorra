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
    "Runs the full rembg → OpenCLIP → ImageTo3DProvider (TripoSR default) pipeline and polls the Supabase jobs table.\n\n"
    "**Requirements**\n"
    "- Runtime → Change runtime type → **T4 GPU** (or better)\n"
    "- Run cells top-to-bottom.\n"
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

# ── Cell 3 ── Install TripoSR + dependencies ──────────────────────────────────
code(
    """\
import os, shutil, subprocess, sys

def pip(*args):
    res = subprocess.run([sys.executable, "-m", "pip", "install", *args], text=True, capture_output=True)
    if res.returncode != 0:
        print(res.stdout)
        print(res.stderr)
        raise subprocess.CalledProcessError(res.returncode, res.args)

# Base deps + build tools for torchmcubes
pip(
    "rembg[cpu]>=2.0.61",
    "open_clip_torch>=2.26.1",
    "trimesh==4.4.1",
    "psycopg[binary,pool]",
    "imageio",
    "scikit-build-core",
    "pybind11",
    "ninja",
    "transformers>=4.35.0",
    "huggingface-hub>=0.23.4,<1.0",
    "omegaconf==2.3.0",
    "einops==0.7.0",
)

# Clone TripoSR (idempotent; re-clone if an earlier attempt left an incomplete dir)
if not os.path.isdir("/content/TripoSR/tsr"):
    if os.path.isdir("/content/TripoSR"):
        shutil.rmtree("/content/TripoSR")
    subprocess.check_call(["git", "clone", "--depth", "1",
        "https://github.com/VAST-AI-Research/TripoSR.git", "/content/TripoSR"])

# torchmcubes must be built against the already-installed torch
pip("--no-build-isolation", "git+https://github.com/tatsy/torchmcubes.git")

# Clone Nexorra repo for provider abstraction + worker
REPO_URL = "https://github.com/Surya-B-10-07-2006/Nexorra.git"
if not os.path.isfile("/content/nexorra/worker/nexorra_worker.py"):
    subprocess.check_call(["git", "clone", "--depth", "1", REPO_URL, "/content/nexorra"])
else:
    subprocess.run(["git", "-C", "/content/nexorra", "pull", "--ff-only"], check=False)

print("TripoSR & Nexorra dependencies ready")
"""
)

# ── Cell 4 ── Version verification ────────────────────────────────────────────
code(
    """\
import importlib.metadata

for pkg in (
    "einops",
    "omegaconf",
    "transformers",
    "open_clip_torch",
    "trimesh",
    "huggingface-hub",
    "rembg",
    "torchmcubes",
):
    try:
        ver = importlib.metadata.version(pkg)
    except importlib.metadata.PackageNotFoundError:
        ver = "NOT FOUND"
    print(f"{pkg}: {ver}")

print("dependencies OK")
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

os.environ.setdefault("MODEL_BACKEND", "triposr")
os.environ.setdefault("SF3D_ENABLED", "0")
os.environ.setdefault("MC_RESOLUTION", "256")
os.environ["WORKER_ID"] = "colab-t4"
os.environ["NEXORRA_PIPELINE"] = "gpu"
print("secrets loaded (values hidden)")
"""
)

# ── Cell 6 ── Optional Hugging Face login (HF_TOKEN) ──────────────────────────
code(
    """\
import os
from huggingface_hub import login

try:
    from google.colab import userdata
    hf_token = userdata.get("HF_TOKEN") or ""
except Exception:
    hf_token = ""
hf_token = hf_token or os.environ.get("HF_TOKEN", "")
if hf_token:
    os.environ["HF_TOKEN"] = hf_token
    login(token=hf_token)
    print("Hugging Face login OK")
else:
    print("HF_TOKEN not set (optional for TripoSR)")
"""
)

# ── Cell 7 ── Load models via ImageTo3DProvider ───────────────────────────────
code(
    """\
import importlib, sys, time, torch

for p in ["/content/nexorra/backend", "/content/nexorra/worker", "/content/TripoSR"]:
    sys.path_importer_cache.pop(p, None)
    if p not in sys.path:
        sys.path.insert(0, p)
importlib.invalidate_caches()

device = "cuda" if torch.cuda.is_available() else "cpu"
print("device:", device)

# rembg session
t0 = time.perf_counter()
from rembg import new_session
_rembg_session = new_session("u2net")
print(f"rembg  loaded in {time.perf_counter()-t0:.1f}s")

# OpenCLIP ViT-B-32 (kept on CPU to save T4 VRAM)
t0 = time.perf_counter()
import open_clip
_clip_model, _, _clip_preprocess = open_clip.create_model_and_transforms(
    "ViT-B-32", pretrained="openai"
)
print(f"OpenCLIP loaded in {time.perf_counter()-t0:.1f}s (CPU)")

# Active ImageTo3DProvider (TripoSR by default)
t0 = time.perf_counter()
from providers import get_provider
_provider = get_provider()
_provider.load()
print(f"Provider '{_provider.name}' loaded in {time.perf_counter()-t0:.1f}s on {device}")
"""
)

# ── Cell 8 ── Smoke test ──────────────────────────────────────────────────────
code(
    """\
import io, os, sys
from pathlib import Path
from PIL import Image

SAMPLE = Path("/content/sample.jpg")
OUT_DIR = Path("/content/outputs")
OUT_DIR.mkdir(exist_ok=True)

if not SAMPLE.exists():
    Image.new("RGB", (256, 256), (200, 200, 200)).save(str(SAMPLE))
    print("Created placeholder sample.jpg (upload a real photo for a meaningful test)")

from nexorra_worker import preprocess_image, stage_generating

rgba_bytes, meta = preprocess_image(SAMPLE.read_bytes(), remove_bg=True, debug_dir=OUT_DIR)
print(f"foreground ratio: {meta.get('foreground_ratio')}")

glb_bytes, _obj, _stl = stage_generating(rgba_bytes, OUT_DIR)
glb_path = OUT_DIR / "smoke_test.glb"
glb_path.write_bytes(glb_bytes)

print(f"GLB size      : {glb_path.stat().st_size:,} bytes")
print("smoke test PASSED")
"""
)

# ── Cell 9 ── Pre-download rembg model ─────────────────────────────────────────
code(
    """\
import rembg

rembg.new_session("u2net")
print("rembg u2net model ready")
"""
)

# ── Cell 10 ── Backend preflight check ──────────────────────────────────────────
code(
    """\
import importlib, os, subprocess, sys

REPO_URL = "https://github.com/Surya-B-10-07-2006/Nexorra.git"
if not os.path.isfile("/content/nexorra/worker/nexorra_worker.py"):
    subprocess.check_call(["git", "clone", "--depth", "1", REPO_URL, "/content/nexorra"])
else:
    subprocess.run(["git", "-C", "/content/nexorra", "pull", "--ff-only"], check=False)

for p in ["/content/nexorra/backend", "/content/nexorra/worker", "/content/TripoSR"]:
    sys.path_importer_cache.pop(p, None)
    if p not in sys.path:
        sys.path.insert(0, p)
importlib.invalidate_caches()

from nexorra_worker import preflight_backend

backend_url = os.environ.get("PUBLIC_BACKEND_URL") or os.environ["BACKEND_URL"]
preflight_backend(backend_url, os.environ["WORKER_TOKEN"])
print("Backend preflight PASSED")
"""
)

# ── Cell 11 ── Start worker ───────────────────────────────────────────────────
code(
    """\
import importlib, os, sys

for p in ["/content/nexorra/backend", "/content/nexorra/worker", "/content/TripoSR"]:
    sys.path_importer_cache.pop(p, None)
    if p not in sys.path:
        sys.path.insert(0, p)
importlib.invalidate_caches()

from nexorra_worker import poll_forever
from app.db import create_pool, select_database_url

pool = create_pool(select_database_url())
print("Connected to Supabase Postgres. Polling for jobs…")
print("(claimed / completed / failed jobs will be printed below)")

try:
    poll_forever(
        pool,
        worker_id=os.environ["WORKER_ID"],
        backend=os.environ.get("PUBLIC_BACKEND_URL") or os.environ["BACKEND_URL"],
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
