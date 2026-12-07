import pytest

from app.main import select_mongo_uri, validate_secrets


def test_select_mongo_uri_local_default():
    env = {
        "MONGODB_URI": "mongodb://127.0.0.1:27017/nexorra",
        "MONGODB_ATLAS_URI": "mongodb+srv://user:pass@cluster/nexorra",
    }
    assert select_mongo_uri(env) == "mongodb://127.0.0.1:27017/nexorra"
    assert select_mongo_uri({**env, "DB_MODE": "local"}) == "mongodb://127.0.0.1:27017/nexorra"


def test_select_mongo_uri_atlas():
    env = {
        "DB_MODE": "atlas",
        "MONGODB_URI": "mongodb://127.0.0.1:27017/nexorra",
        "MONGODB_ATLAS_URI": "mongodb+srv://user:pass@cluster/nexorra",
    }
    assert select_mongo_uri(env) == "mongodb+srv://user:pass@cluster/nexorra"


def test_select_mongo_uri_atlas_missing_raises():
    with pytest.raises(RuntimeError, match="MONGODB_ATLAS_URI"):
        select_mongo_uri({"DB_MODE": "atlas", "MONGODB_ATLAS_URI": ""})


def test_validate_secrets_rejects_missing_or_short():
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        validate_secrets({"JWT_SECRET": "short", "WORKER_TOKEN": "x" * 48})
    with pytest.raises(RuntimeError, match="WORKER_TOKEN"):
        validate_secrets({"JWT_SECRET": "x" * 48, "WORKER_TOKEN": "short"})
    validate_secrets({"JWT_SECRET": "x" * 32, "WORKER_TOKEN": "y" * 32})
