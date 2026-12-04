"""Applying grouping decisions and alert transitions to incidents (ADR 0007)."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.grouping import OpenIncident, choose_incident
from faultline_api.models import Alert, EventKind, Incident, IncidentEvent, IncidentStatus
from faultline_api.notify import notify
from faultline_api.service_graph import ServiceGraph

SEVERITY_RANK = {"page": 2, "critical": 2, "warning": 1}
GROUPING_LOCK = 727_001  # serialises grouping so two alerts can't both open "the same" incident


@dataclass(frozen=True)
class GroupResult:
    incident_id: uuid.UUID
    created: bool
    new_service: bool


async def add_event(
    session: AsyncSession,
    incident_id: uuid.UUID,
    *,
    at: datetime,
    kind: str,
    title: str,
    dedupe_key: str,
    service: str | None = None,
    detail: dict[str, object] | None = None,
) -> None:
    stmt = (
        insert(IncidentEvent)
        .values(
            id=uuid.uuid4(),
            incident_id=incident_id,
            at=at,
            kind=kind,
            service=service,
            title=title[:300],
            detail=detail or {},
            dedupe_key=dedupe_key[:300],
        )
        .on_conflict_do_nothing(constraint="incident_events_dedupe_uq")
    )
    await session.execute(stmt)


def _alert_title(alert: Alert) -> str:
    summary = str(alert.annotations.get("summary", "")).strip()
    return summary or f"{alert.alertname} on {alert.service or 'unknown service'}"


async def group_alert(
    session: AsyncSession, alert_id: uuid.UUID, graph: ServiceGraph, window: timedelta
) -> GroupResult | None:
    """Attaches a firing, ungrouped alert to an incident (existing or new). Idempotent."""
    await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": GROUPING_LOCK})
    alert = await session.get(Alert, alert_id, with_for_update=True)
    if alert is None or alert.incident_id is not None or alert.status != "firing":
        return None

    rows = (
        await session.execute(
            select(Incident.id, Incident.services, Incident.last_activity_at)
            .where(Incident.status != IncidentStatus.RESOLVED)
            .order_by(Incident.last_activity_at.desc())
        )
    ).all()
    open_incidents = [OpenIncident(r.id, list(r.services), r.last_activity_at) for r in rows]
    chosen = choose_incident(alert.service, alert.starts_at, open_incidents, graph, window)

    now = datetime.now(UTC)
    created = chosen is None
    new_service = False
    if chosen is None:
        incident = Incident(
            id=uuid.uuid4(),
            title=f"{alert.alertname} on {alert.service or 'unknown service'}",
            status=IncidentStatus.OPEN,
            severity=alert.severity,
            services=[alert.service] if alert.service else [],
            opened_at=alert.starts_at,
            last_activity_at=max(alert.starts_at, now),
        )
        session.add(incident)
        await session.flush()
        new_service = bool(alert.service)
        await add_event(
            session,
            incident.id,
            at=alert.starts_at,
            kind=EventKind.STATUS_CHANGE,
            title="Incident opened",
            dedupe_key="status:open",
        )
    else:
        incident = await session.get_one(Incident, chosen, with_for_update=True)
        if alert.service and alert.service not in incident.services:
            incident.services = [*incident.services, alert.service]
            new_service = True
        if SEVERITY_RANK.get(alert.severity, 0) > SEVERITY_RANK.get(incident.severity, 0):
            incident.severity = alert.severity
        incident.last_activity_at = max(incident.last_activity_at, now)

    alert.incident_id = incident.id
    await add_event(
        session,
        incident.id,
        at=alert.starts_at,
        kind=EventKind.ALERT_FIRING,
        title=_alert_title(alert),
        service=alert.service,
        dedupe_key=f"alert:{alert.id}:firing",
        detail={
            "alert_id": str(alert.id),
            "alertname": alert.alertname,
            "severity": alert.severity,
        },
    )
    await notify(
        session, "incident.created" if created else "incident.updated", incident_id=str(incident.id)
    )
    return GroupResult(incident.id, created, new_service)


async def record_resolution(session: AsyncSession, alert_id: uuid.UUID) -> uuid.UUID | None:
    """Adds the 'alert resolved' event to the alert's incident."""
    alert = await session.get(Alert, alert_id)
    if alert is None or alert.incident_id is None or alert.status != "resolved":
        return None
    await add_event(
        session,
        alert.incident_id,
        at=alert.ends_at or datetime.now(UTC),
        kind=EventKind.ALERT_RESOLVED,
        title=f"{alert.alertname} resolved",
        service=alert.service,
        dedupe_key=f"alert:{alert.id}:resolved:{alert.ends_at}",
        detail={"alert_id": str(alert.id), "alertname": alert.alertname},
    )
    await notify(session, "incident.updated", incident_id=str(alert.incident_id))
    return alert.incident_id


async def ungrouped_firing_alerts(session: AsyncSession, older_than: timedelta) -> list[uuid.UUID]:
    cutoff = datetime.now(UTC) - older_than
    rows = await session.execute(
        select(Alert.id).where(
            Alert.incident_id.is_(None), Alert.status == "firing", Alert.received_at < cutoff
        )
    )
    return list(rows.scalars())


async def resolve_incident(
    session: AsyncSession, incident_id: uuid.UUID, by: str, now: datetime | None = None
) -> bool:
    """Mark an incident resolved (manual or automatic). Returns False if it already was."""
    now = now or datetime.now(UTC)
    incident = await session.get(Incident, incident_id, with_for_update=True)
    if incident is None or incident.status == IncidentStatus.RESOLVED:
        return False
    incident.status = IncidentStatus.RESOLVED
    incident.resolved_at = now
    incident.resolved_by = by[:100]
    incident.last_activity_at = now
    await add_event(
        session,
        incident_id,
        at=now,
        kind=EventKind.STATUS_CHANGE,
        title=f"Resolved by {by}" if by != "auto" else "Auto-resolved: all alerts quiet",
        dedupe_key=f"resolved:{now.isoformat()}",
        detail={"by": by},
    )
    await notify(session, "incident", incident_id=str(incident_id), status=IncidentStatus.RESOLVED)
    return True


async def quiet_incidents(session: AsyncSession, quiet_for: timedelta) -> list[uuid.UUID]:
    """Open incidents whose alerts have all been resolved for at least `quiet_for`."""
    rows = await session.execute(
        text(
            """
            SELECT i.id FROM incidents i
            WHERE i.status <> 'resolved'
              AND NOT EXISTS (
                SELECT 1 FROM alerts a WHERE a.incident_id = i.id AND a.status = 'firing'
              )
              AND (SELECT max(a.ends_at) FROM alerts a WHERE a.incident_id = i.id) < :cutoff
            """
        ),
        {"cutoff": datetime.now(UTC) - quiet_for},
    )
    return [r[0] for r in rows]
