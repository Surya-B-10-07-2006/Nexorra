#!/usr/bin/env python3
"""Write colab_worker.ipynb. Run with: npm run notebook"""

import json
from pathlib import Path

cells = []

HF_REVISION = "main"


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


# ── Cell 1 ── Header ─────────────────────────────────────────────────────────
md(
    "# Nexorra GPU worker\n\n"
    "Full pipeline: rembg → OpenCLIP → TripoSR → geometry refinement → quality report → upload.\n\n"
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
    print("VRAM   :", round(torch.cuda.get_device_properties(0).total_memory / 1024**3, 1), "GB")
else:
    raise SystemExit("No CUDA device found. Switch to a GPU runtime and re-run.")
"""
)

# ── Cell 3 ── Install dependencies ────────────────────────────────────────────
code(
    """\
import os, shutil, subprocess, sys

def pip(*args):
    res = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", *args],
                         text=True, capture_output=True)
    if res.returncode != 0:
        print(res.stdout[-2000:])
        print(res.stderr[-2000:])
        raise subprocess.CalledProcessError(res.returncode, res.args)

# Pin numpy<2 and scipy to avoid binary incompatibilities with torchmcubes on Kaggle
pip(
    "numpy>=1.24,<2.0",
    "scipy>=1.11,<2.0",
)

pip(
    "rembg[cpu]>=2.0.61",
    "open_clip_torch>=2.26.1",
    "trimesh[easy]==4.4.1",
    "psycopg[binary,pool]",
    "imageio",
    "scikit-build-core",
    "pybind11",
    "ninja",
    "transformers>=4.35.0,<5.0",
    "huggingface-hub>=0.23.4,<1.0",
    "omegaconf==2.3.0",
    "einops==0.7.0",
    "Pillow>=10.0",
    "xatlas==0.0.11",
    "moderngl==5.12.0",
    "fast-simplification==0.1.12",
)

# Best-effort EGL/GL system libs for headless moderngl UV texture baking
subprocess.run(["apt-get", "update", "-qq"], check=False)
subprocess.run(["apt-get", "install", "-y", "-qq", "libegl1", "libgl1"], check=False)

# Clone TripoSR pinned to commit d26c50a (idempotent)
if not os.path.isdir("/content/TripoSR/tsr"):
    if os.path.isdir("/content/TripoSR"):
        shutil.rmtree("/content/TripoSR")
    subprocess.check_call(["git", "clone", "https://github.com/VAST-AI-Research/TripoSR.git", "/content/TripoSR"])
    subprocess.check_call(["git", "-C", "/content/TripoSR", "checkout", "d26c50a"])

# Build torchmcubes against the installed torch (must be after numpy pin)
pip("--no-build-isolation", "git+https://github.com/tatsy/torchmcubes.git")

# Clone Nexorra repo
REPO_URL = "https://github.com/Surya-B-10-07-2006/Nexorra.git"
if not os.path.isfile("/content/nexorra/worker/nexorra_worker.py"):
    subprocess.check_call(["git", "clone", "--depth", "1", REPO_URL, "/content/nexorra"])
else:
    subprocess.run(["git", "-C", "/content/nexorra", "pull", "--ff-only"], check=False)

print("All dependencies ready")
"""
)

# ── Cell 4 ── Version verification ────────────────────────────────────────────
code(
    """\
import importlib.metadata, numpy as np, scipy

print("numpy :", np.__version__)
print("scipy :", scipy.__version__)

for pkg in (
    "einops", "omegaconf", "transformers", "open_clip_torch",
    "trimesh", "huggingface-hub", "rembg", "torchmcubes",
):
    try:
        ver = importlib.metadata.version(pkg)
    except importlib.metadata.PackageNotFoundError:
        ver = "NOT FOUND"
    print(f"{pkg}: {ver}")

print("dependency check OK")
try:
    import moderngl, xatlas  # noqa: F401
    try:
        _ctx = moderngl.create_standalone_context()
    except Exception:
        _ctx = moderngl.create_standalone_context(backend="egl")
    _ctx.release()
    print("UV texture baking: AVAILABLE (xatlas + moderngl GL context OK)" if "UV texture baking" else "")
except Exception:
    pass
"""
)

# ── Cell 4b ── Optional Blender (bpy) post-processing setup ───────────────────
code(
    """\
import os, shutil, subprocess, sys

_blender_mode = "disabled"
try:
    import bpy  # noqa: F401
    _blender_mode = "in-process bpy"
