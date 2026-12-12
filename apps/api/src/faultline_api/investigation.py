"""Runs the AI investigator for an incident and stores the result (ADR 0008).

The investigator package has no database code. This module supplies what it needs:
Postgres-backed budget and cache stores, a read-only tool runner that stores every
tool result as citable evidence, the incident context, and similar past incidents.
"""

import dataclasses
import json
import logging
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from faultline_api.evidence import Collected, EvidenceCollector, store, window_for
from faultline_api.incidents import add_event
from faultline_api.models import (
    Alert,
    Evidence,
    HypothesisRow,
    Incident,
    IncidentEvent,
    Investigation,
    InvestigationStatus,
    LlmCacheEntry,
    LlmDailyUsage,
)
from faultline_api.notify import notify
from faultline_api.service_graph import ServiceGraph
from faultline_api.settings import Settings
from faultline_investigator.graph import Investigator
from faultline_investigator.llm import Budget, LLMClient, LLMResponse, Provider
from faultline_investigator.llm.config import build_providers
from faultline_investigator.llm.providers import GeminiEmbedder
from faultline_investigator.models import (
    AlertItem,
    EvidenceItem,
    IncidentContext,
    InvestigationResult,
    SimilarIncident,
    ToolQuery,
)

log = logging.getLogger(__name__)

SUMMARY_CHARS = 1200


# --- Postgres-backed stores for the LLM layer --------------------------------------


class PgDailyUsage:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def used_today(self) -> int:
        async with self._sessions() as s:
            row = await s.get(LlmDailyUsage, datetime.now(UTC).date())
            return row.tokens if row else 0

    async def add(self, tokens: int) -> None:
        day: date = datetime.now(UTC).date()
        stmt = insert(LlmDailyUsage).values(day=day, tokens=tokens)
        stmt = stmt.on_conflict_do_update(
            index_elements=["day"], set_={"tokens": LlmDailyUsage.tokens + stmt.excluded.tokens}
        )
        async with self._sessions() as s, s.begin():
            await s.execute(stmt)


class PgCache:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], ttl: timedelta = timedelta(days=7)
    ) -> None:
        self._sessions = sessions
        self._ttl = ttl

    async def get(self, key: str) -> LLMResponse | None:
        async with self._sessions() as s:
            row = await s.get(LlmCacheEntry, key)
        if row is None or row.created_at < datetime.now(UTC) - self._ttl:
            return None
        return LLMResponse.model_validate(row.response)

    async def set(self, key: str, value: LLMResponse) -> None:
        stmt = insert(LlmCacheEntry).values(key=key, response=value.model_dump())
        stmt = stmt.on_conflict_do_update(
            index_elements=["key"],
            set_={"response": stmt.excluded.response, "created_at": datetime.now(UTC)},
        )
        async with self._sessions() as s, s.begin():
            await s.execute(stmt)


# --- Evidence rendering for prompts ------------------------------------------------


