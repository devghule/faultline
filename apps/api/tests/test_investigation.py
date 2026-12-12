import json
import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from faultline_api import jobs
from faultline_api.investigation import (
    create_investigation,
    embedding_text,
    fail_stale_investigations,
    find_similar,
    render_evidence,
    run_investigation,
)
from faultline_api.models import (
    Alert,
    Evidence,
    HypothesisRow,
    Incident,
    IncidentEvent,
    Investigation,
    LlmCacheEntry,
    LlmDailyUsage,
)
from faultline_api.service_graph import ServiceGraph
from faultline_api.settings import Settings
from faultline_investigator.llm import LLMRequest
from faultline_investigator.llm.fake import FakeProvider

NOW = datetime.now(UTC)
GRAPH = ServiceGraph(frozenset({("order-service", "payment-service")}))


@pytest.fixture
def sessions(database_url: str) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(create_async_engine(database_url), expire_on_commit=False)


async def seed(session: AsyncSession) -> tuple[Incident, Evidence]:
    inc = Incident(
        title="HighErrorRate on payment-service",
        services=["payment-service"],
        opened_at=NOW,
        last_activity_at=NOW,
        status="open",
    )
    session.add(inc)
    await session.flush()
    ev = Evidence(
        incident_id=inc.id,
        kind="metric_window",
        service="payment-service",
        title="payment-service: 5xx error ratio",
        source="prometheus",
        query="q",
        window_start=NOW,
        window_end=NOW,
        dedupe_key="metric:payment-service:error_ratio",
        data={"summary": {"unit": "ratio", "changed": True}, "points": [[1, 0.0], [2, 0.5]]},
    )
    session.add_all(
        [
            ev,
            Alert(
                fingerprint="f1",
                alertname="HighErrorRate",
                status="firing",
                service="payment-service",
                labels={},
                annotations={"summary": "50% 5xx"},
                starts_at=NOW,
                incident_id=inc.id,
            ),
        ]
    )
    await session.commit()
    return inc, ev


def responder(request: LLMRequest) -> str:
    if request.purpose == "triage":
        return json.dumps(
            {
                "summary": "payment-service fails half its requests",
                "suspect_services": ["payment-service"],
                "queries": [
                    {
                        "tool": "metric_window",
                        "service": "payment-service",
                        "metric": "db_pool_usage",
                    }
                ],
            }
        )
    match = re.search(r"valid_evidence_ids: (\[.*?\])", request.messages[1].content)
    assert match is not None
    ids = json.loads(match.group(1))
    return json.dumps(
        {
            "hypotheses": [
                {
                    "title": "DB pool exhausted in payment-service",
                    "service": "payment-service",
                    "category": "connection_pool_exhaustion",
                    "confidence": 0.7,
                    "evidence_ids": ids,
                    "reasoning": "pool at 100%",
                    "next_checks": ["check pool size"],
                },
                {
                    "title": "made up",
                    "service": "payment-service",
                    "category": "other",
                    "confidence": 0.9,
                    "evidence_ids": [str(uuid.uuid4())],
                    "reasoning": "x",
                    "next_checks": [],
                },
            ]
        }
    )


def prom_pool(request: httpx.Request) -> httpx.Response:
    values = [[NOW.timestamp() - 600 + i * 15, "0.3" if i < 20 else "1.0"] for i in range(41)]
    return httpx.Response(
        200, json={"status": "success", "data": {"result": [{"metric": {}, "values": values}]}}
    )


