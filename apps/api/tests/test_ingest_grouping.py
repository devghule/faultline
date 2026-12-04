from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.incidents import group_alert, record_resolution
from faultline_api.ingest import AmWebhook, ingest
from faultline_api.models import Alert, Incident, IncidentEvent
from faultline_api.service_graph import ServiceGraph

GRAPH = ServiceGraph(frozenset({("order-service", "payment-service")}))
WINDOW = timedelta(minutes=10)


def payload(*alerts: dict[str, Any], status: str = "firing") -> AmWebhook:
    return AmWebhook.model_validate({"status": status, "alerts": list(alerts)})


def am_alert(
    fp: str,
    job: str,
    name: str = "HighErrorRate",
    status: str = "firing",
    starts: datetime | None = None,
) -> dict[str, Any]:
    starts = starts or datetime.now(UTC)
    return {
        "status": status,
        "labels": {"alertname": name, "job": job, "severity": "page"},
        "annotations": {"summary": f"{job}: errors"},
        "startsAt": starts.isoformat(),
        "endsAt": (starts + timedelta(minutes=5)).isoformat()
        if status == "resolved"
        else "0001-01-01T00:00:00Z",
        "fingerprint": fp,
    }


async def test_resends_are_deduplicated_and_resolution_is_a_transition(
    session: AsyncSession,
) -> None:
    starts = datetime.now(UTC)
    first = await ingest(
        session, payload(am_alert("fp-dedupe", "target/payment-service", starts=starts))
    )
    again = await ingest(
        session, payload(am_alert("fp-dedupe", "target/payment-service", starts=starts))
    )
    resolved = await ingest(
        session,
        payload(am_alert("fp-dedupe", "target/payment-service", status="resolved", starts=starts)),
    )
    await session.commit()
    assert [r.transition for r in first + again + resolved] == [
        "new_firing",
        "unchanged",
        "resolved",
    ]
    count = (
        await session.execute(select(func.count()).where(Alert.fingerprint == "fp-dedupe"))
    ).scalar_one()
    assert count == 1
    alert = (
        await session.execute(select(Alert).where(Alert.fingerprint == "fp-dedupe"))
    ).scalar_one()
    assert alert.service == "payment-service"
    assert alert.ends_at is not None


async def test_grouping_by_time_and_dependency(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    [pay] = await ingest(session, payload(am_alert("fp-pay", "target/payment-service", starts=now)))
    [order] = await ingest(
        session, payload(am_alert("fp-order", "target/order-service", "HighLatencyP95", starts=now))
    )
    [other] = await ingest(
        session, payload(am_alert("fp-worker", "target/notification-worker", starts=now))
    )
    await session.commit()

    async with session.begin():
        first = await group_alert(session, pay.alert_id, GRAPH, WINDOW)
    async with session.begin():
        joined = await group_alert(session, order.alert_id, GRAPH, WINDOW)
    async with session.begin():
        separate = await group_alert(session, other.alert_id, GRAPH, WINDOW)
    async with session.begin():
        repeat = await group_alert(session, pay.alert_id, GRAPH, WINDOW)

    assert first is not None
    assert joined is not None
    assert separate is not None
    assert first.created
    assert not joined.created
    assert joined.incident_id == first.incident_id
    assert joined.new_service
    assert separate.created
    assert separate.incident_id != first.incident_id
    assert repeat is None  # idempotent

    incident = await session.get_one(Incident, first.incident_id)
    await session.refresh(incident)
    assert sorted(incident.services) == ["order-service", "payment-service"]
    kinds = (
        await session.execute(
            select(IncidentEvent.kind).where(IncidentEvent.incident_id == first.incident_id)
        )
    ).scalars()
    assert sorted(kinds) == ["alert_firing", "alert_firing", "status_change"]


async def test_resolution_adds_a_timeline_event(session: AsyncSession) -> None:
    starts = datetime.now(UTC)
    [a] = await ingest(
        session, payload(am_alert("fp-res", "target/inventory-service", starts=starts))
    )
    await session.commit()
    async with session.begin():
        grouped = await group_alert(session, a.alert_id, GRAPH, WINDOW)
    await ingest(
        session,
        payload(am_alert("fp-res", "target/inventory-service", status="resolved", starts=starts)),
    )
    await session.commit()
    async with session.begin():
        assert await record_resolution(session, a.alert_id) == (grouped and grouped.incident_id)
    titles = (
        await session.execute(
            select(IncidentEvent.title).where(
                IncidentEvent.incident_id == (grouped and grouped.incident_id)
            )
        )
    ).scalars()
    assert "HighErrorRate resolved" in list(titles)


@dataclass
class WebhookClient:
    http: TestClient
    deferred: list[tuple[str, str]]


@pytest.fixture
def client(database_url: str, monkeypatch: pytest.MonkeyPatch) -> WebhookClient:
    """Webhook client on the test database; job enqueueing is recorded instead of sent."""
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from faultline_api import db, jobs
    from faultline_api.main import create_app

    deferred: list[tuple[str, str]] = []

    async def fake_group(alert_id: str) -> None:
        deferred.append(("group", alert_id))

    async def fake_resolved(alert_id: str) -> None:
        deferred.append(("resolved", alert_id))

    monkeypatch.setattr(jobs.group_alert_task, "defer_async", fake_group)
    monkeypatch.setattr(jobs.alert_resolved_task, "defer_async", fake_resolved)

    async def session_override() -> AsyncIterator[AsyncSession]:
        engine = create_async_engine(database_url)
        async with async_sessionmaker(engine, expire_on_commit=False)() as s:
            yield s
        await engine.dispose()

    app = create_app()
    app.dependency_overrides[db.get_session] = session_override
    # No context manager: skips the lifespan, so no real job queue is opened.
    return WebhookClient(TestClient(app), deferred)


TOKEN = {"Authorization": "Bearer local-dev-webhook-token"}


def test_webhook_requires_the_token(client: WebhookClient) -> None:
    body = {"status": "firing", "alerts": [am_alert("fp-auth", "target/order-service")]}
    assert client.http.post("/webhooks/alertmanager", json=body).status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert client.http.post("/webhooks/alertmanager", json=body, headers=bad).status_code == 401


def test_webhook_stores_and_enqueues(client: WebhookClient) -> None:
    body = {"status": "firing", "alerts": [am_alert("fp-hook", "target/order-service")]}
    first = client.http.post("/webhooks/alertmanager", json=body, headers=TOKEN)
    second = client.http.post("/webhooks/alertmanager", json=body, headers=TOKEN)
    assert first.status_code == 202
    assert first.json() == {"received": 1, "changed": 1}
    assert second.json() == {"received": 1, "changed": 0}
    assert [kind for kind, _ in client.deferred] == ["group"]
    invalid = client.http.post("/webhooks/alertmanager", json={"status": "firing"}, headers=TOKEN)
    assert invalid.status_code == 422
