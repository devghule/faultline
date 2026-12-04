"""Shared fixtures: a real, freshly migrated Postgres (with pgvector) for integration tests.

CI: Testcontainers (pgvector/pgvector:pg17). Locally without Docker: set TEST_ADMIN_DATABASE_URL
to a superuser connection; a throwaway database is created per test session.
"""

import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import psycopg
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

API_DIR = Path(__file__).resolve().parents[1]


def _migrate(url: str) -> None:
    env = {**os.environ, "FAULTLINE_DATABASE_URL": url}
    subprocess.run(
        ["alembic", "upgrade", "head"], cwd=API_DIR, env=env, check=True, capture_output=True
    )


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    admin = os.environ.get("TEST_ADMIN_DATABASE_URL")
    if admin:
        name = f"faultline_test_{uuid.uuid4().hex[:8]}"
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(f'CREATE DATABASE "{name}"')
        base = admin.rsplit("/", 1)[0]
        url = f"{base}/{name}".replace("postgresql://", "postgresql+psycopg://")
        _migrate(url)
        yield url
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(f'DROP DATABASE "{name}" WITH (FORCE)')
        return

    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("pgvector/pgvector:pg17", driver="psycopg") as pg:
        url = pg.get_connection_url()
        _migrate(url)
        yield url


@pytest.fixture
async def session(database_url: str) -> AsyncIterator[AsyncSession]:
    engine = create_async_engine(database_url)
    async with engine.begin() as conn:  # every DB test starts from empty tables
        await conn.execute(text("TRUNCATE incidents, alerts, incident_events, evidence CASCADE"))
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
    await engine.dispose()
