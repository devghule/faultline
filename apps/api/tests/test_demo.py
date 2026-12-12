from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from faultline_api import demo
from faultline_api.models import DemoRun
from faultline_api.settings import Settings

Factory = Callable[..., TestClient]
CSRF = {"X-Requested-With": "faultline"}
DEMO: dict[str, Any] = {
    "demo_enabled": True,
    "demo_chaos_token": "ct",
    "demo_service_url_template": "http://{service}:{port}",
    "demo_toxiproxy_url": "http://toxi:8474",
    "faultline_auth_mode": "github",
    "public_read": True,
    "session_secret": "s" * 32,
    "trusted_proxy_hops": 1,
}


def ip(n: int) -> dict[str, str]:
    # The client claims 198.51.100.9; Traefik (one trusted hop) appends the real peer.
    return {**CSRF, "X-Forwarded-For": f"198.51.100.9, 203.0.113.{n}"}


@respx.mock
async def test_break_it_rules(session: AsyncSession, make_api: Factory) -> None:
    chaos = respx.post("http://payment-service:8082/chaos/faults").mock(
        return_value=httpx.Response(201, json={"id": "f1"})
    )
    api = make_api(**DEMO)

    status = api.get("/api/demo").json()
    assert status["enabled"] is True
    assert len(status["menu"]) == 5
    assert status["remaining_for_you"] == 3

    assert (
        api.post("/api/demo/faults", json={"fault": "payment-latency"}).status_code == 403
    )  # CSRF
    assert (
        api.post("/api/demo/faults", json={"fault": "drop-database"}, headers=ip(1)).status_code
        == 422
    )
    ok = api.post("/api/demo/faults", json={"fault": "payment-latency"}, headers=ip(1))
    assert ok.status_code == 201
    sent = chaos.calls[0].request
    assert sent.headers["x-chaos-token"] == "ct"
    assert b'"duration_s":300' in sent.content.replace(b" ", b"")

    # one fault at a time, for everyone
    busy = api.post("/api/demo/faults", json={"fault": "payment-errors"}, headers=ip(2))
    assert busy.status_code == 409
    assert int(busy.headers["retry-after"]) > 200
    assert api.get("/api/demo", headers=ip(2)).json()["active"]["fault"] == "payment-latency"

    # after it ends: cooldown, then the per-visitor hourly limit
    await session.execute(update(DemoRun).values(ends_at=datetime.now(UTC) - timedelta(seconds=10)))
    await session.commit()
    assert (
        api.post("/api/demo/faults", json={"fault": "payment-errors"}, headers=ip(1)).status_code
        == 429
    )
    for _ in range(2):
        await session.execute(
            update(DemoRun).values(
                ends_at=datetime.now(UTC) - timedelta(minutes=5), stopped_at=None
            )
        )
        await session.commit()
        assert (
            api.post(
                "/api/demo/faults", json={"fault": "payment-errors"}, headers=ip(1)
            ).status_code
            == 201
        )
    await session.execute(update(DemoRun).values(ends_at=datetime.now(UTC) - timedelta(minutes=5)))
    await session.commit()
    limited = api.post("/api/demo/faults", json={"fault": "payment-errors"}, headers=ip(1))
    assert limited.status_code == 429
    assert "hourly limit" in limited.json()["detail"]
    assert (
        api.post("/api/demo/faults", json={"fault": "payment-errors"}, headers=ip(3)).status_code
        == 201
    )

    # visitors are stored as salted hashes only
    visitors = (await session.execute(select(DemoRun.visitor))).scalars().all()
    assert all(len(v) == 64 and "203.0.113" not in v for v in visitors)


