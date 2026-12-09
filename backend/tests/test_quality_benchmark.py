import io
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
WORKER_DIR = ROOT / "worker"
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from app.services.meshops import parse_glb_summary
from evaluation.quality_benchmark import evaluate_reconstruction, parse_glb_metrics
from nexorra_worker import _minimal_mock_glb, preprocess_image
from providers.triposr import QUALITY_PRESETS, resolve_quality_preset


def test_quality_presets_and_overrides(monkeypatch):
    monkeypatch.delenv("QUALITY_PRESET", raising=False)
    monkeypatch.delenv("MC_RESOLUTION", raising=False)
    assert set(QUALITY_PRESETS) == {"fast", "balanced", "high"}
    assert resolve_quality_preset("fast")["mc_resolution"] == 192
    assert resolve_quality_preset("balanced")["mc_resolution"] == 256
    assert resolve_quality_preset("high")["mc_resolution"] == 320

    monkeypatch.setenv("MC_RESOLUTION", "128")
    assert resolve_quality_preset("high")["mc_resolution"] == 128


def test_preprocess_preserves_existing_alpha_without_rembg(monkeypatch):
    # If rembg were called, fail immediately
    monkeypatch.setitem(sys.modules, "rembg", None)

    rgba = Image.new("RGBA", (120, 120), (0, 0, 0, 0))
    for y in range(20, 100):
        for x in range(20, 100):
            rgba.putpixel((x, y), (220, 40, 40, 255))
    buf = io.BytesIO()
    rgba.save(buf, format="PNG")

    out_bytes, meta = preprocess_image(buf.getvalue(), remove_bg=True)
    assert meta["model_input_size"] == [512, 512]
    with Image.open(io.BytesIO(out_bytes)) as out_img:
        assert out_img.mode == "RGBA"
        assert out_img.getpixel((0, 0))[3] == 0
        assert out_img.getpixel((256, 256))[3] > 200


def test_preprocess_applies_exif_orientation():
    # Create a 200x100 image with EXIF Orientation=6 (rotate 90 CW -> becomes 100x200)
    img = Image.new("RGB", (200, 100), (180, 40, 40))
    exif = Image.Exif()
    exif[274] = 6  # Orientation tag
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes())

    _out, meta = preprocess_image(buf.getvalue(), remove_bg=False)
    assert meta["original_size"] == [100, 200]


def test_evaluate_reconstruction_and_meshops_glb_summary():
    glb = _minimal_mock_glb()
    summary = parse_glb_summary(glb)
    assert summary["version"] == 2
    assert summary["vertices"] == 3
    assert summary["triangles"] == 1

    img_buf = io.BytesIO()
    Image.new("RGB", (64, 64), (200, 30, 30)).save(img_buf, format="PNG")

    report = evaluate_reconstruction(glb, input_image_bytes=img_buf.getvalue(), category="mug")
    assert report["failed"] == []
    assert report["metrics"]["vertex_count"] == 3
    assert report["metrics"]["triangle_count"] == 1
    assert "input_mean_fg_rgb" in report["metrics"]
    assert len(report["limitations"]) >= 1

    with pytest.raises(ValueError, match="Invalid GLB"):
        parse_glb_metrics(b"not-a-glb")
