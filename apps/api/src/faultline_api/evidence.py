"""Evidence collection (ADR 0007): snapshot telemetry around an incident.

Each source (Prometheus, Tempo, Loki, Grafana deploy annotations) is queried
independently; one failing never blocks the others. Every piece of evidence gets
a stable dedupe key per incident, so re-collection refreshes it in place and its
ID never changes (hypotheses in M3 cite these IDs).

Everything fetched here is untrusted telemetry: it is stored as data, bounded in
size, and never placed in the instruction part of a prompt.
"""

import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from statistics import fmean
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from faultline_api.incidents import add_event
from faultline_api.models import EventKind, Evidence, EvidenceKind, Incident
from faultline_api.notify import notify
from faultline_api.settings import Settings

log = logging.getLogger(__name__)

MAX_POINTS = 120
MAX_TRACES = 5
MAX_LOG_LINES = 20
MAX_LINE_CHARS = 500
RECENT = timedelta(minutes=5)


@dataclass(frozen=True)
class MetricSpec:
    key: str
    title: str
    query: str  # `{svc}` is replaced by the service name
    unit: str
    # A change is reported when the recent mean exceeds both ratio x baseline and the floor.
    change_ratio: float = 2.0
    floor: float = 0.0


METRICS: tuple[MetricSpec, ...] = (
    MetricSpec(
        "error_ratio",
        "5xx error ratio",
        'sum(rate(http_server_request_duration_seconds_count{job="target/{svc}",'
        'http_response_status_code=~"5.."}[1m]))'
        " / sum(rate(http_server_request_duration_seconds_count"
        '{job="target/{svc}"}[1m]))',
        "ratio",
        floor=0.02,
    ),
    MetricSpec(
        "latency_p95",
        "p95 request latency",
        "histogram_quantile(0.95, sum by (le) (rate(http_server_request_duration_seconds_bucket"
        '{job="target/{svc}"}[1m])))',
        "seconds",
        floor=0.2,
    ),
    MetricSpec(
        "throughput",
        "request rate",
        'sum(rate(http_server_request_duration_seconds_count{job="target/{svc}"}[1m]))',
        "req/s",
        change_ratio=3.0,
        floor=1.0,
    ),
    MetricSpec(
        "db_latency_p95",
        "p95 database operation latency",
        "histogram_quantile(0.95, sum by (le) (rate(db_client_operation_duration_seconds_bucket"
        '{job="target/{svc}"}[1m])))',
        "seconds",
        floor=0.1,
    ),
    MetricSpec(
        "upstream_failures",
        "failed upstream calls",
        'sum(rate(http_client_request_failures_total{job="target/{svc}"}[1m]))',
        "calls/s",
        floor=0.1,
    ),
    MetricSpec(
        "db_pool_usage",
        "DB connection pool usage",
        'sum(db_client_connection_count{job="target/{svc}",db_client_connection_state="used"})'
        ' / sum(db_client_connection_max{job="target/{svc}"})',
        "ratio",
        floor=0.8,
        change_ratio=1.5,
    ),
)
DEFAULT_METRICS = frozenset(m.key for m in METRICS if m.key != "db_pool_usage")


@dataclass
class Collected:
    evidence: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)


def _explore(
    settings: Settings, datasource: str, query: dict[str, Any], start: datetime, end: datetime
) -> str:
    left = {
        "datasource": datasource,
        "queries": [{"refId": "A", "datasource": {"uid": datasource}, **query}],
        "range": {
            "from": str(int(start.timestamp() * 1000)),
            "to": str(int(end.timestamp() * 1000)),
        },
    }
    return f"{settings.grafana_public_url.rstrip('/')}/explore?left={quote(json.dumps(left))}"


def downsample(
    points: list[tuple[float, float]], limit: int = MAX_POINTS
) -> list[tuple[float, float]]:
    if len(points) <= limit:
        return points
    step = len(points) / limit
    return [points[int(i * step)] for i in range(limit)]


