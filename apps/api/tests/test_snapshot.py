from datetime import UTC, datetime

import httpx
import respx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from faultline_api.investigation import TOOL_MENU, benchmark_snapshot
from faultline_api.models import Evidence, Incident
from faultline_api.service_graph import ServiceGraph
from faultline_api.settings import Settings

NOW = datetime.now(UTC)


@respx.mock
async def test_snapshot_freezes_context_and_every_tool_answer(
    session: AsyncSession, database_url: str
) -> None:
    s = Settings()
    deps_rows = {
        "status": "success",
        "data": {"result": [{"metric": {"server_address": "payment-api"}, "value": [1, "0.3"]}]},
    }
    respx.get(f"{s.prometheus_url}/api/v1/query").mock(
        return_value=httpx.Response(200, json=deps_rows)
    )
    respx.get(f"{s.prometheus_url}/api/v1/query_range").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "success",
                "data": {"result": [{"metric": {}, "values": [[1, "0.1"], [2, "0.9"]]}]},
            },
        )
    )
    respx.get(f"{s.tempo_url}/api/search").mock(
        return_value=httpx.Response(200, json={"traces": []})
    )
    respx.get(f"{s.loki_url}/loki/api/v1/query_range").mock(
        return_value=httpx.Response(200, json={"data": {"result": []}})
    )
    respx.get(f"{s.grafana_url}/api/annotations").mock(return_value=httpx.Response(200, json=[]))

    inc = Incident(
        title="t", services=["payment-service"], opened_at=NOW, last_activity_at=NOW, status="open"
    )
    session.add(inc)
    await session.flush()
    session.add(
        Evidence(
            incident_id=inc.id,
            kind="metric_window",
            service="payment-service",
            title="base",
            source="prometheus",
            query="q",
            window_start=NOW,
            window_end=NOW,
            data={},
            dedupe_key="metric:payment-service:error_ratio",
        )
    )
    await session.commit()
    graph = ServiceGraph(frozenset({("order-service", "payment-service")}))
    sessions = async_sessionmaker(create_async_engine(database_url), expire_on_commit=False)
    async with httpx.AsyncClient() as http:
        snap = await benchmark_snapshot(s, sessions, inc.id, graph, http)

    assert len(snap["tool_results"]) == 2 * len(TOOL_MENU)  # payment-service + order-service
    deps = next(r for r in snap["tool_results"] if r["query"]["tool"] == "dependency_calls")
    assert deps["evidence"][0]["title"].endswith("calls to its dependencies")
    titles = [e["title"] for e in snap["context"]["evidence"]]
    assert not any("dependencies" in t or "pool usage" in t for t in titles)  # tool-only stays out
    assert snap["context"]["related_services"] == ["order-service"]
