from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api import jobs
from faultline_api.auth import SESSION_COOKIE, User, encode_session
from faultline_api.models import Alert, Evidence, Incident, IncidentEvent
from faultline_api.service_graph import ServiceGraph
from faultline_api.settings import Settings

NOW = datetime.now(UTC)


async def seed(session: AsyncSession, n: int = 3) -> list[Incident]:
    incidents = []
    for i in range(n):
        inc = Incident(
            title=f"HighErrorRate on svc-{i}",
            services=["payment-service"] if i == 0 else [f"svc-{i}"],
            opened_at=NOW - timedelta(minutes=i),
            last_activity_at=NOW,
            status="open" if i < 2 else "resolved",
        )
        session.add(inc)
        incidents.append(inc)
    await session.flush()
    first = incidents[0]
    session.add_all(
        [
            Alert(
                fingerprint="a1",
                alertname="HighErrorRate",
                status="firing",
                service="payment-service",
                labels={},
                annotations={},
                starts_at=NOW,
                incident_id=first.id,
            ),
            IncidentEvent(
                incident_id=first.id,
                at=NOW,
                kind="status_change",
                title="Incident opened",
                detail={},
                dedupe_key="opened",
            ),
            Evidence(
                incident_id=first.id,
                kind="deploy",
                service="payment-service",
                title="Deployed",
                source="grafana",
                query="q",
                window_start=NOW,
                window_end=NOW,
                data={},
                dedupe_key="d1",
            ),
        ]
    )
    await session.commit()
    return incidents


Factory = Callable[..., TestClient]


@pytest.fixture
def api(make_api: Factory) -> TestClient:
    return make_api(faultline_auth_mode="disabled")


async def test_list_filters_and_keyset_pagination(session: AsyncSession, api: TestClient) -> None:
    incidents = await seed(session)
    page1 = api.get("/api/incidents", params={"limit": 2}).json()
    assert [i["id"] for i in page1["items"]] == [str(incidents[0].id), str(incidents[1].id)]
    assert page1["items"][0]["firing_count"] == 1
    page2 = api.get("/api/incidents", params={"limit": 2, "cursor": page1["next_cursor"]}).json()
    assert [i["id"] for i in page2["items"]] == [str(incidents[2].id)]
    assert page2["next_cursor"] is None
    open_only = api.get("/api/incidents", params={"status": "open"}).json()["items"]
    assert len(open_only) == 2
    by_service = api.get("/api/incidents", params={"service": "payment-service"}).json()["items"]
    assert [i["id"] for i in by_service] == [str(incidents[0].id)]
    assert api.get("/api/incidents", params={"q": "100%_"}).json()["items"] == []
    assert api.get("/api/incidents", params={"cursor": "garbage"}).status_code == 400