@respx.mock
async def test_toxiproxy_fault_is_undone_by_the_sweep(
    session: AsyncSession, database_url: str
) -> None:
    disable = respx.post("http://toxi:8474/proxies/inventory-cache").mock(
        return_value=httpx.Response(200)
    )
    s = Settings(**DEMO)
    sessions = async_sessionmaker(create_async_engine(database_url), expire_on_commit=False)
    async with httpx.AsyncClient() as http:
        async with sessions() as db, db.begin():
            run = await demo.start(db, s, http, "inventory-cache-outage", "v")
        assert b'"enabled":false' in disable.calls[0].request.content.replace(b" ", b"")
        async with sessions() as db:
            assert await demo.expired(db, datetime.now(UTC) + timedelta(minutes=6)) == [run.id]
        async with sessions() as db, db.begin():
            assert await demo.stop(db, s, http, run.id)
            assert not await demo.stop(db, s, http, run.id)  # idempotent
    assert b'"enabled":true' in disable.calls[-1].request.content.replace(b" ", b"")


@respx.mock
async def test_failed_proxy_undo_is_retried(session: AsyncSession, database_url: str) -> None:
    respx.post("http://toxi:8474/proxies/inventory-cache").mock(
        side_effect=[httpx.Response(200), httpx.ConnectError("down"), httpx.Response(200)]
    )
    s = Settings(**DEMO)
    sessions = async_sessionmaker(create_async_engine(database_url), expire_on_commit=False)
    async with httpx.AsyncClient() as http:
        async with sessions() as db, db.begin():
            run = await demo.start(db, s, http, "inventory-cache-outage", "v")
        try:
            async with sessions() as db, db.begin():
                await demo.stop(db, s, http, run.id)
        except httpx.HTTPError:
            pass
        async with sessions() as db:
            assert (await db.get_one(DemoRun, run.id)).stopped_at is None  # still to do
        async with sessions() as db, db.begin():
            assert await demo.stop(db, s, http, run.id)


def test_demo_off_by_default(make_api: Factory) -> None:
    api = make_api(faultline_auth_mode="disabled")
    assert api.get("/api/demo").json()["enabled"] is False
    assert (
        api.post("/api/demo/faults", json={"fault": "payment-latency"}, headers=CSRF).status_code
        == 404
    )


def test_public_read_only(make_api: Factory) -> None:
    api = make_api(**DEMO)
    me = api.get("/auth/me").json()
    assert me["user"]["login"] == "guest"
    assert me["public_read"] is True
    assert api.get("/api/incidents").status_code == 200
    fake = "00000000-0000-0000-0000-000000000001"
    assert api.post(f"/api/incidents/{fake}/resolve", headers=CSRF).status_code == 401
    assert api.post(f"/api/incidents/{fake}/investigations", headers=CSRF).status_code == 401
    assert (
        api.post(f"/api/hypotheses/{fake}/feedback", json={"vote": 1}, headers=CSRF).status_code
        == 401
    )
    private = make_api(**(DEMO | {"public_read": False}))
    assert private.get("/api/incidents").status_code == 401


def test_costs(make_api: Factory) -> None:
    body = (
        make_api(faultline_auth_mode="disabled", prometheus_url="http://127.0.0.1:1")
        .get("/api/costs")
        .json()
    )
    assert body["monthly_cost_inr"] == 0
    assert body["live"]["faultline_db_bytes"] > 0
    assert body["live"]["prometheus_tsdb_bytes"] is None  # unreachable is reported, not guessed
    assert any(t["service"] == "Oracle Cloud Always Free" for t in body["free_tiers"])


def test_client_ip_ignores_client_written_forwarded_entries() -> None:
    from starlette.requests import Request

    from faultline_api.routes.demo import client_ip

    def req(xff: str | None) -> Request:
        headers = [(b"x-forwarded-for", xff.encode())] if xff is not None else []
        return Request({"type": "http", "headers": headers, "client": ("10.42.0.7", 1234)})

    assert client_ip(req("1.1.1.1"), 0) == "10.42.0.7"  # no proxy trusted: socket peer
    assert client_ip(req("1.1.1.1, 203.0.113.5"), 1) == "203.0.113.5"
    assert client_ip(req("1.1.1.1, 203.0.113.5, 10.0.0.2"), 2) == "203.0.113.5"
    assert client_ip(req(None), 1) == "10.42.0.7"  # header missing: fall back to the peer
