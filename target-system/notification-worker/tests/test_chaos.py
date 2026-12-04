import pytest
from aiohttp.test_utils import TestClient, TestServer

from notification_worker.chaos import FaultRegistry, SendFailedError
from notification_worker.health import create_app

TOKEN = "test-chaos-token-123"


@pytest.fixture
def chaos_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CHAOS_ENABLED", "true")
    monkeypatch.setenv("CHAOS_TOKEN", TOKEN)


@pytest.mark.usefixtures("chaos_env")
async def test_fault_api_requires_token_and_drives_send_failures() -> None:
    faults = FaultRegistry()
    async with TestClient(TestServer(create_app(lambda: True, faults))) as client:
        bad = await client.post(
            "/chaos/faults", json={"type": "error_rate", "params": {"ratio": 1}}
        )
        assert bad.status == 401

        created = await client.post(
            "/chaos/faults",
            json={"type": "error_rate", "params": {"ratio": 1}, "duration_s": 60},
            headers={"x-chaos-token": TOKEN},
        )
        assert created.status == 201
        fault_id = (await created.json())["id"]

        with pytest.raises(SendFailedError, match="provider"):
            await faults.before_send()

        listed = await client.get("/chaos/faults", headers={"x-chaos-token": TOKEN})
        assert len(await listed.json()) == 1
        stopped = await client.delete(f"/chaos/faults/{fault_id}", headers={"x-chaos-token": TOKEN})
        assert stopped.status == 204
        await faults.before_send()  # no fault: no error


@pytest.mark.usefixtures("chaos_env")
async def test_invalid_faults_are_rejected() -> None:
    async with TestClient(TestServer(create_app(lambda: True))) as client:
        res = await client.post(
            "/chaos/faults",
            json={"type": "slow_query", "params": {}},
            headers={"x-chaos-token": TOKEN},
        )
        assert res.status == 400


async def test_routes_do_not_exist_without_chaos_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CHAOS_ENABLED", raising=False)
    async with TestClient(TestServer(create_app(lambda: True))) as client:
        res = await client.post("/chaos/faults", json={}, headers={"x-chaos-token": TOKEN})
        assert res.status == 404
