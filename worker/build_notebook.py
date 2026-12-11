#!/usr/bin/env python3
"""Generate the Kaggle and Colab GPU worker notebooks from shared cells."""

import json
from pathlib import Path

TRIPOSR_COMMIT = "107cefdc244c39106fa830359024f6a2f1c78871"
REPO_URL = "https://github.com/Surya-B-10-07-2006/Nexorra.git"
SECRETS = ("DATABASE_URL", "BACKEND_URL", "WORKER_TOKEN")


def _markdown(platform: str) -> dict:
    if platform == "kaggle":
        source = (
            "# Nexorra GPU worker (Kaggle)\n\n"
            "**Setup checklist**\n"
            "- Turn Internet on and select a GPU accelerator.\n"
            "- Add `DATABASE_URL`, `BACKEND_URL`, and `WORKER_TOKEN` in Kaggle Secrets.\n"
            "- Set `BACKEND_URL` to the current ngrok URL with no trailing spaces or newlines.\n"
            "- Run the cells from top to bottom.\n"
        )
    else:
        source = (
            "# Nexorra GPU worker (Colab backup)\n\n"
            "**Backup. Not verified on Colab until its first run.**\n\n"
            "**Setup checklist**\n"
            "- Turn Internet on and set Runtime → Change runtime type → T4 GPU.\n"
            "- Add `DATABASE_URL`, `BACKEND_URL`, and `WORKER_TOKEN` in the Secrets tab; turn on "
            "\"Notebook access\" for each.\n"
            "- Set `BACKEND_URL` to the current ngrok URL with no trailing spaces or newlines.\n"
            "- Run the cells from top to bottom.\n"
        )
    return {
        "cell_type": "markdown",
        "id": "setup-checklist",
        "metadata": {},
        "source": source.splitlines(keepends=True),
    }


def _gpu_check(platform: str) -> str:
    if platform == "colab":
        return """\
import importlib.metadata
import sys

import torch

try:
    transformers_version = importlib.metadata.version("transformers")
except importlib.metadata.PackageNotFoundError:
    transformers_version = "not installed"
print("Python      :", sys.version)
print("PyTorch     :", torch.__version__)
print("CUDA        :", torch.version.cuda)
print("Transformers:", transformers_version)
if not torch.cuda.is_available():
    raise SystemExit("No GPU found. Set Runtime, Change runtime type, T4 GPU, then re-run.")
print("GPU         :", torch.cuda.get_device_name(0))
"""
    return """\
import sys

import torch

print("Python :", sys.version)
print("PyTorch:", torch.__version__)
print("CUDA   :", torch.cuda.is_available())
if torch.cuda.is_available():
    print("GPU    :", torch.cuda.get_device_name(0))
    print("VRAM   :", round(torch.cuda.get_device_properties(0).total_memory / 1024**3, 1), "GB")
else:
    raise SystemExit("No CUDA device found. Switch to a GPU runtime and re-run.")
"""


