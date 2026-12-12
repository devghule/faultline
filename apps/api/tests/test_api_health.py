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
