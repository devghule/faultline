import asyncio
from collections.abc import Callable

from fastapi.testclient import TestClient

from faultline_api import __version__
from faultline_api.main import create_app


def test_healthz_reports_ok_and_version() -> None:
    client = TestClient(create_app())

    response = client.get("/healthz")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == __version__
    assert body["env"] in {"development", "production"}


def test_metrics_report_worker_queue_and_investigation_gauges(
    make_api: Callable[..., TestClient],
) -> None:
    body = make_api().get("/metrics").text

    assert "faultline_worker_up 0" in body  # no worker runs in tests
    assert "# TYPE faultline_jobs_waiting gauge" in body
    assert "faultline_investigation_oldest_open_seconds 0" in body
    assert "faultline_llm_tokens_daily_limit 500000" in body
    assert "# TYPE faultline_db_size_bytes gauge" in body


async def test_broadcaster_fans_out_and_resets_slow_subscribers() -> None:
    from faultline_api.routes import events

    b = events.Broadcaster()
    fast: asyncio.Queue[str] = asyncio.Queue(maxsize=events.QUEUE_SIZE)
    slow: asyncio.Queue[str] = asyncio.Queue(maxsize=2)
    b._subscribers.update({fast, slow})  # no listener task: exercise publish only
    for i in range(3):
        b.publish(f"m{i}")
    assert fast.qsize() == 3
    assert slow.get_nowait() == "event: reset\ndata: {}\n\n"  # overflow -> reset, not a pile-up


def test_live_events_are_capped(make_api: Callable[..., TestClient]) -> None:
    from faultline_api.routes import events

    api = make_api(faultline_auth_mode="disabled", sse_max_clients=1)
    events.broadcaster._subscribers.add(asyncio.Queue())
    try:
        assert api.get("/api/events").status_code == 503
    finally:
        events.broadcaster._subscribers.clear()


def test_readyz_checks_the_database(make_api: Callable[..., TestClient]) -> None:
    assert make_api().get("/readyz").text == "ready"
