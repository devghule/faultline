"""Caller -> callee edges between services, from Tempo's service graph metrics in Prometheus."""

import time
from dataclasses import dataclass, field

import httpx

QUERY = "sum by (client, server) (increase(traces_service_graph_request_total[30m])) > 0"
CACHE_S = 60.0


@dataclass(frozen=True)
class ServiceGraph:
    edges: frozenset[tuple[str, str]] = field(default_factory=frozenset)

    def neighbours(self, service: str) -> set[str]:
        return {b for a, b in self.edges if a == service} | {
            a for a, b in self.edges if b == service
        }

    def related(self, a: str, b: str) -> bool:
        """Same service, or one hop apart in either direction."""
        return a == b or (a, b) in self.edges or (b, a) in self.edges


class ServiceGraphClient:
    def __init__(self, prometheus_url: str, http: httpx.AsyncClient | None = None) -> None:
        self._url = prometheus_url.rstrip("/")
        self._http = http or httpx.AsyncClient(timeout=5.0)
        self._cached: ServiceGraph | None = None
        self._fetched_at = 0.0

    async def aclose(self) -> None:
        await self._http.aclose()

    async def get(self) -> ServiceGraph:
        if self._cached is not None and time.monotonic() - self._fetched_at < CACHE_S:
            return self._cached
        try:
            res = await self._http.get(f"{self._url}/api/v1/query", params={"query": QUERY})
            res.raise_for_status()
            edges = frozenset(
                (r["metric"]["client"], r["metric"]["server"])
                for r in res.json()["data"]["result"]
                if r["metric"].get("client") and r["metric"].get("server")
            )
            self._cached = ServiceGraph(edges)
        except (httpx.HTTPError, KeyError, ValueError):
            # Prometheus down: keep the last known graph (or none) rather than failing grouping.
            self._cached = self._cached or ServiceGraph()
        self._fetched_at = time.monotonic()
        return self._cached
