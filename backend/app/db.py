"""Postgres connection pool helpers using psycopg v3."""

from __future__ import annotations

import os
from typing import Mapping

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def select_database_url(env: Mapping[str, str] | None = None) -> str:
    """Return DATABASE_URL from the environment (Supabase Session/Transaction pooler)."""
    source = os.environ if env is None else env
    url = source.get("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL must be set")
    return url


def create_pool(
    database_url: str,
    min_size: int = 1,
    max_size: int = 10,
    open_pool: bool = True,
) -> ConnectionPool:
    """Create a psycopg3 ConnectionPool configured for dict rows and Supabase poolers."""
    return ConnectionPool(
        conninfo=database_url,
        min_size=min_size,
        max_size=max_size,
        kwargs={
            "row_factory": dict_row,
            # Disable server-side prepared statements for compatibility with Supabase Transaction pooler.
            "prepare_threshold": None,
        },
        open=open_pool,
    )
