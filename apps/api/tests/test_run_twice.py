"""Every background job may run twice (retries, a sweeper racing the original job, a worker
killed after its commit). Running each one twice must leave the same database state."""

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.evidence import Collected, store
from faultline_api.incidents import group_alert, record_resolution, resolve_incident
from faultline_api.ingest import AmWebhook, ingest
from faultline_api.investigation import create_investigation, fail_stale_investigations
from faultline_api.models import Evidence, Incident, IncidentEvent, Investigation
from faultline_api.retention import prune
from faultline_api.service_graph import ServiceGraph

GRAPH = ServiceGraph(frozenset({("order-service", "payment-service")}))
NOW = datetime.now(UTC)
DAY = timedelta(days=1)


def alert(fp: str, status: str = "firing") -> AmWebhook:
    body: dict[str, Any] = {
        "status": status,
        "labels": {"alertname": "HighErrorRate", "job": "target/payment-service"},
        "annotations": {"summary": "errors"},
        "startsAt": NOW.isoformat(),
        "endsAt": (NOW + timedelta(minutes=5)).isoformat()
        if status == "resolved"
        else "0001-01-01T00:00:00Z",
        "fingerprint": fp,
    }
    return AmWebhook.model_validate({"status": status, "alerts": [body]})


async def count(session: AsyncSession, model: type[Any]) -> int:
    return int(await session.scalar(select(func.count()).select_from(model)) or 0)


async def test_grouping_resolution_and_auto_resolve_are_idempotent(session: AsyncSession) -> None:
    [firing] = await ingest(session, alert("fp-twice"))
    await session.commit()
    for _ in range(2):
        async with session.begin():
            await group_alert(session, firing.alert_id, GRAPH, timedelta(minutes=10))
    assert await count(session, Incident) == 1

    await ingest(session, alert("fp-twice", "resolved"))
    await session.commit()
    for _ in range(2):
        async with session.begin():
            await record_resolution(session, firing.alert_id)
    events = await count(session, IncidentEvent)

    incident_id = await session.scalar(select(Incident.id))
    assert incident_id is not None
    await session.commit()  # end the read transaction before the explicit ones below
    results = []
    for _ in range(2):
        async with session.begin():
            results.append(await resolve_incident(session, incident_id, "auto", NOW))
    assert results == [True, False]
    async with session.begin():
        await record_resolution(session, firing.alert_id)
    assert await count(session, IncidentEvent) == events + 1  # only the status change was added


async def test_evidence_store_twice_keeps_stable_rows(session: AsyncSession) -> None:
    inc = Incident(
        title="t", services=["payment-service"], opened_at=NOW, last_activity_at=NOW, status="open"
    )
    session.add(inc)
    await session.commit()
    item: dict[str, Any] = {
        "kind": "metric_window",
        "service": "payment-service",
        "title": "5xx",
        "source": "prometheus",
        "query": "q",
        "data": {"summary": {}},
        "link": None,
        "dedupe_key": "metric:payment-service:error_ratio",
    }
    for _ in range(2):
        async with session.begin():
            await store(session, inc, Collected(evidence=[dict(item)]), NOW, NOW)
    ids = (await session.scalars(select(Evidence.id))).all()
    assert len(ids) == 1


async def test_sweeper_and_retention_are_idempotent(session: AsyncSession) -> None:
    inc = Incident(
        title="t", services=["payment-service"], opened_at=NOW, last_activity_at=NOW, status="open"
    )
    session.add(inc)
    await session.flush()
    inv = await create_investigation(session, inc.id, "opened", None)
    inv.status = "running"
    inv.started_at = NOW - DAY
    await session.commit()

    async with session.begin():
        assert await fail_stale_investigations(session, NOW, timedelta(minutes=15)) == [inv.id]
    async with session.begin():
        assert await fail_stale_investigations(session, NOW, timedelta(minutes=15)) == []
    assert (await session.get_one(Investigation, inv.id)).status == "failed"
    await session.commit()

    windows = {"jobs_after": 7 * DAY, "cache_after": 30 * DAY, "evidence_after": 30 * DAY}
    async with session.begin():
        await prune(session, NOW, **windows)
    async with session.begin():
        second = await prune(session, NOW, **windows)
    assert (second.cache_entries, second.evidence_trimmed) == (0, 0)