def _install_and_clone(platform: str) -> str:
    work_dir = "/kaggle/working" if platform == "kaggle" else "/content"
    torchmcubes_error = ""
    if platform == "colab":
        torchmcubes_error = """\
try:
    pip("--no-build-isolation", "git+https://github.com/tatsy/torchmcubes.git")
except subprocess.CalledProcessError as exc:
    raise SystemExit(
        "torchmcubes build failed in this Colab runtime. "
        f"Python={sys.version.split()[0]}, torch={torch.__version__}, CUDA={torch.version.cuda}. "
        "Try Kaggle or an older Colab runtime version."
    ) from exc
"""
    else:
        torchmcubes_error = """\
pip("--no-build-isolation", "git+https://github.com/tatsy/torchmcubes.git")
"""
    return f"""\
import importlib.metadata
import os
import shutil
import subprocess
import sys

import torch

WORK_DIR = {work_dir!r}
os.environ["WORK_DIR"] = WORK_DIR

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
    "transformers>=4.35.0,<5",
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

TRIPOSR_DIR = os.path.join(WORK_DIR, "TripoSR")
TRIPOSR_COMMIT = {TRIPOSR_COMMIT!r}
if not os.path.isdir(os.path.join(TRIPOSR_DIR, ".git")):
    if os.path.isdir(TRIPOSR_DIR):
        shutil.rmtree(TRIPOSR_DIR)
    subprocess.check_call(
        ["git", "clone", "--depth", "1", "https://github.com/VAST-AI-Research/TripoSR.git", TRIPOSR_DIR]
    )
subprocess.check_call(["git", "-C", TRIPOSR_DIR, "fetch", "--depth", "1", "origin", TRIPOSR_COMMIT])
subprocess.check_call(["git", "-C", TRIPOSR_DIR, "checkout", "--detach", TRIPOSR_COMMIT])

{torchmcubes_error}
REPO_URL = {REPO_URL!r}
REPO_DIR = os.path.join(WORK_DIR, "nexorra")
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
    print(f"{{display_name}}: {{importlib.metadata.version(distribution)}}")
"""


def _load_secrets(platform: str) -> str:
    if platform == "kaggle":
        return f"""\
import os

from kaggle_secrets import UserSecretsClient

secrets = UserSecretsClient()
for key in {SECRETS!r}:
    try:
        value = (secrets.get_secret(key) or "").strip()
    except Exception as exc:
        raise RuntimeError(f"{{key}} is missing from Kaggle Secrets.") from exc
    if not value:
        raise RuntimeError(f"{{key}} is missing from Kaggle Secrets.")
    os.environ[key] = value
os.environ["MODEL_BACKEND"] = "triposr"
"""
    return f"""\
import os

from google.colab import userdata

for key in {SECRETS!r}:
    try:
        value = (userdata.get(key) or "").strip()
    except Exception as exc:
        raise RuntimeError(
            f'{{key}} is missing or unavailable. Add it in the Secrets tab and turn on "Notebook access".'
        ) from exc
    if not value:
        raise RuntimeError(
            f'{{key}} is missing or unavailable. Add it in the Secrets tab and turn on "Notebook access".'
        )
    os.environ[key] = value
os.environ["MODEL_BACKEND"] = "triposr"
"""


def _load_provider(platform: str) -> str:
    work_dir = "/kaggle/working" if platform == "kaggle" else "/content"
    return f"""\
import importlib
import os
import sys

WORK_DIR = {work_dir!r}
for path in (
    os.path.join(WORK_DIR, "nexorra", "backend"),
    os.path.join(WORK_DIR, "nexorra", "worker"),
    os.path.join(WORK_DIR, "TripoSR"),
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
print(f"Provider '{{provider.name}}' loaded")
"""


def _poll_worker() -> str:
    return """\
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


def build_cells(platform: str) -> list[dict]:
    if platform not in {"kaggle", "colab"}:
        raise ValueError(f"Unsupported notebook platform: {platform}")
    sources = (
        _gpu_check(platform),
        _install_and_clone(platform),
        _load_secrets(platform),
        _load_provider(platform),
        _poll_worker(),
    )
    cells = [_markdown(platform)]
    for index, source in enumerate(sources):
        cells.append(
            {
                "cell_type": "code",
                "execution_count": None,
                "id": f"worker-{index}",
                "metadata": {},
                "outputs": [],
                "source": source.splitlines(keepends=True),
            }
        )
    return cells


def write_notebook(platform: str) -> Path:
    nb = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "accelerator": "GPU",
            "language_info": {"name": "python"},
        },
        "cells": build_cells(platform),
    }
    out = Path(__file__).resolve().parent / f"{platform}_worker.ipynb"
    out.write_text(json.dumps(nb, indent=2) + "\n", encoding="utf-8")
    return out


if __name__ == "__main__":
    for target_platform in ("kaggle", "colab"):
        print(write_notebook(target_platform))
