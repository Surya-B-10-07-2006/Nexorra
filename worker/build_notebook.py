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
    "Runs the full rembg → OpenCLIP → SF3D (Stable Fast 3D) pipeline and polls the Supabase jobs table.\n\n"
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

# ── Cell 3 ── Install SF3D + pinned requirements ───────────────────────────────
code(
    """\
import os, shutil, subprocess, sys

def pip(*args):
    res = subprocess.run([sys.executable, "-m", "pip", "install", *args], text=True, capture_output=True)
    if res.returncode != 0:
        print(res.stdout)
        print(res.stderr)
        raise subprocess.CalledProcessError(res.returncode, res.args)

# SF3D prerequisites from README (skip setuptools pin on Python 3.13+ where distutils/pkg_resources differ)
if sys.version_info < (3, 13):
    pip("-U", "setuptools==69.5.1", "wheel")
else:
    pip("-U", "setuptools", "wheel", "scikit-build-core", "pybind11", "ninja")

# Clone Stable Fast 3D (idempotent; re-clone if an earlier attempt left an incomplete dir)
if not os.path.isdir("/content/stable-fast-3d/sf3d"):
    if os.path.isdir("/content/stable-fast-3d"):
        shutil.rmtree("/content/stable-fast-3d")
    subprocess.check_call(["git", "clone", "--depth", "1",
        "https://github.com/Stability-AI/stable-fast-3d.git", "/content/stable-fast-3d"])

# SF3D requirements (pinned to requirements.txt on Python <3.13; Python 3.13+ uses cp313-compatible floors)
py313 = sys.version_info >= (3, 13)
reqs = [
    "einops==0.7.0",
    "jaxtyping==0.2.31",
    "omegaconf==2.3.0",
    "transformers>=4.46.0,<5.0" if py313 else "transformers==4.42.3",
    "open_clip_torch>=2.26.1" if py313 else "open_clip_torch==2.24.0",
    "trimesh==4.4.1",
    "numpy>=2.1.0" if py313 else "numpy==1.26.4",
    "huggingface-hub>=0.24.0,<1.0" if py313 else "huggingface-hub==0.23.4",
    "rembg[cpu]>=2.0.61" if py313 else "rembg[gpu]==2.0.57",
    "gpytoolbox>=0.3.5" if py313 else "gpytoolbox==0.2.0",
    "psycopg[binary,pool]",
]
pip(*reqs)

# pynanoinstantmeshes==0.0.3 has no Python 3.13 wheel (only used when remesh='quad')
try:
    pip("pynanoinstantmeshes==0.0.3")
except subprocess.CalledProcessError:
    if not py313:
        raise
    print("WARN: pynanoinstantmeshes==0.0.3 failed to build on Python 3.13 (remesh='none' does not need it)")

# texture_baker and uv_unwrapper import torch in setup.py, so they require --no-build-isolation
pip(
    "--no-build-isolation",
    "/content/stable-fast-3d/texture_baker/",
    "/content/stable-fast-3d/uv_unwrapper/",
)

print("SF3D dependencies ready")
"""
)

# ── Cell 4 ── Version verification ────────────────────────────────────────────
code(
    """\
import importlib.metadata

for pkg in (
    "einops",
    "jaxtyping",
    "omegaconf",
    "transformers",
    "open_clip_torch",
    "trimesh",
    "numpy",
    "huggingface-hub",
    "rembg",
    "pynanoinstantmeshes",
    "gpytoolbox",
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

os.environ.setdefault("MODEL_BACKEND", "sf3d")
os.environ["WORKER_ID"] = "colab-t4"
os.environ["NEXORRA_PIPELINE"] = "gpu"
print("secrets loaded (values hidden)")
"""
)

# ── Cell 6 ── Hugging Face login (HF_TOKEN) ───────────────────────────────────
code(
    """\
import getpass, os
from huggingface_hub import login

try:
    from google.colab import userdata
    hf_token = userdata.get("HF_TOKEN") or ""
except Exception:
    hf_token = ""
if not hf_token:
    hf_token = os.environ.get("HF_TOKEN") or getpass.getpass("HF_TOKEN (Hugging Face read token): ").strip()
if not hf_token:
    raise RuntimeError("HF_TOKEN is required to access stabilityai/stable-fast-3d")
os.environ["HF_TOKEN"] = hf_token
login(token=hf_token)
print("Hugging Face login OK")
"""
)

