import io
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
WORKER_DIR = ROOT / "worker"
if str(WORKER_DIR) not in sys.path:
    sys.path.insert(0, str(WORKER_DIR))

from app.main import create_app
from app.services.storage import LocalStorage
from nexorra_worker import preprocess_image


def _image_bytes(w: int, h: int, fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (120, 160, 200)).save(buf, format=fmt)
    return buf.getvalue()


def _authed_project(tmp_path, pg_pool):
    app = create_app(db=pg_pool, storage=LocalStorage(str(tmp_path)))
    client = TestClient(app)
    res = client.post("/auth/signup", json={"name": "Tester", "email": "t@nexorra.local", "password": "Password123!"})
    token = res.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    pid = client.post("/projects", json={"name": "Upload Test"}, headers=headers).json()["id"]
    return client, headers, pid


def test_480x639_accepted_and_preprocessed_to_512(tmp_path, pg_pool):
    client, headers, pid = _authed_project(tmp_path, pg_pool)
    jpg_bytes = _image_bytes(480, 639, "JPEG")
    res = client.post(
        f"/projects/{pid}/assets",
        headers=headers,
        files=[("files", ("Thor 2.jpg", jpg_bytes, "image/jpeg"))],
    )
    assert res.status_code == 200
    asset = res.json()["assets"][0]
    assert asset["width"] == 480
    assert asset["height"] == 639
    assert any("Low resolution: 480×639" in tip for tip in asset["scores"]["tips"])

    model_input, meta = preprocess_image(jpg_bytes, remove_bg=False)
    assert meta["original_size"] == [480, 639]
    assert meta["model_input_size"] == [512, 512]
    with Image.open(io.BytesIO(model_input)) as out_img:
        assert out_img.size == (512, 512)
        assert out_img.mode == "RGB"


def test_200x200_accepted_with_warning(tmp_path, pg_pool):
    client, headers, pid = _authed_project(tmp_path, pg_pool)
    webp_bytes = _image_bytes(200, 200, "WEBP")
    res = client.post(
        f"/projects/{pid}/assets",
        headers=headers,
        files=[("files", ("small.webp", webp_bytes, "image/webp"))],
    )
    assert res.status_code == 200
    asset = res.json()["assets"][0]
    assert any("Low resolution: 200×200" in tip for tip in asset["scores"]["tips"])


def test_100x100_rejected(tmp_path, pg_pool):
    client, headers, pid = _authed_project(tmp_path, pg_pool)
    png_bytes = _image_bytes(100, 100, "PNG")
    res = client.post(
        f"/projects/{pid}/assets",
        headers=headers,
        files=[("files", ("tiny.png", png_bytes, "image/png"))],
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "UPLOAD_RES"
    assert "128 px" in res.json()["error"]["message"]


def test_corrupt_file_rejected(tmp_path, pg_pool):
    client, headers, pid = _authed_project(tmp_path, pg_pool)
    res = client.post(
        f"/projects/{pid}/assets",
        headers=headers,
        files=[("files", ("corrupt.jpg", b"not-an-image-at-all", "image/jpeg"))],
    )
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "UPLOAD_TYPE"