def render_evidence(ev: Evidence) -> str:
    """Compact, bounded text for the prompt. Still untrusted: it goes in the data block."""
    d: dict[str, Any] = ev.data or {}
    if ev.kind == "metric_window":
        if "rows" in d:
            return json.dumps(d["rows"][:10])[:SUMMARY_CHARS]
        summary = d.get("summary", {})
        points = d.get("points", [])
        step = max(1, len(points) // 12)
        sample = [round(float(v), 4) for _, v in points[::step]][:12]
        return f"summary={json.dumps(summary)} samples={sample}"[:SUMMARY_CHARS]
    if ev.kind == "log_sample":
        lines = [str(x.get("line", ""))[:200] for x in d.get("lines", [])[:8]]
        return "\n".join(lines)[:SUMMARY_CHARS]
    if ev.kind == "trace_sample":
        keys = ("match", "root_service", "root_name", "duration_ms")
        return json.dumps({k: d.get(k) for k in keys})[:SUMMARY_CHARS]
    if ev.kind == "deploy":
        return json.dumps({"at": d.get("at"), "version": d.get("version"), "text": d.get("text")})
    return json.dumps(d)[:SUMMARY_CHARS]


def to_item(ev: Evidence) -> EvidenceItem:
    return EvidenceItem(
        id=str(ev.id), kind=ev.kind, service=ev.service, title=ev.title, summary=render_evidence(ev)
    )


# --- Read-only tools ---------------------------------------------------------------


class ApiToolRunner:
    """Fixed query templates only; each result is stored as evidence and returned by ID."""

    def __init__(
        self,
        settings: Settings,
        http: httpx.AsyncClient,
        sessions: async_sessionmaker[AsyncSession],
        incident_id: uuid.UUID,
    ) -> None:
        self.collector = EvidenceCollector(settings, http)
        self.settings = settings
        self.sessions = sessions
        self.incident_id = incident_id

    async def run(self, query: ToolQuery) -> list[EvidenceItem]:
        async with self.sessions() as s:
            incident = await s.get_one(Incident, self.incident_id)
            start, end = window_for(incident, timedelta(seconds=self.settings.evidence_lookback_s))
        out = Collected()
        svc = [query.service]
        if query.tool == "metric_window" and query.metric:
            await self.collector._metrics(svc, start, end, out, only=frozenset({query.metric}))
        elif query.tool == "error_logs":
            await self.collector._logs(svc, start, end, out)
        elif query.tool in ("error_traces", "slow_traces"):
            label = "error" if query.tool == "error_traces" else "slow"
            await self.collector._traces(svc, start, end, out, only=label)
        elif query.tool == "deploys":
            await self.collector._deploys(svc, start - timedelta(hours=2), end, out)
        elif query.tool == "dependency_calls":
            await self.collector._dependency_calls(query.service, start, end, out)
        if not out.evidence:
            return []
        keys = [e["dedupe_key"] for e in out.evidence]
        async with self.sessions() as s, s.begin():
            incident = await s.get_one(Incident, self.incident_id)
            await store(s, incident, out, start, end)
        async with self.sessions() as s:
            rows = (
                await s.execute(
                    select(Evidence).where(
                        Evidence.incident_id == self.incident_id, Evidence.dedupe_key.in_(keys)
                    )
                )
            ).scalars()
            return [to_item(r) for r in rows]


# --- Context and similar incidents -------------------------------------------------


def embedding_text(incident: Incident, alerts: list[Alert], evidence: list[Evidence]) -> str:
    alert_names = sorted({a.alertname for a in alerts})
    changed = [e.title for e in evidence if (e.data or {}).get("summary", {}).get("changed")]
    deploys = [e.title for e in evidence if e.kind == "deploy"]
    return "\n".join(
        [
            f"Incident: {incident.title}",
            f"Services: {', '.join(incident.services)}",
            f"Alerts: {', '.join(alert_names)}",
            f"Changed signals: {'; '.join(changed[:10])}",
            f"Deploys: {'; '.join(deploys[:5])}",
        ]
    )


async def find_similar(
    session: AsyncSession, incident_id: uuid.UUID, limit: int = 3
) -> list[SimilarIncident]:
    rows = await session.execute(
        text(
            """
            SELECT o.id, o.title, o.services, 1 - (o.embedding <=> i.embedding) AS similarity,
                   (SELECT h.title FROM hypotheses h
                     JOIN investigations v ON v.id = h.investigation_id
                     WHERE v.incident_id = o.id AND h.rank = 1
                     ORDER BY v.created_at DESC LIMIT 1) AS root_cause
            FROM incidents i JOIN incidents o ON o.id <> i.id
            WHERE i.id = :id AND i.embedding IS NOT NULL AND o.embedding IS NOT NULL
              AND o.status = 'resolved'
            ORDER BY o.embedding <=> i.embedding
            LIMIT :limit
            """
        ),
        {"id": incident_id, "limit": limit},
    )
    return [
        SimilarIncident(
            id=str(r.id),
            title=r.title,
            services=list(r.services),
            similarity=round(float(r.similarity), 3),
            root_cause=r.root_cause,
        )
        for r in rows
    ]


async def build_context(
    session: AsyncSession, incident: Incident, graph: ServiceGraph
) -> IncidentContext:
    alerts = list(
        (
            await session.execute(
                select(Alert).where(Alert.incident_id == incident.id).order_by(Alert.starts_at)
            )
        ).scalars()
    )
    evidence = list(
        (
            await session.execute(select(Evidence).where(Evidence.incident_id == incident.id))
        ).scalars()
    )
    events = (
        await session.execute(
            select(IncidentEvent)
            .where(IncidentEvent.incident_id == incident.id)
            .order_by(IncidentEvent.at)
        )
    ).scalars()
    related = sorted(
        {n for s in incident.services for n in graph.neighbours(s)} - set(incident.services)
    )
    return IncidentContext(
        id=str(incident.id),
        title=incident.title,
        services=list(incident.services),
        related_services=related,
        alerts=[
            AlertItem(
                name=a.alertname,
                service=a.service,
                status=a.status,
                summary=str(a.annotations.get("summary", ""))[:300],
                starts_at=a.starts_at.isoformat(),
            )
            for a in alerts
        ],
        evidence=[to_item(e) for e in evidence],
        timeline=[f"{e.at.isoformat()} {e.kind} {e.title}" for e in events],
        similar=await find_similar(session, incident.id),
        unavailable_sources=list(incident.evidence_failures),
    )


async def update_embedding(
    settings: Settings, http: httpx.AsyncClient, session: AsyncSession, incident_id: uuid.UUID
) -> bool:
    key = settings.gemini_api_key.get_secret_value()
    if not key or settings.llm_mode == "replay":
        return False
    incident = await session.get_one(Incident, incident_id)
    alerts = list(
        (await session.execute(select(Alert).where(Alert.incident_id == incident_id))).scalars()
    )
    evidence = list(
        (
            await session.execute(select(Evidence).where(Evidence.incident_id == incident_id))
        ).scalars()
    )
    try:
        incident.embedding = await GeminiEmbedder(key, http).embed(
            embedding_text(incident, alerts, evidence)
        )
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        log.warning("embedding failed for %s: %s", incident_id, exc)
        return False
    return True


# --- Running an investigation ------------------------------------------------------


async def create_investigation(
    session: AsyncSession, incident_id: uuid.UUID, trigger: str, requested_by: str | None = None
) -> Investigation:
    inv = Investigation(
        incident_id=incident_id,
        trigger=trigger,
        requested_by=requested_by,
        status=InvestigationStatus.QUEUED,
        usage={},
        calls=[],
    )
    session.add(inv)
    await session.flush()
    await notify(
        session,
        "investigation",
        incident_id=str(incident_id),
        investigation_id=str(inv.id),
        status="queued",
    )
    return inv


async def run_investigation(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    investigation_id: uuid.UUID,
    graph: ServiceGraph,
    http: httpx.AsyncClient,
    providers: list[Provider] | None = None,
) -> InvestigationResult:
    async with sessions() as s, s.begin():
        inv = await s.get_one(Investigation, investigation_id)
        inv.status = InvestigationStatus.RUNNING
        inv.started_at = datetime.now(UTC)
        incident_id = inv.incident_id
        await notify(
            s,
            "investigation",
            incident_id=str(incident_id),
            investigation_id=str(investigation_id),
            status="running",
        )
    client = LLMClient(
        providers=providers
        if providers is not None
        else build_providers(settings.llm_settings(), http),
        budget=Budget(
            max_llm_calls=settings.llm_max_calls_per_run,
            max_tokens=settings.llm_max_tokens_per_run,
            max_tool_calls=settings.llm_max_tool_calls_per_run,
            max_daily_tokens=settings.llm_max_daily_tokens,
            daily=PgDailyUsage(sessions),
        ),
        cache=PgCache(sessions),
    )
    tools = ApiToolRunner(settings, http, sessions, incident_id)
    try:
        async with sessions() as s:
            incident = await s.get_one(Incident, incident_id)
            ctx = await build_context(s, incident, graph)
        result = await Investigator(client, tools).run(ctx)
    except Exception as exc:  # the run row must never stay "running"
        log.exception(
            "investigation %s crashed",
            investigation_id,
            extra={"investigation_id": investigation_id, "incident_id": incident_id},
        )
        result = InvestigationResult(status="failed", error=f"internal error: {type(exc).__name__}")

    now = datetime.now(UTC)
    async with sessions() as s, s.begin():
        inv = await s.get_one(Investigation, investigation_id)
        inv.status = result.status
        inv.summary = result.summary or None
        inv.error = result.error
        inv.usage = result.usage
        inv.calls = [dataclasses.asdict(c) for c in client.calls]
        inv.finished_at = now
        for rank, h in enumerate(result.hypotheses, start=1):
            s.add(
                HypothesisRow(
                    investigation_id=investigation_id,
                    rank=rank,
                    title=h.title,
                    service=h.service,
                    category=h.category.value,
                    confidence=h.confidence,
                    evidence_ids=[uuid.UUID(i) for i in h.evidence_ids],
                    reasoning=h.reasoning,
                    next_checks=h.next_checks,
                )
            )
        top = result.hypotheses[0].title if result.hypotheses else (result.error or "no hypothesis")
        await add_event(
            s,
            incident_id,
            at=now,
            kind="investigation",
            title=f"Investigation {result.status}: {top}"[:300],
            dedupe_key=f"investigation:{investigation_id}",
            detail={"investigation_id": str(investigation_id), "status": result.status},
        )
        await notify(
            s,
            "investigation",
            incident_id=str(incident_id),
            investigation_id=str(investigation_id),
            status=result.status,
        )
    async with sessions() as s, s.begin():
        await update_embedding(settings, http, s, incident_id)
    return result


async def fail_stale_investigations(
    session: AsyncSession, now: datetime, stale_after: timedelta
) -> list[uuid.UUID]:
    """Mark runs stuck in queued/running as failed (ADR 0015).

    A worker killed mid-run (OOM, SIGKILL, cancelled task) never reaches the code that
    finishes the row, and a stuck row blocks every new run for that incident.
    """
    cutoff = now - stale_after
    rows = (
        await session.scalars(
            select(Investigation)
            .where(
                Investigation.status.in_([InvestigationStatus.QUEUED, InvestigationStatus.RUNNING]),
                func.coalesce(Investigation.started_at, Investigation.created_at) < cutoff,
            )
            .with_for_update(skip_locked=True)
        )
    ).all()
    for inv in rows:
        was = inv.status
        inv.status = InvestigationStatus.FAILED
        inv.error = f"stale: still {was} after {int(stale_after.total_seconds())}s"
        inv.finished_at = now
        await add_event(
            session,
            inv.incident_id,
            at=now,
            kind="investigation",
            title=f"Investigation failed: stuck while {was}",
            dedupe_key=f"investigation:{inv.id}",
            detail={"investigation_id": str(inv.id), "status": "failed"},
        )
        await notify(
            session,
            "investigation",
            incident_id=str(inv.incident_id),
            investigation_id=str(inv.id),
            status="failed",
        )
    return [inv.id for inv in rows]


# --- Benchmark snapshots (ADR 0009) -------------------------------------------------

TOOL_MENU: list[tuple[str, str | None]] = [
    ("metric_window", "error_ratio"),
    ("metric_window", "latency_p95"),
    ("metric_window", "throughput"),
    ("metric_window", "db_latency_p95"),
    ("metric_window", "upstream_failures"),
    ("metric_window", "db_pool_usage"),
    ("error_logs", None),
    ("error_traces", None),
    ("slow_traces", None),
    ("deploys", None),
    ("dependency_calls", None),
]
# Evidence that only exists because a tool asked for it; the base context omits it so the
# frozen incident looks like what the investigator first sees.
TOOL_ONLY_PREFIXES = ("deps:",)
TOOL_ONLY_SUFFIXES = (":db_pool_usage",)


async def benchmark_snapshot(
    settings: Settings,
    sessions: async_sessionmaker[AsyncSession],
    incident_id: uuid.UUID,
    graph: ServiceGraph,
    http: httpx.AsyncClient,
) -> dict[str, Any]:
    """Freeze an incident for replay: its context plus the answer to every tool query
    the investigator could ask, so a replayed run never needs the live stack."""
    async with sessions() as s:
        incident = await s.get_one(Incident, incident_id)
        allowed = build_allowed(incident, graph)
    runner = ApiToolRunner(settings, http, sessions, incident_id)
    tool_results: list[dict[str, Any]] = []
    for service in allowed:
        for tool, metric in TOOL_MENU:
            query = ToolQuery(tool=tool, service=service, metric=metric)
            try:
                items = await runner.run(query)
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                log.warning("snapshot tool %s/%s failed: %s", tool, service, exc)
                items = []
            tool_results.append(
                {"query": query.model_dump(), "evidence": [i.model_dump() for i in items]}
            )
    async with sessions() as s:
        incident = await s.get_one(Incident, incident_id)
        ctx = await build_context(s, incident, graph)
        dedupe = dict(
            (
                await s.execute(
                    select(Evidence.id, Evidence.dedupe_key).where(
                        Evidence.incident_id == incident_id
                    )
                )
            ).all()
        )
    base = [
        e
        for e in ctx.evidence
        if not str(dedupe.get(uuid.UUID(e.id), "")).startswith(TOOL_ONLY_PREFIXES)
        and not str(dedupe.get(uuid.UUID(e.id), "")).endswith(TOOL_ONLY_SUFFIXES)
    ]
    ctx = ctx.model_copy(update={"evidence": base, "similar": []})
    return {"context": ctx.model_dump(), "tool_results": tool_results}


def build_allowed(incident: Incident, graph: ServiceGraph) -> list[str]:
    related = {n for s in incident.services for n in graph.neighbours(s)}
    return sorted(set(incident.services) | related)
