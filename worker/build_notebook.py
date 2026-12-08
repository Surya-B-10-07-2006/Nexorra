#!/usr/bin/env python3
"""Write colab_worker.ipynb. Run with: npm run notebook"""

import json
from pathlib import Path

cells = []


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


md(
    "# Nexorra GPU worker\n\n"
    "Run this on a Colab T4. It installs the reconstruction stack, reads secrets, and polls the jobs table.\n"
    "The API never runs these models.\n"
)

code(
    """# Clone or update the repo if /content/nexorra is not already present.
import os, subprocess

REPO_DIR = "/content/nexorra"
if not os.path.isdir(REPO_DIR):
    repo_url = input("Git repo URL (or press Enter if you uploaded files to /content/nexorra): ").strip()
    if repo_url:
        subprocess.check_call(["git", "clone", repo_url, REPO_DIR])
    else:
        raise RuntimeError("/content/nexorra does not exist; clone or upload the repo first.")
print("repo ready:", REPO_DIR)
"""
)

code(
    """# Pinned/Python-3.13-compatible stack. Torch stays on the Colab T4 build when already installed.
import importlib.util, os, subprocess

def sh(cmd):
    subprocess.check_call(cmd, shell=True)

if importlib.util.find_spec("torch") is None:
    sh("pip install -q torch==2.4.1 --index-url https://download.pytorch.org/whl/cu121")
sh("pip install 'rembg[cpu]>=2.0.61' 'open_clip_torch>=2.26.1' 'trimesh>=4.5.1' 'psycopg[binary,pool]' pillow")
sh("pip install omegaconf einops transformers huggingface-hub imageio scikit-build-core pybind11 ninja")
sh("pip install --no-build-isolation git+https://github.com/tatsy/torchmcubes.git")
if not os.path.isdir("/content/TripoSR"):
    sh("git clone https://github.com/VAST-AI-Research/TripoSR.git /content/TripoSR")
    sh("git -C /content/TripoSR checkout d26c50a")
print("deps ready", importlib.util.find_spec("torch") is not None)
"""
)

code(
    """import os
from google.colab import userdata

def secret(name, prompt):
    try:
        value = userdata.get(name)
    except Exception:
        value = ""
    if not value:
        value = input(prompt).strip()
    if not value:
        raise RuntimeError(name + " is required")
    os.environ[name] = value
    return value

secret("DATABASE_URL", "DATABASE_URL (Supabase pooler postgresql://...): ")
secret("BACKEND_URL", "BACKEND_URL (tunnel URL, e.g. https://...trycloudflare.com): ")
secret("WORKER_TOKEN", "WORKER_TOKEN: ")
os.environ["WORKER_ID"] = "colab-t4"
os.environ["NEXORRA_PIPELINE"] = "gpu"
os.environ.setdefault("MC_RESOLUTION", "256")
print("secrets loaded")
"""
)

code(
    """# Download TripoSR weights once, before the poll loop, so the first job is not the first download.
import sys
if "/content/TripoSR" not in sys.path:
    sys.path.insert(0, "/content/TripoSR")
import torch
from tsr.system import TSR
device = "cuda" if torch.cuda.is_available() else "cpu"
TSR.from_pretrained("stabilityai/TripoSR", config_name="config.yaml", weight_name="model.ckpt").to(device)
print("weights cached on", device)
"""
)

code(
    """import sys
sys.path[:0] = ["/content/nexorra/backend", "/content/nexorra/worker", "/content/TripoSR"]
from nexorra_worker import main
main()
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

out = Path(__file__).resolve().parent / "colab_worker.ipynb"
out.write_text(json.dumps(nb, indent=2) + "\n")
print(out)