def detect_change(
    points: list[tuple[float, float]], spec: MetricSpec, split_at: float
) -> tuple[float, float, float] | None:
    """Return (changed_at, baseline, recent) when the recent mean departs from the baseline."""
    baseline = [v for t, v in points if t < split_at]
    recent = [(t, v) for t, v in points if t >= split_at]
    if not recent:
        return None
    base = fmean(baseline) if baseline else 0.0
    now = fmean(v for _, v in recent)
    if now <= spec.floor or now < base * spec.change_ratio:
        return None
    threshold = max(spec.floor, base * spec.change_ratio)
    changed_at = next((t for t, v in recent if v > threshold), recent[0][0])
    return changed_at, base, now


class EvidenceCollector:
    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self.s = settings
        self.http = client

    async def collect(self, services: list[str], start: datetime, end: datetime) -> Collected:
        out = Collected()
        sources: list[tuple[str, Callable[[], Awaitable[None]]]] = [
            ("prometheus", lambda: self._metrics(services, start, end, out)),
            ("tempo", lambda: self._traces(services, start, end, out)),
            ("loki", lambda: self._logs(services, start, end, out)),
            ("grafana", lambda: self._deploys(services, start, end, out)),
        ]
        for name, run in sources:
            try:
                await run()
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                log.warning("evidence source %s failed: %s", name, exc)
                out.failures.append(name)
        return out

    async def _metrics(
        self,
        services: list[str],
        start: datetime,
        end: datetime,
        out: Collected,
        only: frozenset[str] = DEFAULT_METRICS,
    ) -> None:
        split_at = (end - RECENT).timestamp()
        for svc in services:
            for spec in (m for m in METRICS if m.key in only):
                query = spec.query.replace("{svc}", svc)
                resp = await self.http.get(
                    f"{self.s.prometheus_url}/api/v1/query_range",
                    params={
                        "query": query,
                        "start": start.timestamp(),
                        "end": end.timestamp(),
                        "step": "15s",
                    },
                )
                resp.raise_for_status()
                result = resp.json()["data"]["result"]
                if not result:
                    continue
                points = [
                    (float(t), float(v))
                    for t, v in result[0]["values"]
                    if v not in ("NaN", "+Inf", "-Inf")
                ]
                if not points:
                    continue
                change = detect_change(points, spec, split_at)
                summary: dict[str, Any] = {
                    "unit": spec.unit,
                    "min": min(v for _, v in points),
                    "max": max(v for _, v in points),
                    "last": points[-1][1],
                    "changed": change is not None,
                }
                if change:
                    summary |= {"baseline_mean": change[1], "recent_mean": change[2]}
                    at = datetime.fromtimestamp(change[0], UTC)
                    out.events.append(
                        {
                            "at": at,
                            "kind": EventKind.METRIC_CHANGE,
                            "service": svc,
                            "title": (
                                f"{svc}: {spec.title} rose from {change[1]:.3g}"
                                f" to {change[2]:.3g} {spec.unit}"
                            ),
                            "dedupe_key": f"metric-change:{svc}:{spec.key}",
                            "detail": {
                                "metric": spec.key,
                                "baseline": change[1],
                                "recent": change[2],
                            },
                        }
                    )
                out.evidence.append(
                    {
                        "kind": EvidenceKind.METRIC_WINDOW,
                        "service": svc,
                        "title": f"{svc}: {spec.title}",
                        "source": "prometheus",
                        "query": query,
                        "data": {"summary": summary, "points": downsample(points)},
                        "link": _explore(self.s, "prometheus", {"expr": query}, start, end),
                        "dedupe_key": f"metric:{svc}:{spec.key}",
                    }
                )

    async def _traces(
        self,
        services: list[str],
        start: datetime,
        end: datetime,
        out: Collected,
        only: str | None = None,
    ) -> None:
        for svc in services:
            for label, cond in (("error", "status = error"), ("slow", "duration > 500ms")):
                if only is not None and label != only:
                    continue
                q = f'{{ resource.service.name = "{svc}" && {cond} }}'
                resp = await self.http.get(
                    f"{self.s.tempo_url}/api/search",
                    params={
                        "q": q,
                        "start": int(start.timestamp()),
                        "end": int(end.timestamp()),
                        "limit": MAX_TRACES,
                    },
                )
                resp.raise_for_status()
                for tr in resp.json().get("traces", [])[:MAX_TRACES]:
                    trace_id = str(tr["traceID"])
                    root = str(tr.get("rootTraceName", ""))[:120]
                    out.evidence.append(
                        {
                            "kind": EvidenceKind.TRACE_SAMPLE,
                            "service": svc,
                            "title": f"{svc}: {label} trace {root}",
                            "source": "tempo",
                            "query": q,
                            "data": {
                                "trace_id": trace_id,
                                "root_service": str(tr.get("rootServiceName", ""))[:100],
                                "root_name": str(tr.get("rootTraceName", ""))[:200],
                                "duration_ms": tr.get("durationMs"),
                                "start_unix_nano": tr.get("startTimeUnixNano"),
                                "match": label,
                            },
                            "link": _explore(
                                self.s,
                                "tempo",
                                {"queryType": "traceql", "query": trace_id},
                                start,
                                end,
                            ),
                            "dedupe_key": f"trace:{trace_id}",
                        }
                    )

    async def _logs(
        self, services: list[str], start: datetime, end: datetime, out: Collected
    ) -> None:
        for svc in services:
            q = f'{{service_name="{svc}"}} |~ "(?i)(error|warn|exception|timeout)"'
            resp = await self.http.get(
                f"{self.s.loki_url}/loki/api/v1/query_range",
                params={
                    "query": q,
                    "start": int(start.timestamp() * 1e9),
                    "end": int(end.timestamp() * 1e9),
                    "limit": MAX_LOG_LINES,
                    "direction": "backward",
                },
            )
            resp.raise_for_status()
            lines = [
                {"ts": int(ts), "line": line[:MAX_LINE_CHARS]}
                for stream in resp.json()["data"]["result"]
                for ts, line in stream["values"]
            ]
            if not lines:
                continue
            lines.sort(key=lambda x: x["ts"], reverse=True)
            out.evidence.append(
                {
                    "kind": EvidenceKind.LOG_SAMPLE,
                    "service": svc,
                    "title": f"{svc}: recent error/warning logs",
                    "source": "loki",
                    "query": q,
                    "data": {"lines": lines[:MAX_LOG_LINES]},
                    "link": _explore(self.s, "loki", {"expr": q}, start, end),
                    "dedupe_key": f"logs:{svc}",
                }
            )

    async def _dependency_calls(
        self, svc: str, start: datetime, end: datetime, out: Collected
    ) -> None:
        """Outgoing calls of one service, per dependency: rate, failure ratio and p95."""
        sel = f'job="target/{svc}"'
        count = f"rate(http_client_request_duration_seconds_count{{{sel}}}[5m])"
        failures = f"rate(http_client_request_failures_total{{{sel}}}[5m])"
        buckets = f"rate(http_client_request_duration_seconds_bucket{{{sel}}}[5m])"
        queries = {
            "rps": f"sum by (server_address) ({count})",
            "fail_ratio": f"sum by (server_address) ({failures})"
            f" / sum by (server_address) ({count})",
            "p95_s": f"histogram_quantile(0.95, sum by (server_address, le) ({buckets}))",
        }
        rows: dict[str, dict[str, Any]] = {}
        for name, q in queries.items():
            resp = await self.http.get(
                f"{self.s.prometheus_url}/api/v1/query",
                params={"query": q, "time": end.timestamp()},
            )
            resp.raise_for_status()
            for r in resp.json()["data"]["result"]:
                server = str(r["metric"].get("server_address", "?"))[:100]
                value = r["value"][1]
                if value not in ("NaN", "+Inf", "-Inf"):
                    rows.setdefault(server, {"server": server})[name] = round(float(value), 4)
        if not rows:
            return
        out.evidence.append(
            {
                "kind": EvidenceKind.METRIC_WINDOW,
                "service": svc,
                "title": f"{svc}: calls to its dependencies",
                "source": "prometheus",
                "query": "\n".join(queries.values()),
                "data": {
                    "summary": {"unit": "table"},
                    "rows": sorted(rows.values(), key=lambda x: x["server"]),
                },
                "link": _explore(self.s, "prometheus", {"expr": queries["fail_ratio"]}, start, end),
                "dedupe_key": f"deps:{svc}",
            }
        )

    def _grafana_auth(self) -> dict[str, Any]:
        """Prefer a Viewer token; the admin login is a local-compose fallback."""
        token = self.s.grafana_api_token.get_secret_value()
        if token:
            return {"headers": {"Authorization": f"Bearer {token}"}}
        return {
            "auth": (self.s.grafana_admin_user, self.s.grafana_admin_password.get_secret_value())
        }

    async def _deploys(
        self, services: list[str], start: datetime, end: datetime, out: Collected
    ) -> None:
        resp = await self.http.get(
            f"{self.s.grafana_url}/api/annotations",
            params={
                "tags": "deploy",
                "from": int(start.timestamp() * 1000),
                "to": int(end.timestamp() * 1000),
                "limit": 50,
            },
            **self._grafana_auth(),
        )
        resp.raise_for_status()
        for ann in resp.json():
            tags = [str(t) for t in ann.get("tags", [])]
            svc = next((t for t in tags if t in services), None)
            if svc is None:
                continue
            version = next(
                (t.removeprefix("version:") for t in tags if t.startswith("version:")), None
            )
            at = datetime.fromtimestamp(int(ann["time"]) / 1000, UTC)
            text = str(ann.get("text", ""))[:300]
            out.evidence.append(
                {
                    "kind": EvidenceKind.DEPLOY,
                    "service": svc,
                    "title": text or f"Deployed {svc}",
                    "source": "grafana",
                    "query": "annotations tags=deploy",
                    "data": {
                        "at": at.isoformat(),
                        "version": version,
                        "tags": tags[:10],
                        "text": text,
                    },
                    "link": None,
                    "dedupe_key": f"deploy:{ann['id']}",
                }
            )
            out.events.append(
                {
                    "at": at,
                    "kind": EventKind.DEPLOY,
                    "service": svc,
                    "title": text or f"Deployed {svc}",
                    "dedupe_key": f"deploy:{ann['id']}",
                    "detail": {"version": version},
                }
            )


