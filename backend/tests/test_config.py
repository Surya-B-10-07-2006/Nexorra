import pytest

from app.db import select_database_url
from app.main import validate_secrets


def test_select_database_url_returns_pooler_url():
    env = {"DATABASE_URL": "postgresql://postgres.proj:pw@aws-0-us-east-1.pooler.supabase.com:6543/postgres"}
    assert select_database_url(env) == env["DATABASE_URL"]


def test_select_database_url_missing_raises():
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        select_database_url({"DATABASE_URL": ""})
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        select_database_url({})


def test_validate_secrets_rejects_missing_or_short_worker_token():
    with pytest.raises(RuntimeError, match="WORKER_TOKEN"):
        validate_secrets({"WORKER_TOKEN": "short"})
    with pytest.raises(RuntimeError, match="WORKER_TOKEN"):
        validate_secrets({})
    validate_secrets({"WORKER_TOKEN": "y" * 32})
