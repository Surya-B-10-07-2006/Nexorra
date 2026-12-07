"""Real GPU reconstruction. Skipped unless NEXORRA_GPU=1 (not set in CI)."""

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("NEXORRA_GPU") != "1", reason="GPU integration is opt-in")


def test_one_sample_image_through_triposr(tmp_path: Path):
    sample = Path(os.environ.get("NEXORRA_SAMPLE", "samples/object.png"))
    image = sample.read_bytes()
    from nexorra_worker import stage_generating, stage_removing_background

    mask = stage_removing_background(image, tmp_path)
    assert mask[:4] == b"\x89PNG"
    glb, obj, stl = stage_generating(image, tmp_path)
    assert glb[:4] == b"glTF"
    assert b"\nv " in obj or obj.startswith(b"v ")
    assert b"solid" in stl or stl[:5] == b"solid" or len(stl) > 84
