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
