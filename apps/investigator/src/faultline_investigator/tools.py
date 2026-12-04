"""Read-only tool interface. The API implements it against Prometheus/Loki/Tempo/Grafana
and stores each result as evidence, so it can be cited by ID."""

from typing import Protocol

from faultline_investigator.models import EvidenceItem, ToolQuery


class ToolRunner(Protocol):
    async def run(self, query: ToolQuery) -> EvidenceItem | None: ...


def validate_queries(
    queries: list[ToolQuery], allowed_services: set[str], limit: int
) -> list[ToolQuery]:
    """Keep only well-formed queries for known services; drop duplicates."""
    out: list[ToolQuery] = []
    seen: set[tuple[str, str, str | None]] = set()
    for q in queries:
        if q.service not in allowed_services:
            continue
        if q.tool == "metric_window" and q.metric is None:
            continue
        key = (q.tool, q.service, q.metric if q.tool == "metric_window" else None)
        if key in seen:
            continue
        seen.add(key)
        out.append(q)
        if len(out) >= limit:
            break
    return out
