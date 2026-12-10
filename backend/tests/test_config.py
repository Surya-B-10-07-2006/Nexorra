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


def test_supabase_url_is_refused():
    """Confirm that a supabase.co or supabase.com TEST_DATABASE_URL is rejected before any DB call."""
    from conftest import _check_not_supabase

    with pytest.raises(RuntimeError, match="real Supabase host"):
        _check_not_supabase("postgresql://postgres:pw@db.abcdef.supabase.co:5432/postgres")
    with pytest.raises(RuntimeError, match="real Supabase host"):
        _check_not_supabase("postgresql://postgres:pw@db.abcdef.supabase.com:5432/postgres")
    _check_not_supabase("postgresql://postgres:pw@localhost:5432/nexorra_test")


def test_non_test_db_name_is_refused():
    """Confirm that a database name without 'test' is rejected before any DB call."""
    from conftest import _check_test_db_name

    with pytest.raises(RuntimeError, match="does not contain 'test'"):
        _check_test_db_name("postgresql://postgres:pw@localhost:5432/nexorra")
    _check_test_db_name("postgresql://postgres:pw@localhost:5432/nexorra_test")


def test_stub_does_not_replace_existing_auth_uid(pg_pool):
    """auth.uid() must not be overwritten if it already exists (idempotency guard)."""
    import os
    if not os.environ.get("TEST_DATABASE_URL", "").strip():
        pytest.skip("requires TEST_DATABASE_URL")

    marker_body = "SELECT '00000000-0000-0000-0000-000000000001'::uuid"
    stub_sql = (
        "CREATE OR REPLACE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql STABLE "
        f"AS $f$ {marker_body} $f$;"
    )
    from pathlib import Path
    stub_path = Path(__file__).resolve().parent / "supabase_auth_stub.sql"

    with pg_pool.connection() as conn:
        with conn.cursor() as cur:
            # Plant a marker body
            cur.execute(stub_sql)
            # Re-run the stub (should skip creation because function exists)
            cur.execute(stub_path.read_text(encoding="utf-8"))
            # Confirm the body is still the marker
            cur.execute(
                "SELECT prosrc FROM pg_proc p "
                "JOIN pg_namespace n ON n.oid = p.pronamespace "
                "WHERE n.nspname = 'auth' AND p.proname = 'uid'"
            )
            row = cur.fetchone()
        conn.commit()

    assert row is not None
    assert marker_body in (row.get("prosrc") or ""), (
        f"auth.uid() body was replaced by the stub. Got: {row}"
    )


def test_create_pool_timeout_and_max_idle_defaults_and_env(monkeypatch):
    from app.db import create_pool

    monkeypatch.delenv("DB_POOL_TIMEOUT", raising=False)
    monkeypatch.delenv("DB_POOL_MAX_IDLE", raising=False)
    pool = create_pool("postgresql://postgres:pw@localhost:5432/nexorra_test", open_pool=False)
    assert pool.timeout == 15.0
    assert pool.max_idle == 300.0

    monkeypatch.setenv("DB_POOL_TIMEOUT", "22.5")
    monkeypatch.setenv("DB_POOL_MAX_IDLE", "120")
    pool2 = create_pool("postgresql://postgres:pw@localhost:5432/nexorra_test", open_pool=False)
    assert pool2.timeout == 22.5
    assert pool2.max_idle == 120.0
