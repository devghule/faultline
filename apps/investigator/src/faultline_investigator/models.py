"""Investigation inputs and outputs. The API maps its DB rows to these."""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class EvidenceItem(BaseModel):
    id: str
    kind: str
    service: str | None = None
    title: str
    # Compact, bounded text rendering of the evidence data (untrusted telemetry).
    summary: str = ""


class AlertItem(BaseModel):
    name: str
    service: str | None
    status: str
    summary: str = ""
    starts_at: str


class SimilarIncident(BaseModel):
    id: str
    title: str
    services: list[str]
    similarity: float
    root_cause: str | None = None


class IncidentContext(BaseModel):
    id: str
    title: str
    services: list[str]
    # Services one hop away in the service graph: allowed for tools and as root causes.
    related_services: list[str] = []
    alerts: list[AlertItem]
    evidence: list[EvidenceItem]
    timeline: list[str] = []
    similar: list[SimilarIncident] = []
    # Evidence sources that could not be queried; absence of evidence from them proves nothing.
    unavailable_sources: list[str] = []

    def allowed_services(self) -> list[str]:
        return sorted(set(self.services) | set(self.related_services))


class Category(StrEnum):
    APPLICATION_ERRORS = "application_errors"
    LATENCY_REGRESSION = "latency_regression"
    DATABASE_SLOW_QUERIES = "database_slow_queries"
    CONNECTION_POOL_EXHAUSTION = "connection_pool_exhaustion"
    UPSTREAM_DEPENDENCY = "upstream_dependency"
    BAD_DEPLOY = "bad_deploy"
    CAPACITY = "capacity"
    CACHE_FAILURE = "cache_failure"
    QUEUE_BACKLOG = "queue_backlog"
    RESOURCE_EXHAUSTION = "resource_exhaustion"
    NETWORK = "network"
    CRASH_RESTART = "crash_restart"
    OTHER = "other"


ToolKind = Literal[
    "metric_window", "error_logs", "error_traces", "slow_traces", "deploys", "dependency_calls"
]
MetricName = Literal[
    "error_ratio",
    "latency_p95",
    "throughput",
    "db_latency_p95",
    "upstream_failures",
    "db_pool_usage",
]


class ToolQuery(BaseModel):
    """A follow-up query from a fixed menu. The model never writes raw PromQL/LogQL."""

    tool: ToolKind
    service: str = Field(max_length=100)
    metric: MetricName | None = None
    reason: str = Field(default="", max_length=200)


class Triage(BaseModel):
    summary: str = Field(max_length=1200)
    suspect_services: list[str] = Field(default_factory=list, max_length=5)
    queries: list[ToolQuery] = Field(default_factory=list, max_length=4)


class Hypothesis(BaseModel):
    title: str = Field(max_length=200)
    service: str | None = Field(default=None, max_length=100)
    category: Category
    confidence: float = Field(ge=0, le=1)
    evidence_ids: list[str] = Field(default_factory=list, max_length=12)
    reasoning: str = Field(max_length=2000)
    next_checks: list[str] = Field(default_factory=list, max_length=5)

    @field_validator("confidence", mode="before")
    @classmethod
    def _clamp(cls, v: object) -> object:
        if isinstance(v, int | float):
            return min(1.0, max(0.0, float(v)))
        return v


class Hypotheses(BaseModel):
    hypotheses: list[Hypothesis] = Field(max_length=5)


class DroppedHypothesis(BaseModel):
    title: str
    reason: str


class InvestigationResult(BaseModel):
    status: Literal["succeeded", "degraded", "failed"]
    summary: str = ""
    hypotheses: list[Hypothesis] = []
    dropped: list[DroppedHypothesis] = []
    tool_evidence_ids: list[str] = []
    usage: dict[str, int] = {}
    error: str | None = None
