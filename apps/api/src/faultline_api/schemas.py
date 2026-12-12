"""API response models: the contract the web UI is built against."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class _Orm(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class IncidentSummary(_Orm):
    id: uuid.UUID
    title: str
    status: str
    severity: str
    services: list[str]
    opened_at: datetime
    last_activity_at: datetime
    resolved_at: datetime | None
    alert_count: int = 0
    firing_count: int = 0


class IncidentPage(BaseModel):
    items: list[IncidentSummary]
    next_cursor: str | None


class AlertOut(_Orm):
    id: uuid.UUID
    alertname: str
    status: str
    severity: str
    service: str | None
    starts_at: datetime
    ends_at: datetime | None
    labels: dict[str, Any]
    annotations: dict[str, Any]


class IncidentDetail(IncidentSummary):
    resolved_by: str | None
    # Sources that failed in the latest evidence collection: the evidence list is incomplete.
    evidence_failures: list[str] = []
    alerts: list[AlertOut]


class TimelineEvent(_Orm):
    id: uuid.UUID
    at: datetime
    kind: str
    service: str | None
    title: str
    detail: dict[str, Any]


class EvidenceOut(_Orm):
    id: uuid.UUID
    kind: str
    service: str | None
    title: str
    source: str
    query: str
    window_start: datetime
    window_end: datetime
    captured_at: datetime
    link: str | None
    data: dict[str, Any]


class GraphNode(BaseModel):
    id: str
    involved: bool
    firing: int


class GraphEdge(BaseModel):
    source: str
    target: str


class ServiceGraphOut(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class HypothesisOut(_Orm):
    id: uuid.UUID
    rank: int
    title: str
    service: str | None
    category: str
    confidence: float
    evidence_ids: list[uuid.UUID]
    reasoning: str
    next_checks: list[str]
    votes_up: int = 0
    votes_down: int = 0
    my_vote: int | None = None


class InvestigationOut(_Orm):
    id: uuid.UUID
    incident_id: uuid.UUID
    status: str
    trigger: str
    requested_by: str | None
    summary: str | None
    error: str | None
    usage: dict[str, Any]
    calls: list[dict[str, Any]]
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    hypotheses: list[HypothesisOut] = []


class InvestigationBrief(_Orm):
    id: uuid.UUID
    status: str
    trigger: str
    created_at: datetime
    finished_at: datetime | None


class SimilarIncidentOut(BaseModel):
    id: uuid.UUID
    title: str
    services: list[str]
    similarity: float
    root_cause: str | None


class LlmStatus(BaseModel):
    mode: str
    providers: list[str]
    tokens_today: int
    max_daily_tokens: int
    auto_investigate: bool