# ── Cell 7 ── Load models ─────────────────────────────────────────────────────
code(
    """\
import sys, time, torch

if "/content/stable-fast-3d" not in sys.path:
    sys.path.insert(0, "/content/stable-fast-3d")

device = "cuda" if torch.cuda.is_available() else "cpu"
print("device:", device)

# rembg session
t0 = time.perf_counter()
from rembg import new_session
_rembg_session = new_session("u2net")
print(f"rembg  loaded in {time.perf_counter()-t0:.1f}s")

# OpenCLIP ViT-B-32 (kept on CPU to save T4 VRAM for SF3D)
t0 = time.perf_counter()
import open_clip
_clip_model, _, _clip_preprocess = open_clip.create_model_and_transforms(
    "ViT-B-32", pretrained="openai"
)
print(f"OpenCLIP loaded in {time.perf_counter()-t0:.1f}s (CPU)")

# Stable Fast 3D
t0 = time.perf_counter()
import types
try:
    import pynanoinstantmeshes  # noqa: F401
except ImportError:
    sys.modules["pynanoinstantmeshes"] = types.ModuleType("pynanoinstantmeshes")

from sf3d.system import SF3D

_sf3d_model = SF3D.from_pretrained(
    "stabilityai/stable-fast-3d",
    config_name="config.yaml",
    weight_name="model.safetensors",
)
_sf3d_model.to(device)
_sf3d_model.eval()
print(f"SF3D loaded in {time.perf_counter()-t0:.1f}s on {device}")
"""
)

# ── Cell 8 ── Smoke test ──────────────────────────────────────────────────────
code(
    """\
import io, os, sys, torch
from contextlib import nullcontext
from pathlib import Path
from PIL import Image

if "/content/stable-fast-3d" not in sys.path:
    sys.path.insert(0, "/content/stable-fast-3d")

SAMPLE = Path("/content/sample.jpg")
OUT_DIR = Path("/content/outputs")
OUT_DIR.mkdir(exist_ok=True)

if not SAMPLE.exists():
    # Create a plain 256×256 JPEG as a minimal stand-in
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

# --- SF3D mesh ---
import gc
sys.last_traceback = None
if "_clip_model" in globals():
    _clip_model.cpu()
gc.collect()

device = "cuda" if torch.cuda.is_available() else "cpu"
if torch.cuda.is_available():
    torch.cuda.empty_cache()
    print(f"VRAM before SF3D: {torch.cuda.memory_allocated() / 1024**3:.2f} GiB")

with Image.open(io.BytesIO(cut)) as rgba:
    rgba_img = rgba.convert("RGBA")

import torch.nn.functional as F

use_bf16 = "cuda" in device and torch.cuda.get_device_capability()[0] >= 8
autocast_ctx = (
    torch.autocast(
        device_type=device,
        dtype=torch.bfloat16 if use_bf16 else torch.float16,
    )
    if "cuda" in device
    else nullcontext()
)

_orig_sdpa = F.scaled_dot_product_attention
if "cuda" in device and not use_bf16:
    def _t4_sdpa(q, k, v, attn_mask=None, dropout_p=0.0, is_causal=False, scale=None):
        out_dtype = q.dtype
        q_fp16 = q.to(torch.float16).contiguous()
        k_fp16 = k.to(torch.float16).contiguous()
        v_fp16 = v.to(torch.float16).contiguous()
        if attn_mask is None and not is_causal and q_fp16.shape[-2] > 1024:
            chunks = [
                _orig_sdpa(
                    q_fp16[:, :, i : i + 1024, :],
                    k_fp16,
                    v_fp16,
                    attn_mask=None,
                    dropout_p=dropout_p,
                    is_causal=False,
                    scale=scale,
                )
                for i in range(0, q_fp16.shape[-2], 1024)
            ]
            return torch.cat(chunks, dim=-2).to(out_dtype)
        out = _orig_sdpa(
            q_fp16,
            k_fp16,
            v_fp16,
            attn_mask=attn_mask,
            dropout_p=dropout_p,
            is_causal=is_causal,
            scale=scale,
        )
        return out.to(out_dtype)

    F.scaled_dot_product_attention = _t4_sdpa

try:
    with torch.no_grad():
        with autocast_ctx:
            meshes, _ = _sf3d_model.run_image(
                rgba_img,
                bake_resolution=1024,
                remesh="none",
                vertex_count=-1,
            )
finally:
    F.scaled_dot_product_attention = _orig_sdpa
mesh = meshes[0] if isinstance(meshes, list) else meshes

glb_path = OUT_DIR / "smoke_test.glb"
mesh.export(str(glb_path), include_normals=True)

vertex_count = len(mesh.vertices)
print(f"mesh vertices : {vertex_count}")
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

for p in ["/content/nexorra/backend", "/content/nexorra/worker", "/content/stable-fast-3d"]:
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

for p in ["/content/nexorra/backend", "/content/nexorra/worker", "/content/stable-fast-3d"]:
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