async def test_detail_timeline_evidence_graph(
    session: AsyncSession, api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    [inc, *_] = await seed(session)

    async def graph() -> ServiceGraph:
        return ServiceGraph(
            frozenset(
                {("order-service", "payment-service"), ("order-service", "inventory-service")}
            )
        )

    monkeypatch.setattr(jobs.service_graph(), "get", graph)
    detail = api.get(f"/api/incidents/{inc.id}").json()
    assert detail["alerts"][0]["alertname"] == "HighErrorRate"
    assert api.get(f"/api/incidents/{inc.id}/timeline").json()[0]["title"] == "Incident opened"
    assert len(api.get(f"/api/incidents/{inc.id}/evidence", params={"kind": "deploy"}).json()) == 1
    g = api.get(f"/api/incidents/{inc.id}/graph").json()
    assert {n["id"] for n in g["nodes"]} == {"order-service", "payment-service"}
    assert next(n for n in g["nodes"] if n["id"] == "payment-service")["firing"] == 1
    assert api.get("/api/incidents/00000000-0000-0000-0000-000000000000").status_code == 404


async def test_manual_resolve_requires_csrf_header(session: AsyncSession, api: TestClient) -> None:
    [inc, *_] = await seed(session)
    assert api.post(f"/api/incidents/{inc.id}/resolve").status_code == 403
    resp = api.post(f"/api/incidents/{inc.id}/resolve", headers={"X-Requested-With": "faultline"})
    assert resp.status_code == 200
    assert resp.json()["status"] == "resolved"
    assert api.get(f"/api/incidents/{inc.id}").json()["resolved_by"] == "local"


GH = {
    "faultline_auth_mode": "github",
    "github_oauth_client_id": "cid",
    "github_oauth_client_secret": "csecret",
    "session_secret": "s" * 32,
    "allowed_github_logins": "devghule",
}


def test_api_requires_a_session_in_github_mode(make_api: Factory) -> None:
    client = make_api(**GH)
    assert client.get("/api/incidents").status_code == 401
    assert client.get("/auth/me").status_code == 401
    token = encode_session(Settings(**GH), User(login="devghule"))  # type: ignore[arg-type]
    client.cookies.set(SESSION_COOKIE, token)
    assert client.get("/auth/me").json()["user"]["login"] == "devghule"
    client.cookies.set(SESSION_COOKIE, token + "tampered")
    assert client.get("/auth/me").status_code == 401


@respx.mock
def test_github_oauth_flow(make_api: Factory) -> None:
    client = make_api(**GH)
    login = client.get("/auth/github/login", follow_redirects=False)
    assert login.status_code == 307
    params = parse_qs(urlparse(login.headers["location"]).query)
    assert params["client_id"] == ["cid"]
    state = params["state"][0]

    respx.post("https://github.com/login/oauth/access_token").mock(
        return_value=httpx.Response(200, json={"access_token": "gho_x"})
    )
    user = respx.get("https://api.github.com/user")
    user.mock(return_value=httpx.Response(200, json={"login": "devghule", "name": "Dev"}))

    assert (
        client.get(
            "/auth/github/callback", params={"code": "c", "state": "wrong"}, follow_redirects=False
        ).status_code
        == 400
    )
    ok = client.get(
        "/auth/github/callback", params={"code": "c", "state": state}, follow_redirects=False
    )
    assert ok.status_code == 307
    assert SESSION_COOKIE in ok.cookies
    assert client.get("/auth/me").json()["user"]["name"] == "Dev"

    # a login outside the allow-list is refused
    client.cookies.clear()
    state2 = parse_qs(
        urlparse(client.get("/auth/github/login", follow_redirects=False).headers["location"]).query
    )["state"][0]
    user.mock(return_value=httpx.Response(200, json={"login": "stranger"}))
    assert (
        client.get(
            "/auth/github/callback", params={"code": "c", "state": state2}, follow_redirects=False
        ).status_code
        == 403
    )


def test_automation_token_for_the_chaos_lab(make_api: Factory) -> None:
    client = make_api(**GH, automation_token="t0ken")
    ok = client.get("/auth/me", headers={"Authorization": "Bearer t0ken"})
    assert ok.json()["user"]["login"] == "chaos-lab"
    assert (
        client.get("/api/incidents", headers={"Authorization": "Bearer t0ken"}).status_code == 200
    )
    assert client.get("/auth/me", headers={"Authorization": "Bearer wrong"}).status_code == 401
    # Without a configured token, a bearer header grants nothing.
    assert (
        make_api(**GH).get("/auth/me", headers={"Authorization": "Bearer t0ken"}).status_code == 401
    )


def test_automation_token_cannot_write_except_benchmark_snapshots(make_api: Factory) -> None:
    client = make_api(**GH, automation_token="t0ken")
    bot = {"Authorization": "Bearer t0ken", "X-Requested-With": "faultline"}
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.post(f"/api/incidents/{missing}/resolve", headers=bot).status_code == 403
    assert client.post(f"/api/incidents/{missing}/investigations", headers=bot).status_code == 403
    # Allowed through auth; 404 because the incident does not exist.
    assert (
        client.post(f"/api/incidents/{missing}/benchmark-snapshot", headers=bot).status_code == 404
    )
