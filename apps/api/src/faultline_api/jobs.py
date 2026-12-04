"""Background jobs (Procrastinate on Faultline's own Postgres, ADR 0002).

Run a worker:  procrastinate --app=faultline_api.jobs.app worker
"""

import logging
import uuid
from datetime import timedelta

from procrastinate import App, PsycopgConnector

from faultline_api.db import get_sessionmaker
from faultline_api.incidents import group_alert, record_resolution, ungrouped_firing_alerts
from faultline_api.service_graph import ServiceGraphClient
from faultline_api.settings import get_settings

log = logging.getLogger(__name__)
settings = get_settings()
app = App(connector=PsycopgConnector(conninfo=settings.sync_database_url))
_graph = ServiceGraphClient(settings.prometheus_url)


@app.task(name="group_alert", queue="ingest", retry=3)
async def group_alert_task(alert_id: str) -> None:
    graph = await _graph.get()
    async with get_sessionmaker()() as session, session.begin():
        result = await group_alert(
            session, uuid.UUID(alert_id), graph, timedelta(seconds=settings.grouping_window_s)
        )
    if result and (result.created or result.new_service):
        log.info("incident %s %s", result.incident_id, "opened" if result.created else "grew")
        await on_incident_changed(result.incident_id)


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


async def on_incident_changed(incident_id: uuid.UUID) -> None:
    """Hook for follow-up work when an incident opens or gains a service (evidence: #46)."""
