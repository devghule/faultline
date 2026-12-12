"""AI investigation API (ADR 0008). Reading and re-running analyses never touches the
target system: Faultline is read-only."""

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import case, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api import jobs
from faultline_api.auth import (
    CurrentUser,
    SignedInUser,
    automation_or_signed_in_user,
    current_user,
    require_csrf_header,
)
from faultline_api.db import get_session
from faultline_api.investigation import find_similar
from faultline_api.models import (
    HypothesisFeedback,
    HypothesisRow,
    Incident,
    Investigation,
    LlmDailyUsage,
)
from faultline_api.schemas import (
    HypothesisOut,
    InvestigationBrief,
    InvestigationOut,
    LlmStatus,
    SimilarIncidentOut,
)
from faultline_api.settings import Settings, get_settings

router = APIRouter(prefix="/api", tags=["investigations"], dependencies=[Depends(current_user)])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


async def _incident(session: AsyncSession, incident_id: uuid.UUID) -> Incident:
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "incident not found")
    return incident


async def _with_hypotheses(
    session: AsyncSession, inv: Investigation, login: str
) -> InvestigationOut:
    up = func.count(case((HypothesisFeedback.vote == 1, 1)))
    down = func.count(case((HypothesisFeedback.vote == -1, 1)))
    mine = func.max(case((HypothesisFeedback.user_login == login, HypothesisFeedback.vote)))
    rows = await session.execute(
        select(HypothesisRow, up, down, mine)
        .outerjoin(HypothesisFeedback, HypothesisFeedback.hypothesis_id == HypothesisRow.id)
        .where(HypothesisRow.investigation_id == inv.id)
        .group_by(HypothesisRow.id)
        .order_by(HypothesisRow.rank)
    )
    hypotheses = []
    for h, n_up, n_down, my in rows.all():
        out = HypothesisOut.model_validate(h)
        out.votes_up, out.votes_down, out.my_vote = n_up, n_down, my
        hypotheses.append(out)
    fields = {k: getattr(inv, k) for k in InvestigationOut.model_fields if k != "hypotheses"}
    return InvestigationOut(**fields, hypotheses=hypotheses)


@router.get("/incidents/{incident_id}/investigation", response_model=InvestigationOut | None)
async def latest_investigation(
    incident_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> InvestigationOut | None:
    await _incident(session, incident_id)
    inv = await session.scalar(
        select(Investigation)
        .where(Investigation.incident_id == incident_id)
        .order_by(Investigation.created_at.desc())
        .limit(1)
    )
    return None if inv is None else await _with_hypotheses(session, inv, user.login)


@router.get("/incidents/{incident_id}/investigations", response_model=list[InvestigationBrief])
async def list_investigations(
    incident_id: uuid.UUID, session: SessionDep
) -> list[InvestigationBrief]:
    await _incident(session, incident_id)
    rows = (
        await session.execute(
            select(Investigation)
            .where(Investigation.incident_id == incident_id)
            .order_by(Investigation.created_at.desc())
            .limit(20)
        )
    ).scalars()
    return [InvestigationBrief.model_validate(r) for r in rows]


@router.get("/investigations/{investigation_id}", response_model=InvestigationOut)
async def get_investigation(
    investigation_id: uuid.UUID, session: SessionDep, user: CurrentUser
) -> InvestigationOut:
    inv = await session.get(Investigation, investigation_id)
    if inv is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "investigation not found")
    return await _with_hypotheses(session, inv, user.login)


class RerunAccepted(BaseModel):
    investigation_id: uuid.UUID


@router.post(
    "/incidents/{incident_id}/investigations",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=RerunAccepted,
    dependencies=[Depends(require_csrf_header)],
)
async def rerun(incident_id: uuid.UUID, session: SessionDep, user: SignedInUser) -> RerunAccepted:
    await _incident(session, incident_id)
    investigation_id = await jobs.request_investigation(incident_id, "manual", user.login)
    if investigation_id is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "an investigation is already queued or running"
        )
    return RerunAccepted(investigation_id=investigation_id)


class Vote(BaseModel):
    vote: Literal[-1, 1]


@router.post(
    "/hypotheses/{hypothesis_id}/feedback",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_header)],
)
async def feedback(
    hypothesis_id: uuid.UUID, body: Vote, session: SessionDep, user: SignedInUser
) -> None:
    async with session.begin():
        if await session.get(HypothesisRow, hypothesis_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "hypothesis not found")
        stmt = insert(HypothesisFeedback).values(
            id=uuid.uuid4(), hypothesis_id=hypothesis_id, user_login=user.login, vote=body.vote
        )
        await session.execute(
            stmt.on_conflict_do_update(
                constraint="hypothesis_feedback_user_uq",
                set_={"vote": stmt.excluded.vote, "created_at": datetime.now(UTC)},
            )
        )


@router.get("/incidents/{incident_id}/similar", response_model=list[SimilarIncidentOut])
async def similar(incident_id: uuid.UUID, session: SessionDep) -> list[SimilarIncidentOut]:
    await _incident(session, incident_id)
    return [
        SimilarIncidentOut.model_validate(s.model_dump())
        for s in await find_similar(session, incident_id)
    ]


@router.post(
    "/incidents/{incident_id}/benchmark-snapshot",
    dependencies=[Depends(require_csrf_header), Depends(automation_or_signed_in_user)],
)
async def snapshot(
    incident_id: uuid.UUID,
    session: SessionDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, object]:
    """Chaos Lab (ADR 0009): freeze this incident as a replayable benchmark input."""
    import httpx

    from faultline_api.db import get_sessionmaker
    from faultline_api.investigation import benchmark_snapshot

    await _incident(session, incident_id)
    graph = await jobs.service_graph().get()
    async with httpx.AsyncClient(timeout=30) as http:
        return await benchmark_snapshot(
            get_settings(), get_sessionmaker(), incident_id, graph, http
        )


@router.get("/llm/status", response_model=LlmStatus)
async def llm_status(
    session: SessionDep, settings: Annotated[Settings, Depends(get_settings)]
) -> LlmStatus:
    import httpx

    from faultline_investigator.llm.config import build_providers

    async with httpx.AsyncClient() as http:
        providers = [p.name for p in build_providers(settings.llm_settings(), http)]
    row = await session.get(LlmDailyUsage, datetime.now(UTC).date())
    return LlmStatus(
        mode=settings.llm_mode,
        providers=providers,
        tokens_today=row.tokens if row else 0,
        max_daily_tokens=settings.llm_max_daily_tokens,
        auto_investigate=settings.investigate_automatically,
    )
