import sys
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "backend")]

from app.main import create_app
from app.services.storage import LocalStorage


def test_cors_allows_local_studio_origin_including_on_401(tmp_path, pg_pool):
    app = create_app(db=pg_pool, storage=LocalStorage(str(tmp_path)))
    client = TestClient(app)

    res = client.get("/projects", headers={"Origin": "http://localhost:8080"})
    assert res.status_code == 401
    assert res.headers.get("access-control-allow-origin") == "http://localhost:8080"
    assert res.headers.get("access-control-allow-credentials") == "true"

    preflight = client.options(
        "/projects",
        headers={
            "Origin": "http://localhost:8080",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers.get("access-control-allow-origin") == "http://localhost:8080"