async def store(
    session: AsyncSession, incident: Incident, collected: Collected, start: datetime, end: datetime
) -> int:
    """Upsert evidence (stable IDs) and timeline events; return the evidence count stored."""
    for ev in collected.evidence:
        stmt = insert(Evidence).values(
            id=uuid.uuid4(), incident_id=incident.id, window_start=start, window_end=end, **ev
        )
        await session.execute(
            stmt.on_conflict_do_update(
                constraint="evidence_dedupe_uq",
                set_={
                    "title": stmt.excluded.title,
                    "query": stmt.excluded.query,
                    "data": stmt.excluded.data,
                    "link": stmt.excluded.link,
                    "window_start": stmt.excluded.window_start,
                    "window_end": stmt.excluded.window_end,
                    "captured_at": datetime.now(UTC),
                },
            )
        )
    for e in collected.events:
        await add_event(session, incident.id, **e)
    incident.evidence_failures = sorted(collected.failures)
    await notify(session, "evidence", incident_id=str(incident.id), count=len(collected.evidence))
    return len(collected.evidence)


def window_for(
    incident: Incident, lookback: timedelta, now: datetime | None = None
) -> tuple[datetime, datetime]:
    end = incident.resolved_at or now or datetime.now(UTC)
    return incident.opened_at - lookback, end