except Exception:
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "bpy"], check=True)
        import bpy  # noqa: F401
        _blender_mode = "in-process bpy (pip)"
    except Exception:
        _b_bin = os.environ.get("BLENDER_BIN") or shutil.which("blender")
        if not _b_bin:
            _b_dir = "/content/blender-4.2.3-linux-x64"
            if not os.path.isfile(f"{_b_dir}/blender"):
                subprocess.run([
                    "bash", "-c",
                    "curl -fsSL https://download.blender.org/release/Blender4.2/blender-4.2.3-linux-x64.tar.xz -o /tmp/blender.tar.xz && "
                    "tar -xf /tmp/blender.tar.xz -C /content && rm -f /tmp/blender.tar.xz"
                ], check=False)
            if os.path.isfile(f"{_b_dir}/blender"):
                _b_bin = f"{_b_dir}/blender"
                os.environ["BLENDER_BIN"] = _b_bin
        if _b_bin:
            _blender_mode = f"subprocess ({_b_bin})"

print(f"Blender post-processing mode: {_blender_mode}")
except Exception as _bake_exc:
    print(f"UV texture baking: UNAVAILABLE ({_bake_exc}) — will fall back to vertex colors")
"""
)

# ── Cell 5 ── Secrets ─────────────────────────────────────────────────────────
code(
    """\
import getpass, os

def _secret(env_key: str, prompt: str) -> str:
    # Try Kaggle Secrets first
    try:
        from kaggle_secrets import UserSecretsClient
        val = UserSecretsClient().get_secret(env_key) or ""
    except Exception:
        val = ""
    # Try Colab Secrets
    if not val:
        try:
            from google.colab import userdata
            val = userdata.get(env_key) or ""
        except Exception:
            pass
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
os.environ.setdefault("QUALITY_PRESET", "balanced")
os.environ["WORKER_ID"] = "kaggle-t4"
os.environ["NEXORRA_PIPELINE"] = "gpu"
print("secrets loaded (values hidden)")
"""
)

# ── Cell 6 ── Optional HF login ───────────────────────────────────────────────
code(
    """\
import os
from huggingface_hub import login

hf_token = ""
try:
    from kaggle_secrets import UserSecretsClient
    hf_token = UserSecretsClient().get_secret("HF_TOKEN") or ""
except Exception:
    pass
if not hf_token:
    try:
        from google.colab import userdata
        hf_token = userdata.get("HF_TOKEN") or ""
    except Exception:
        pass
hf_token = hf_token or os.environ.get("HF_TOKEN", "")
if hf_token:
    os.environ["HF_TOKEN"] = hf_token
    login(token=hf_token)
    print("Hugging Face login OK")
else:
    print("HF_TOKEN not set (optional for TripoSR public weights)")
"""
)

# ── Cell 7 ── Load models ─────────────────────────────────────────────────────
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

# rembg u2net (cached after first download)
t0 = time.perf_counter()
from rembg import new_session
_rembg_session = new_session("u2net")
print(f"rembg  loaded in {time.perf_counter()-t0:.1f}s")

# OpenCLIP ViT-B-32 on CPU to preserve T4 VRAM for TripoSR
t0 = time.perf_counter()
import open_clip
_clip_model, _, _clip_preprocess = open_clip.create_model_and_transforms(
    "ViT-B-32", pretrained="openai"
)
print(f"OpenCLIP loaded in {time.perf_counter()-t0:.1f}s (CPU)")

# TripoSR provider — weights cached in HF cache between jobs
t0 = time.perf_counter()
from providers import get_provider
_provider = get_provider()
_provider.load()
print(f"Provider '{_provider.name}' loaded in {time.perf_counter()-t0:.1f}s on {device}")
print(f"VRAM used: {torch.cuda.memory_allocated()/1024**2:.0f} MB")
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
    # Create a simple red square as placeholder
    img = Image.new("RGB", (512, 512), (200, 50, 50))
    img.save(str(SAMPLE))
    print("Created placeholder sample.jpg (upload a real photo for a meaningful test)")

from nexorra_worker import preprocess_image, stage_generating, stage_quality_report

rgba_bytes, meta = preprocess_image(SAMPLE.read_bytes(), remove_bg=True, debug_dir=OUT_DIR)
print(f"foreground ratio : {meta.get('foreground_ratio')}")
print(f"bg_edge_density  : {meta.get('bg_edge_density')}")

glb_bytes, _obj, _stl = stage_generating(rgba_bytes, OUT_DIR)
glb_path = OUT_DIR / "smoke_test.glb"
glb_path.write_bytes(glb_bytes)
print(f"GLB size         : {glb_path.stat().st_size:,} bytes")

qr_bytes = stage_quality_report(glb_bytes, SAMPLE.read_bytes(), category="object")
import json
qr = json.loads(qr_bytes)
print(f"Quality passed   : {len(qr['passed'])}")
print(f"Quality warnings : {len(qr['warnings'])}")
print(f"Quality failed   : {len(qr['failed'])}")
print("smoke test PASSED")
"""
)

# ── Cell 9 ── Backend preflight ───────────────────────────────────────────────
code(
    """\
import importlib, os, sys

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

# ── Cell 10 ── Start worker ───────────────────────────────────────────────────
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
print("Model weights stay cached between jobs — no reload overhead.")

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
