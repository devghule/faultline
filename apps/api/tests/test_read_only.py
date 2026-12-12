"""Faultline is read-only (CLAUDE.md): everything the investigator's tools and the evidence
collector send to the observability backends must be a read (GET)."""

import contextlib
from datetime import UTC, datetime, timedelta

import httpx
import respx

from faultline_api.evidence import Collected, EvidenceCollector
from faultline_api.settings import Settings


@respx.mock(assert_all_mocked=True)
async def test_evidence_and_tool_queries_only_read(respx_mock: respx.MockRouter) -> None:
    respx_mock.route().mock(return_value=httpx.Response(200, json={}))
    end = datetime.now(UTC)
    start = end - timedelta(minutes=15)
    async with httpx.AsyncClient() as http:
        collector = EvidenceCollector(Settings(_env_file=None), http)
        await collector.collect(["payment-service", "order-service"], start, end)
        # Tools the investigator can call that collect() does not cover.
        # The empty fake responses do not parse; only the requests matter here.
        with contextlib.suppress(KeyError, ValueError, TypeError):
            await collector._dependency_calls("payment-service", start, end, Collected())

    methods = {call.request.method for call in respx_mock.calls}
    assert respx_mock.calls, "expected the collector to query the backends"
    assert methods == {"GET"}, f"non-read requests sent: {methods - {'GET'}}"
