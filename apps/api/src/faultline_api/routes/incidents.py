"""Incident read API and manual resolve (ADR 0007). Faultline is read-only towards
the target system: resolving only changes Faultline's own record."""

import base64
import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.auth import SignedInUser, current_user, require_csrf_header
from faultline_api.db import get_session
from faultline_api.incidents import resolve_incident
from faultline_api.jobs import service_graph
from faultline_api.models import Alert, Evidence, Incident, IncidentEvent
from faultline_api.schemas import (
    AlertOut,
    EvidenceOut,
    GraphEdge,
    GraphNode,
    IncidentDetail,
    IncidentPage,
    IncidentSummary,
    ServiceGraphOut,
    TimelineEvent,
)

router = APIRouter(
    prefix="/api/incidents", tags=["incidents"], dependencies=[Depends(current_user)]
)
SessionDep = Annotated[AsyncSession, Depends(get_session)]


def encode_cursor(at: datetime, id_: uuid.UUID) -> str:
    return base64.urlsafe_b64encode(f"{at.isoformat()}|{id_}".encode()).decode()


def decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        at, id_ = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        return datetime.fromisoformat(at), uuid.UUID(id_)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid cursor") from exc


def _with_counts() -> Select[Incident, int, int]:
    alert_count = (
        select(func.count())
        .where(Alert.incident_id == Incident.id)
        .correlate(Incident)
        .scalar_subquery()
    )
    firing = (
        select(func.count())
        .where(Alert.incident_id == Incident.id, Alert.status == "firing")
        .correlate(Incident)
        .scalar_subquery()
    )
    return select(Incident, alert_count, firing)


def _summary(row: tuple[Incident, int, int]) -> IncidentSummary:
    incident, total, firing = row
    out = IncidentSummary.model_validate(incident)
    out.alert_count, out.firing_count = total, firing
    return out


async def _get(session: AsyncSession, incident_id: uuid.UUID) -> Incident:
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "incident not found")
    return incident


@router.get("", response_model=IncidentPage)
async def list_incidents(
    session: SessionDep,
    status_: Annotated[
        list[Literal["open", "investigating", "resolved"]] | None, Query(alias="status")
    ] = None,
    service: Annotated[str | None, Query(max_length=100)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> IncidentPage:
    stmt = _with_counts()
    if status_:
        stmt = stmt.where(Incident.status.in_(status_))
    if service:
        stmt = stmt.where(Incident.services.contains([service]))
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        stmt = stmt.where(Incident.title.ilike(f"%{escaped}%", escape="\\"))
    if cursor:
        at, id_ = decode_cursor(cursor)
        stmt = stmt.where(
            or_(Incident.opened_at < at, and_(Incident.opened_at == at, Incident.id < id_))
        )
    stmt = stmt.order_by(Incident.opened_at.desc(), Incident.id.desc()).limit(limit + 1)
    rows = [tuple(r) for r in (await session.execute(stmt)).all()]
    items = [_summary(r) for r in rows[:limit]]  # type: ignore[arg-type]
    next_cursor = encode_cursor(items[-1].opened_at, items[-1].id) if len(rows) > limit else None
    return IncidentPage(items=items, next_cursor=next_cursor)


@router.get("/{incident_id}", response_model=IncidentDetail)
async def get_incident(incident_id: uuid.UUID, session: SessionDep) -> IncidentDetail:
    row = (await session.execute(_with_counts().where(Incident.id == incident_id))).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "incident not found")
    incident = row[0]
    alerts = (
        await session.execute(
            select(Alert).where(Alert.incident_id == incident_id).order_by(Alert.starts_at)
        )
    ).scalars()
    summary = _summary(tuple(row))  # type: ignore[arg-type]
    return IncidentDetail(
        **summary.model_dump(),
        resolved_by=incident.resolved_by,
        alerts=[AlertOut.model_validate(a) for a in alerts],
    )


@router.get("/{incident_id}/timeline", response_model=list[TimelineEvent])
async def get_timeline(incident_id: uuid.UUID, session: SessionDep) -> list[TimelineEvent]:
    await _get(session, incident_id)
    events = (
        await session.execute(
            select(IncidentEvent)
            .where(IncidentEvent.incident_id == incident_id)
            .order_by(IncidentEvent.at, IncidentEvent.id)
            .limit(500)
        )
    ).scalars()
    return [TimelineEvent.model_validate(e) for e in events]


@router.get("/{incident_id}/evidence", response_model=list[EvidenceOut])
async def get_evidence(
    incident_id: uuid.UUID,
    session: SessionDep,
    kind: Literal["metric_window", "trace_sample", "log_sample", "deploy"] | None = None,
) -> list[EvidenceOut]:
    await _get(session, incident_id)
    stmt = select(Evidence).where(Evidence.incident_id == incident_id)
    if kind:
        stmt = stmt.where(Evidence.kind == kind)
    rows = (
        await session.execute(stmt.order_by(Evidence.kind, Evidence.service, Evidence.title))
    ).scalars()
    return [EvidenceOut.model_validate(e) for e in rows]


@router.get("/{incident_id}/graph", response_model=ServiceGraphOut)
async def get_graph(incident_id: uuid.UUID, session: SessionDep) -> ServiceGraphOut:
    incident = await _get(session, incident_id)
    involved = set(incident.services)
    firing_rows = await session.execute(
        select(Alert.service, func.count())
        .where(Alert.incident_id == incident_id, Alert.status == "firing")
        .group_by(Alert.service)
    )
    firing = {svc: n for svc, n in firing_rows.all() if svc}
    graph = await service_graph().get()
    edges = sorted((c, s) for c, s in graph.edges if c in involved or s in involved)
    names = involved | {n for e in edges for n in e}
    return ServiceGraphOut(
        nodes=[
            GraphNode(id=n, involved=n in involved, firing=firing.get(n, 0)) for n in sorted(names)
        ],
        edges=[GraphEdge(source=c, target=s) for c, s in edges],
    )


@router.post(
    "/{incident_id}/resolve",
    response_model=IncidentSummary,
    dependencies=[Depends(require_csrf_header)],
)
async def resolve(
    incident_id: uuid.UUID, session: SessionDep, user: SignedInUser
) -> IncidentSummary:
    async with session.begin():
        await _get(session, incident_id)
        await resolve_incident(session, incident_id, user.login)
    row = (await session.execute(_with_counts().where(Incident.id == incident_id))).one()
    return _summary(tuple(row))  # type: ignore[arg-type]
