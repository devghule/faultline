import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.models import EMBEDDING_DIM, Alert, Incident

API_DIR = Path(__file__).resolve().parents[1]


def test_models_match_migrations(database_url: str) -> None:
    env = {**os.environ, "FAULTLINE_DATABASE_URL": database_url}
    result = subprocess.run(
        ["alembic", "check"], cwd=API_DIR, env=env, capture_output=True, text=True
    )
    assert "No new upgrade operations detected" in result.stdout + result.stderr


async def test_incident_with_alert_and_embedding(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    incident = Incident(
        title="t",
        status="open",
        severity="page",
        services=["order-service"],
        opened_at=now,
        last_activity_at=now,
    )
    incident.embedding = [0.0] * EMBEDDING_DIM
    session.add(incident)
    await session.flush()
    session.add(
        Alert(
            fingerprint="abc",
            alertname="HighErrorRate",
            status="firing",
            severity="page",
            labels={},
            annotations={},
            starts_at=now,
            incident_id=incident.id,
        )
    )
    await session.commit()
    loaded = (await session.execute(select(Alert).where(Alert.fingerprint == "abc"))).scalar_one()
    assert loaded.incident_id == incident.id


async def test_procrastinate_schema_is_installed(session: AsyncSession) -> None:
    n = (await session.execute(text("select count(*) from procrastinate_jobs"))).scalar_one()
    assert n == 0
