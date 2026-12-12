"""Every migration after the initial schema must downgrade and upgrade cleanly (CONTRIBUTING:
expand/contract). Runs against its own throwaway database on the test Postgres server."""

import os
import subprocess
import uuid
from pathlib import Path

import psycopg
from sqlalchemy.engine import make_url

API_DIR = Path(__file__).resolve().parents[1]


def _alembic(url: str, *args: str) -> None:
    env = {**os.environ, "FAULTLINE_DATABASE_URL": url}
    subprocess.run(["alembic", *args], cwd=API_DIR, env=env, check=True, capture_output=True)


def test_migrations_upgrade_downgrade_upgrade(database_url: str) -> None:
    server = make_url(database_url)
    admin = server.set(drivername="postgresql", database="postgres").render_as_string(
        hide_password=False
    )
    name = f"faultline_migrations_{uuid.uuid4().hex[:8]}"
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{name}"')
    url = server.set(database=name).render_as_string(hide_password=False)
    try:
        _alembic(url, "upgrade", "head")
        # 0001 also installs Procrastinate's schema, which has no downgrade; stop above it.
        _alembic(url, "downgrade", "0001")
        _alembic(url, "upgrade", "head")
    finally:
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
