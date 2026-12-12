"""Background jobs (Procrastinate on Faultline's own Postgres, ADR 0002).

Run a worker:  procrastinate --app=faultline_api.jobs.app worker
"""

import contextlib
import functools
import logging
import uuid
from datetime import UTC, datetime, timedelta

import httpx
from procrastinate import App, PsycopgConnector
from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.db import get_sessionmaker
from faultline_api.evidence import EvidenceCollector, store, window_for
from faultline_api.incidents import (
    group_alert,
    quiet_incidents,
    record_resolution,
    resolve_incident,
    ungrouped_firing_alerts,
)
from faultline_api.investigation import (
    create_investigation,
    fail_stale_investigations,
    run_investigation,
)
from faultline_api.logs import setup_logging
from faultline_api.models import Incident, Investigation, InvestigationStatus
from faultline_api.retention import prune
from faultline_api.service_graph import ServiceGraphClient
from faultline_api.settings import get_settings
from faultline_api.telemetry import setup_tracing

log = logging.getLogger(__name__)
# This module is the worker's entry point and is imported by the API: set up both once here.
setup_tracing()
setup_logging(get_settings().log_level, get_settings().log_format)
# The Procrastinate CLI imports `app` by name, so it has to exist at import time. Everything
# else is created on first use, which keeps importing this module free of side effects.
app = App(connector=PsycopgConnector(conninfo=get_settings().sync_database_url))


@functools.cache
def service_graph() -> ServiceGraphClient:
    """Shared, cached Tempo service-graph client; closed by `close_clients`."""
    return ServiceGraphClient(get_settings().prometheus_url)


async def close_clients() -> None:
    if service_graph.cache_info().currsize:
        await service_graph().aclose()
        service_graph.cache_clear()


@app.task(name="group_alert", queue="ingest", retry=3)
async def group_alert_task(alert_id: str) -> None:
    graph = await service_graph().get()
    async with get_sessionmaker()() as session, session.begin():
        result = await group_alert(
            session, uuid.UUID(alert_id), graph, timedelta(seconds=get_settings().grouping_window_s)
        )
    if result and (result.created or result.new_service):
        log.info(
            "incident %s %s",
            result.incident_id,
            "opened" if result.created else "grew",
            extra={"incident_id": result.incident_id, "alert_id": alert_id},
        )
        await on_incident_changed(result.incident_id, "opened" if result.created else "grew")


@app.task(name="alert_resolved", queue="ingest", retry=3)
async def alert_resolved_task(alert_id: str) -> None:
    async with get_sessionmaker()() as session, session.begin():
        await record_resolution(session, uuid.UUID(alert_id))


@app.periodic(cron="* * * * *", periodic_id="sweep_ungrouped")
@app.task(name="sweep_ungrouped", queue="ingest", queueing_lock="sweep_ungrouped")
async def sweep_ungrouped(timestamp: int) -> None:
    """Safety net: alerts whose grouping job was never enqueued (e.g. a crash after commit)."""
    async with get_sessionmaker()() as session:
        ids = await ungrouped_firing_alerts(session, timedelta(seconds=30))
    for alert_id in ids:
        await group_alert_task.defer_async(alert_id=str(alert_id))


async def defer_evidence(incident_id: uuid.UUID) -> None:
    """Queue one collection per incident; a pending one already covers this request."""
    with contextlib.suppress(AlreadyEnqueued):
        await collect_evidence_task.configure(queueing_lock=f"evidence:{incident_id}").defer_async(
            incident_id=str(incident_id)
        )


async def on_incident_changed(incident_id: uuid.UUID, trigger: str = "grew") -> None:
    """An incident opened or gained a service: refresh evidence and investigate."""
    if get_settings().investigate_automatically and await request_investigation(
        incident_id, trigger
    ):
        return  # the investigation collects fresh evidence first
    await defer_evidence(incident_id)


async def request_investigation(
    incident_id: uuid.UUID, trigger: str, requested_by: str | None = None
) -> uuid.UUID | None:
    """Create a queued run unless one is already queued or running for this incident."""
    async with get_sessionmaker()() as session, session.begin():
        await session.execute(
            text("SELECT pg_advisory_xact_lock(727002, hashtext(:id))"), {"id": str(incident_id)}
        )
        pending = await session.scalar(
            select(Investigation.id).where(
                Investigation.incident_id == incident_id,
                Investigation.status.in_([InvestigationStatus.QUEUED, InvestigationStatus.RUNNING]),
            )
        )
        if pending is not None:
            return None
        if trigger != "manual" and not await _automatic_run_allowed(session, incident_id):
            log.info(
                "incident %s: automatic investigation capped",
                incident_id,
                extra={"incident_id": incident_id},
            )
            return None
        inv = await create_investigation(session, incident_id, trigger, requested_by)
        investigation_id = inv.id
    await investigate_task.defer_async(investigation_id=str(investigation_id))
    return investigation_id


async def _automatic_run_allowed(session: AsyncSession, incident_id: uuid.UUID) -> bool:
    """At most N automatic runs per incident, spaced at least the configured gap apart."""
    row = (
        await session.execute(
            select(func.count(), func.max(Investigation.created_at)).where(
                Investigation.incident_id == incident_id, Investigation.trigger != "manual"
            )
        )
    ).one()
    count, last = row
    if count >= get_settings().auto_investigations_per_incident:
        return False
    gap = timedelta(seconds=get_settings().auto_investigation_gap_s)
    return last is None or datetime.now(UTC) - last >= gap


