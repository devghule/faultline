"""Shared fixtures: a real, freshly migrated Postgres (with pgvector) for integration tests.

CI: Testcontainers (pgvector/pgvector:pg17). Locally without Docker: set TEST_ADMIN_DATABASE_URL
to a superuser connection; a throwaway database is created per test session.
"""

import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path

import psycopg
import pytest
from fastapi.testclient import TestClient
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
        await conn.execute(
            text(
                "TRUNCATE incidents, alerts, incident_events, evidence, investigations, demo_runs,"
                " hypotheses, hypothesis_feedback, llm_daily_usage, llm_cache CASCADE"
            )
        )
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        yield s
    await engine.dispose()


def make_client(database_url: str, **settings_overrides: object) -> TestClient:
    """API client on the test database. Skips the lifespan (no real job queue)."""
    from faultline_api import db
    from faultline_api.main import create_app
    from faultline_api.settings import Settings, get_settings

    async def session_override() -> AsyncIterator[AsyncSession]:
        engine = create_async_engine(database_url)
        async with async_sessionmaker(engine, expire_on_commit=False)() as s:
            yield s
        await engine.dispose()

    app = create_app()
    app.dependency_overrides[db.get_session] = session_override
    settings = Settings(faultline_database_url=database_url, **settings_overrides)  # type: ignore[arg-type]
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


ClientFactory = Callable[..., TestClient]


@pytest.fixture
def make_api(database_url: str) -> ClientFactory:
    return lambda **overrides: make_client(database_url, **overrides)
