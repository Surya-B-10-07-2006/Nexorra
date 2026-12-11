#!/usr/bin/env python3
"""Write kaggle_worker.ipynb. Run with: python worker/build_notebook.py"""

import json
from pathlib import Path

cells = []


def md(source: str) -> None:
    cells.append(
        {
            "cell_type": "markdown",
            "id": f"cell-{len(cells)}",
            "metadata": {},
            "source": source.splitlines(keepends=True),
        }
    )


def code(source: str) -> None:
    cells.append(
        {
            "cell_type": "code",
            "execution_count": None,
            "id": f"cell-{len(cells)}",
            "metadata": {},
            "outputs": [],
            "source": source.splitlines(keepends=True),
        }
    )


md(
    "# Nexorra GPU worker (Kaggle only)\n\n"
    "**Runtime:** Internet On and GPU on.\n\n"
    "Add these three Kaggle Secrets: `DATABASE_URL`, `BACKEND_URL`, and `WORKER_TOKEN`.\n\n"
    "Set `BACKEND_URL` to the current ngrok URL with no trailing spaces or newlines.\n"
)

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

code(
    """\
import importlib.metadata
import os
import shutil
import subprocess
import sys

def pip(*args):
    res = subprocess.run(
        [sys.executable, "-m", "pip", "install", "--quiet", *args],
        text=True,
        capture_output=True,
    )
    if res.returncode != 0:
        print(res.stdout[-2000:])
        print(res.stderr[-2000:])
        raise subprocess.CalledProcessError(res.returncode, res.args)

pip("numpy>=1.24,<2.0", "scipy>=1.11,<2.0")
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

subprocess.run(["apt-get", "update", "-qq"], check=False)
subprocess.run(["apt-get", "install", "-y", "-qq", "libegl1", "libgl1"], check=False)

TRIPOSR_DIR = "/kaggle/working/TripoSR"
TRIPOSR_COMMIT = "107cefdc244c39106fa830359024f6a2f1c78871"
if not os.path.isdir(os.path.join(TRIPOSR_DIR, ".git")):
    if os.path.isdir(TRIPOSR_DIR):
        shutil.rmtree(TRIPOSR_DIR)
    subprocess.check_call(
        ["git", "clone", "--depth", "1", "https://github.com/VAST-AI-Research/TripoSR.git", TRIPOSR_DIR]
    )
subprocess.check_call(["git", "-C", TRIPOSR_DIR, "fetch", "--depth", "1", "origin", TRIPOSR_COMMIT])
subprocess.check_call(["git", "-C", TRIPOSR_DIR, "checkout", "--detach", TRIPOSR_COMMIT])

pip("--no-build-isolation", "git+https://github.com/tatsy/torchmcubes.git")

REPO_URL = "https://github.com/Surya-B-10-07-2006/Nexorra.git"
REPO_DIR = "/kaggle/working/nexorra"
NEXORRA_REF = os.environ.get("NEXORRA_REF", "worker-stable").strip() or "worker-stable"
if not os.path.isfile(os.path.join(REPO_DIR, "worker", "nexorra_worker.py")):
    if os.path.isdir(REPO_DIR):
        shutil.rmtree(REPO_DIR)
    subprocess.check_call(["git", "clone", REPO_URL, REPO_DIR])
else:
    subprocess.check_call(["git", "-C", REPO_DIR, "fetch", "--all", "--tags"])
subprocess.check_call(["git", "-C", REPO_DIR, "checkout", NEXORRA_REF])

for display_name, distribution in (
    ("torch", "torch"),
    ("transformers", "transformers"),
    ("rembg", "rembg"),
    ("open_clip", "open_clip_torch"),
    ("trimesh", "trimesh"),
):
    print(f"{display_name}: {importlib.metadata.version(distribution)}")
"""
)

code(
    """\
import os

from kaggle_secrets import UserSecretsClient

secrets = UserSecretsClient()
for key in ("DATABASE_URL", "BACKEND_URL", "WORKER_TOKEN"):
    value = (secrets.get_secret(key) or "").strip()
    if not value:
        raise RuntimeError(f"{key} is required")
    os.environ[key] = value
os.environ["MODEL_BACKEND"] = "triposr"
"""
)

code(
    """\
import importlib
import os
import sys

for path in (
    "/kaggle/working/nexorra/backend",
    "/kaggle/working/nexorra/worker",
    "/kaggle/working/TripoSR",
):
    sys.path_importer_cache.pop(path, None)
    if path not in sys.path:
        sys.path.insert(0, path)
importlib.invalidate_caches()

from rembg import new_session
import nexorra_worker

nexorra_worker._REMBG_SESSION = new_session("u2net")

from nexorra_worker import preflight_backend

preflight_backend(os.environ["BACKEND_URL"], os.environ["WORKER_TOKEN"])

from providers import get_provider

provider = get_provider()
provider.load()
print(f"Provider '{provider.name}' loaded")
"""
)

code(
    """\
import os

from app.db import create_pool, select_database_url
from nexorra_worker import poll_forever

pool = create_pool(select_database_url())
print("Connected to Supabase Postgres. Polling for jobs.")
try:
    poll_forever(
        pool,
        worker_id="kaggle-t4",
        backend=os.environ["BACKEND_URL"],
        token=os.environ["WORKER_TOKEN"],
        pipeline="gpu",
    )
finally:
    pool.close()
"""
)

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

out = Path(__file__).resolve().parent / "kaggle_worker.ipynb"
out.write_text(json.dumps(nb, indent=2) + "\n", encoding="utf-8")
print(out)