@respx.mock
async def test_run_stores_hypotheses_tool_evidence_usage_and_timeline(
    session: AsyncSession, sessions: async_sessionmaker[AsyncSession]
) -> None:
    respx.get(f"{Settings().prometheus_url}/api/v1/query_range").mock(side_effect=prom_pool)
    inc, ev = await seed(session)
    async with session.begin():
        inv = await create_investigation(session, inc.id, "opened")
    settings = Settings()
    async with httpx.AsyncClient() as http:
        result = await run_investigation(
            settings, sessions, inv.id, GRAPH, http, providers=[FakeProvider(responder)]
        )

    assert result.status == "succeeded", result.error
    rows = list(
        (
            await session.execute(
                select(HypothesisRow).where(HypothesisRow.investigation_id == inv.id)
            )
        ).scalars()
    )
    assert [h.title for h in rows] == [
        "DB pool exhausted in payment-service"
    ]  # fabricated citation dropped
    pool = await session.scalar(
        select(Evidence).where(Evidence.dedupe_key == "metric:payment-service:db_pool_usage")
    )
    assert pool is not None
    assert set(rows[0].evidence_ids) == {ev.id, pool.id}  # the tool result is citable evidence
    await session.refresh(inv := await session.get_one(Investigation, inv.id))
    assert inv.status == "succeeded"
    assert inv.usage["llm_calls"] == 2
    assert inv.usage["tool_calls"] == 1
    assert all("messages" not in c for c in inv.calls)  # no prompt text stored
    assert (await session.scalar(select(LlmDailyUsage.tokens))) or 0 > 0
    assert (await session.scalar(select(func.count()).select_from(LlmCacheEntry))) == 2
    titles = list(
        (
            await session.execute(
                select(IncidentEvent.title).where(IncidentEvent.incident_id == inc.id)
            )
        ).scalars()
    )
    assert "Investigation succeeded: DB pool exhausted in payment-service" in titles


async def test_run_without_providers_fails_cleanly(
    session: AsyncSession, sessions: async_sessionmaker[AsyncSession]
) -> None:
    inc, _ = await seed(session)
    async with session.begin():
        inv = await create_investigation(session, inc.id, "manual", "dev")
    async with httpx.AsyncClient() as http:
        result = await run_investigation(Settings(), sessions, inv.id, GRAPH, http, providers=[])
    assert result.status == "failed"
    assert "no provider configured" in (result.error or "")