@app.task(name="investigate", queue="investigate", retry=0)
async def investigate_task(investigation_id: str) -> None:
    """Fresh evidence first (so the run sees current telemetry), then the investigator."""
    sessions = get_sessionmaker()
    async with sessions() as session:
        inv = await session.get(Investigation, uuid.UUID(investigation_id))
        if inv is None:
            return
        incident_id = inv.incident_id
    await collect_evidence(str(incident_id))
    graph = await service_graph().get()
    async with httpx.AsyncClient(timeout=30) as client:
        result = await run_investigation(
            get_settings(), sessions, uuid.UUID(investigation_id), graph, client
        )
    log.info(
        "investigation %s: %s, %d hypotheses",
        investigation_id,
        result.status,
        len(result.hypotheses),
        extra={"investigation_id": investigation_id, "incident_id": incident_id},
    )


@app.periodic(cron="* * * * *", periodic_id="sweep_stale_investigations")
@app.task(
    name="sweep_stale_investigations",
    queue="ingest",
    queueing_lock="sweep_stale_investigations",
)
async def sweep_stale_investigations(timestamp: int) -> None:
    """Safety net: runs left queued/running by a killed worker (ADR 0015)."""
    stale_after = timedelta(seconds=get_settings().investigation_stale_after_s)
    async with get_sessionmaker()() as session, session.begin():
        ids = await fail_stale_investigations(session, datetime.now(UTC), stale_after)
    for investigation_id in ids:
        log.warning(
            "investigation %s was stuck; marked failed",
            investigation_id,
            extra={"investigation_id": investigation_id},
        )


@app.periodic(cron="17 3 * * *", periodic_id="retention")
@app.task(name="retention", queue="ingest", queueing_lock="retention")
async def retention(timestamp: int) -> None:
    """Nightly: keep the database from growing without bound."""
    async with get_sessionmaker()() as session, session.begin():
        pruned = await prune(
            session,
            datetime.now(UTC),
            jobs_after=timedelta(days=get_settings().retention_jobs_days),
            cache_after=timedelta(days=get_settings().retention_llm_cache_days),
            evidence_after=timedelta(days=get_settings().retention_evidence_days),
        )
    log.info("retention: %s", pruned)


@app.task(name="collect_evidence", queue="evidence", retry=2)
async def collect_evidence_task(incident_id: str) -> None:
    await collect_evidence(incident_id)


async def collect_evidence(incident_id: str) -> None:
    async with get_sessionmaker()() as session:
        incident = await session.get(Incident, uuid.UUID(incident_id))
        if incident is None:
            return
        services = list(incident.services)
        start, end = window_for(incident, timedelta(seconds=get_settings().evidence_lookback_s))
    async with httpx.AsyncClient(timeout=10) as client:
        collected = await EvidenceCollector(get_settings(), client).collect(services, start, end)
    async with get_sessionmaker()() as session, session.begin():
        incident = await session.get_one(Incident, uuid.UUID(incident_id))
        count = await store(session, incident, collected, start, end)
    log.info(
        "incident %s: %d evidence items, failed sources %s",
        incident_id,
        count,
        collected.failures,
        extra={"incident_id": incident_id},
    )


@app.periodic(cron="* * * * *", periodic_id="refresh_evidence")
@app.task(name="refresh_evidence", queue="evidence", queueing_lock="refresh_evidence")
async def refresh_evidence(timestamp: int) -> None:
    """Keep evidence of open incidents current while they evolve, less often as they go quiet."""
    async with get_sessionmaker()() as session:
        rows = (
            await session.execute(
                select(Incident.id, Incident.last_activity_at).where(Incident.status != "resolved")
            )
        ).all()
    now = datetime.fromtimestamp(timestamp, UTC)
    for incident_id, last_activity in rows:
        if refresh_due(now, last_activity):
            await defer_evidence(incident_id)


def refresh_due(now: datetime, last_activity: datetime) -> bool:
    """Every minute while active (<10 min), every 5 min up to an hour, then every 15 min."""
    quiet = now - last_activity
    minute = int(now.timestamp() // 60)
    if quiet < timedelta(minutes=10):
        return True
    if quiet < timedelta(hours=1):
        return minute % 5 == 0
    return minute % 15 == 0


@app.periodic(cron="* * * * *", periodic_id="auto_resolve")
@app.task(name="auto_resolve", queue="ingest", queueing_lock="auto_resolve")
async def auto_resolve(timestamp: int) -> None:
    quiet = timedelta(seconds=get_settings().auto_resolve_after_s)
    async with get_sessionmaker()() as session:
        ids = await quiet_incidents(session, quiet)
    for incident_id in ids:
        async with get_sessionmaker()() as session, session.begin():
            if await resolve_incident(session, incident_id, "auto", datetime.now(UTC)):
                log.info(
                    "incident %s auto-resolved", incident_id, extra={"incident_id": incident_id}
                )
        await defer_evidence(incident_id)


@app.periodic(cron="* * * * *", periodic_id="demo_sweep")
@app.task(name="demo_sweep", queue="ingest", queueing_lock="demo_sweep")
async def demo_sweep(timestamp: int) -> None:
    """Stop public demo faults whose time is up (ADR 0011); retries failed undos."""
    from faultline_api import demo

    if not get_settings().demo_enabled:
        return
    async with get_sessionmaker()() as session:
        ids = await demo.expired(session, datetime.now(UTC))
    async with httpx.AsyncClient(timeout=10) as http:
        for run_id in ids:
            try:
                async with get_sessionmaker()() as session, session.begin():
                    await demo.stop(session, get_settings(), http, run_id)
            except httpx.HTTPError as exc:
                log.warning("demo run %s not stopped yet: %s", run_id, exc)
