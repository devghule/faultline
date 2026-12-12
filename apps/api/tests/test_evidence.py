from datetime import UTC, datetime, timedelta

import httpx
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.evidence import METRICS, EvidenceCollector, detect_change, downsample, store
from faultline_api.incidents import quiet_incidents, resolve_incident
from faultline_api.models import Alert, Evidence, Incident, IncidentEvent
from faultline_api.settings import Settings

END = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
START = END - timedelta(minutes=15)
S = Settings(
    prometheus_url="http://prom",
    tempo_url="http://tempo",
    loki_url="http://loki",
    grafana_url="http://grafana",
    grafana_public_url="http://localhost:3000",
)
ERR = METRICS[0]


def series(before: float, after: float) -> list[list[object]]:
    t0 = int(START.timestamp())
    return [
        [t0 + i * 15, str(before if t0 + i * 15 < END.timestamp() - 300 else after)]
        for i in range(61)
    ]


def test_detect_change() -> None:
    split = END.timestamp() - 300
    jump = [(float(t), float(v)) for t, v in series(0.0, 0.5)]  # type: ignore[arg-type]
    flat = [(float(t), float(v)) for t, v in series(0.01, 0.01)]  # type: ignore[arg-type]
    change = detect_change(jump, ERR, split)
    assert change is not None
    assert change[2] == 0.5
    assert detect_change(flat, ERR, split) is None


def test_downsample_bounds_size() -> None:
    assert len(downsample([(float(i), 1.0) for i in range(1000)], 120)) == 120


def mock_backends(router: respx.Router, *, loki_down: bool = False) -> None:
    def prom(request: httpx.Request) -> httpx.Response:
        q = request.url.params["query"]
        values = series(0.0, 0.5) if "5.." in q else []
        result = [{"metric": {}, "values": values}] if values else []
        return httpx.Response(200, json={"status": "success", "data": {"result": result}})

    router.get("http://prom/api/v1/query_range").mock(side_effect=prom)
    router.get("http://tempo/api/search").mock(
        return_value=httpx.Response(
            200,
            json={
                "traces": [
                    {
                        "traceID": "abc123",
                        "rootServiceName": "order-service",
                        "rootTraceName": "POST /orders",
                        "durationMs": 900,
                    }
                ]
            },
        )
    )
    router.get("http://loki/loki/api/v1/query_range").mock(
        return_value=httpx.Response(503)
        if loki_down
        else httpx.Response(
            200,
            json={
                "data": {"result": [{"stream": {}, "values": [["1", "ERROR boom " + "x" * 900]]}]}
            },
        )
    )
    router.get("http://grafana/api/annotations").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": 7,
                    "time": int(END.timestamp() * 1000) - 60000,
                    "tags": ["deploy", "payment-service", "version:1.1.0"],
                    "text": "Deployed payment-service 1.0.0 → 1.1.0",
                },
                {
                    "id": 8,
                    "time": int(END.timestamp() * 1000),
                    "tags": ["deploy", "other"],
                    "text": "x",
                },
            ],
        )
    )


@respx.mock
async def test_collects_every_source_and_bounds_data() -> None:
    mock_backends(respx.mock)
    async with httpx.AsyncClient() as client:
        out = await EvidenceCollector(S, client).collect(["payment-service"], START, END)
    kinds = sorted({e["kind"] for e in out.evidence})
    assert kinds == ["deploy", "log_sample", "metric_window", "trace_sample"]
    assert out.failures == []
    log = next(e for e in out.evidence if e["kind"] == "log_sample")
    assert len(log["data"]["lines"][0]["line"]) == 500
    assert {e["kind"] for e in out.events} == {"metric_change", "deploy"}
    metric = next(e for e in out.evidence if e["kind"] == "metric_window")
    assert metric["link"].startswith("http://localhost:3000/explore?left=")


@respx.mock
async def test_one_failing_source_does_not_block_the_others() -> None:
    mock_backends(respx.mock, loki_down=True)
    async with httpx.AsyncClient() as client:
        out = await EvidenceCollector(S, client).collect(["payment-service"], START, END)
    assert out.failures == ["loki"]
    assert any(e["kind"] == "trace_sample" for e in out.evidence)


@respx.mock
async def test_store_keeps_ids_stable_and_resolve_flow(session: AsyncSession) -> None:
    mock_backends(respx.mock)
    now = datetime.now(UTC)
    incident = Incident(
        title="t", services=["payment-service"], opened_at=now, last_activity_at=now
    )
    session.add(incident)
    await session.flush()
    async with httpx.AsyncClient() as client:
        out = await EvidenceCollector(S, client).collect(["payment-service"], START, END)
    await store(session, incident, out, START, END)
    first = {
        e.dedupe_key: e.id
        for e in (
            await session.execute(select(Evidence).where(Evidence.incident_id == incident.id))
        ).scalars()
    }
    await store(session, incident, out, START, END)
    await session.commit()
    second = {
        e.dedupe_key: e.id
        for e in (
            await session.execute(select(Evidence).where(Evidence.incident_id == incident.id))
        ).scalars()
    }
    assert first == second
    assert "deploy:7" in first

    session.add(
        Alert(
            fingerprint="fp-quiet",
            alertname="HighErrorRate",
            starts_at=now - timedelta(minutes=20),
            ends_at=now - timedelta(minutes=10),
            status="resolved",
            service="payment-service",
            labels={},
            annotations={},
            incident_id=incident.id,
        )
    )
    await session.commit()
    assert incident.id in await quiet_incidents(session, timedelta(minutes=5))
    assert incident.id not in await quiet_incidents(session, timedelta(minutes=15))
    assert await resolve_incident(session, incident.id, "auto")
    assert not await resolve_incident(session, incident.id, "dev")
    await session.commit()
    titles = (
        await session.execute(
            select(IncidentEvent.title).where(IncidentEvent.incident_id == incident.id)
        )
    ).scalars()
    assert "Auto-resolved: all alerts quiet" in list(titles)


async def test_failed_sources_are_recorded_on_the_incident(session: AsyncSession) -> None:
    from faultline_api.evidence import Collected, store

    inc = Incident(
        title="t",
        services=["payment-service"],
        opened_at=datetime.now(UTC),
        last_activity_at=datetime.now(UTC),
        status="open",
    )
    session.add(inc)
    await session.flush()
    now = datetime.now(UTC)
    await store(session, inc, Collected(failures=["tempo", "loki"]), now, now)
    await session.commit()
    assert inc.evidence_failures == ["loki", "tempo"]