async def test_stale_runs_are_failed_and_unblock_new_runs(
    session: AsyncSession,
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A worker killed mid-run leaves the row "running"; the sweeper frees it (ADR 0015)."""
    inc, _ = await seed(session)
    async with session.begin():
        stuck = await create_investigation(session, inc.id, "opened", None)
        stuck.status = "running"
        stuck.started_at = NOW - timedelta(minutes=30)
    async with sessions() as s, s.begin():
        assert await fail_stale_investigations(s, NOW, timedelta(minutes=15)) == [stuck.id]
    async with sessions() as s:
        row = await s.get_one(Investigation, stuck.id)
        assert row.status == "failed"
        assert row.error is not None
        assert row.error.startswith("stale: still running")
    # A fresh run is no longer blocked.
    monkeypatch.setattr(jobs, "get_sessionmaker", lambda: sessions)

    async def fake_defer(investigation_id: str) -> None:
        return None

    monkeypatch.setattr(jobs.investigate_task, "defer_async", fake_defer)
    assert await jobs.request_investigation(inc.id, "manual") is not None
    # A recent run is left alone.
    async with sessions() as s, s.begin():
        assert await fail_stale_investigations(s, NOW, timedelta(minutes=15)) == []


async def test_automatic_investigations_are_capped_but_manual_runs_are_not(
    session: AsyncSession,
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inc, _ = await seed(session)
    async with session.begin():
        for _ in range(3):
            done = await create_investigation(session, inc.id, "grew", None)
            done.status = "succeeded"
            done.created_at = NOW - timedelta(hours=1)
    monkeypatch.setattr(jobs, "get_sessionmaker", lambda: sessions)

    async def fake_defer(investigation_id: str) -> None:
        return None

    monkeypatch.setattr(jobs.investigate_task, "defer_async", fake_defer)
    assert await jobs.request_investigation(inc.id, "grew") is None  # 3 automatic runs used
    assert await jobs.request_investigation(inc.id, "manual", "dev") is not None


async def test_automatic_investigations_need_a_gap(
    session: AsyncSession,
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inc, _ = await seed(session)
    async with session.begin():
        recent = await create_investigation(session, inc.id, "opened", None)
        recent.status = "succeeded"
    monkeypatch.setattr(jobs, "get_sessionmaker", lambda: sessions)

    async def fake_defer(investigation_id: str) -> None:
        return None

    monkeypatch.setattr(jobs.investigate_task, "defer_async", fake_defer)
    assert await jobs.request_investigation(inc.id, "grew") is None  # last run under 10 min ago


async def test_request_investigation_is_debounced(
    session: AsyncSession,
    sessions: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    inc, _ = await seed(session)
    deferred: list[str] = []

    async def fake_defer(investigation_id: str) -> None:
        deferred.append(investigation_id)

    monkeypatch.setattr(jobs, "get_sessionmaker", lambda: sessions)
    monkeypatch.setattr(jobs.investigate_task, "defer_async", fake_defer)
    first = await jobs.request_investigation(inc.id, "opened")
    second = await jobs.request_investigation(inc.id, "grew")
    assert first is not None
    assert second is None
    assert deferred == [str(first)]


async def test_similar_incidents_and_rendering(session: AsyncSession) -> None:
    inc, ev = await seed(session)
    old = Incident(
        title="HighErrorRate on payment-service",
        services=["payment-service"],
        opened_at=NOW - timedelta(days=2),
        last_activity_at=NOW,
        status="resolved",
        embedding=[1.0] + [0.0] * 767,
    )
    other = Incident(
        title="queue",
        services=["notification-worker"],
        opened_at=NOW - timedelta(days=3),
        last_activity_at=NOW,
        status="resolved",
        embedding=[0.0, 1.0] + [0.0] * 766,
    )
    session.add_all([old, other])
    inc.embedding = [0.9, 0.1] + [0.0] * 766
    await session.commit()
    similar = await find_similar(session, inc.id)
    assert [s.id for s in similar] == [str(old.id), str(other.id)]
    assert similar[0].similarity > similar[1].similarity
    assert "summary=" in render_evidence(ev)
    assert "Alerts: HighErrorRate" in embedding_text(inc, [Alert(alertname="HighErrorRate")], [ev])


Factory = Callable[..., TestClient]


async def test_api_latest_feedback_rerun_and_status(
    session: AsyncSession, make_api: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    inc, ev = await seed(session)
    inv = Investigation(
        incident_id=inc.id, trigger="opened", status="succeeded", usage={}, calls=[]
    )
    session.add(inv)
    await session.flush()
    hyp = HypothesisRow(
        investigation_id=inv.id,
        rank=1,
        title="pool",
        service="payment-service",
        category="connection_pool_exhaustion",
        confidence=0.7,
        evidence_ids=[ev.id],
        reasoning="r",
        next_checks=[],
    )
    session.add(hyp)
    await session.commit()
    api = make_api(faultline_auth_mode="disabled")
    csrf = {"X-Requested-With": "faultline"}

    latest = api.get(f"/api/incidents/{inc.id}/investigation").json()
    assert latest["hypotheses"][0]["evidence_ids"] == [str(ev.id)]
    assert api.post(f"/api/hypotheses/{hyp.id}/feedback", json={"vote": 1}).status_code == 403
    assert (
        api.post(f"/api/hypotheses/{hyp.id}/feedback", json={"vote": 1}, headers=csrf).status_code
        == 204
    )
    assert (
        api.post(f"/api/hypotheses/{hyp.id}/feedback", json={"vote": -1}, headers=csrf).status_code
        == 204
    )
    assert (
        api.post(f"/api/hypotheses/{hyp.id}/feedback", json={"vote": 5}, headers=csrf).status_code
        == 422
    )
    h = api.get(f"/api/incidents/{inc.id}/investigation").json()["hypotheses"][0]
    assert (h["votes_up"], h["votes_down"], h["my_vote"]) == (0, 1, -1)

    async def fake_request(
        incident_id: uuid.UUID, trigger: str, requested_by: str | None = None
    ) -> uuid.UUID | None:
        return None if trigger != "manual" else uuid.UUID(int=1)

    monkeypatch.setattr(jobs, "request_investigation", fake_request)
    resp = api.post(f"/api/incidents/{inc.id}/investigations", headers=csrf)
    assert resp.status_code == 202
    status = api.get("/api/llm/status").json()
    assert status["providers"] == []
    assert api.get(f"/api/incidents/{uuid.uuid4()}/investigation").status_code == 404
