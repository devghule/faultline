"""Faultline data model (ADR 0007)."""

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

EMBEDDING_DIM = 768


class Base(DeclarativeBase):
    pass


class IncidentStatus(StrEnum):
    OPEN = "open"
    INVESTIGATING = "investigating"
    RESOLVED = "resolved"


class AlertStatus(StrEnum):
    FIRING = "firing"
    RESOLVED = "resolved"


class EventKind(StrEnum):
    ALERT_FIRING = "alert_firing"
    ALERT_RESOLVED = "alert_resolved"
    DEPLOY = "deploy"
    METRIC_CHANGE = "metric_change"
    STATUS_CHANGE = "status_change"


class EvidenceKind(StrEnum):
    METRIC_WINDOW = "metric_window"
    TRACE_SAMPLE = "trace_sample"
    LOG_SAMPLE = "log_sample"
    DEPLOY = "deploy"


def _ts() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[str] = mapped_column(String(20), default=IncidentStatus.OPEN, index=True)
    severity: Mapped[str] = mapped_column(String(20), default="warning")
    services: Mapped[list[str]] = mapped_column(ARRAY(String(100)), default=list)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_by: Mapped[str | None] = mapped_column(String(100))
    # Evidence sources (prometheus, tempo, loki, grafana) that failed in the latest collection.
    evidence_failures: Mapped[list[str]] = mapped_column(
        ARRAY(String(30)), default=list, server_default="{}"
    )
    # Filled in M3 for similar-incident search.
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_DIM))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    alerts: Mapped[list["Alert"]] = relationship(back_populates="incident")

    __table_args__ = (
        Index("incidents_opened_id_idx", "opened_at", "id"),
        Index("incidents_services_gin", "services", postgresql_using="gin"),
        Index(
            "incidents_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )


class Alert(Base):
    __tablename__ = "alerts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    fingerprint: Mapped[str] = mapped_column(String(64))
    alertname: Mapped[str] = mapped_column(String(200), index=True)
    status: Mapped[str] = mapped_column(String(20))
    severity: Mapped[str] = mapped_column(String(20), default="warning")
    service: Mapped[str | None] = mapped_column(String(100), index=True)
    labels: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    annotations: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = _ts()
    last_seen_at: Mapped[datetime] = _ts()
    incident_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("incidents.id", ondelete="SET NULL"), index=True
    )

    incident: Mapped[Incident | None] = relationship(back_populates="alerts")

    # One row per alert instance: Alertmanager re-sends the same (fingerprint, startsAt).
    __table_args__ = (UniqueConstraint("fingerprint", "starts_at", name="alerts_instance_uq"),)


class IncidentEvent(Base):
    __tablename__ = "incident_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("incidents.id", ondelete="CASCADE"))
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(String(30))
    service: Mapped[str | None] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(300))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # Stable key so re-running a job never duplicates an event.
    dedupe_key: Mapped[str] = mapped_column(String(300))

    __table_args__ = (
        UniqueConstraint("incident_id", "dedupe_key", name="incident_events_dedupe_uq"),
        Index("incident_events_incident_at_idx", "incident_id", "at"),
    )


class Evidence(Base):
    __tablename__ = "evidence"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(30))
    service: Mapped[str | None] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(20))  # prometheus | tempo | loki | grafana
    query: Mapped[str] = mapped_column(Text)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Untrusted telemetry, stored verbatim (CLAUDE.md): never treat as instructions.
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    link: Mapped[str | None] = mapped_column(Text)
    captured_at: Mapped[datetime] = _ts()
    dedupe_key: Mapped[str] = mapped_column(String(300))

    __table_args__ = (UniqueConstraint("incident_id", "dedupe_key", name="evidence_dedupe_uq"),)


class InvestigationStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    DEGRADED = "degraded"
    FAILED = "failed"


class Investigation(Base):
    """One run of the AI investigator over an incident (ADR 0008)."""

    __tablename__ = "investigations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), default=InvestigationStatus.QUEUED)
    trigger: Mapped[str] = mapped_column(String(20))  # opened | grew | manual
    requested_by: Mapped[str | None] = mapped_column(String(100))
    summary: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    usage: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # Per-call provider/model/tokens/latency; no prompt or output text.
    calls: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()

    hypotheses: Mapped[list["HypothesisRow"]] = relationship(
        back_populates="investigation", order_by="HypothesisRow.rank"
    )


class HypothesisRow(Base):
    __tablename__ = "hypotheses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    investigation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigations.id", ondelete="CASCADE"), index=True
    )
    rank: Mapped[int] = mapped_column(SmallInteger)
    title: Mapped[str] = mapped_column(String(200))
    service: Mapped[str | None] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(40))
    confidence: Mapped[float] = mapped_column(Float)
    evidence_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(UUID(as_uuid=True)))
    reasoning: Mapped[str] = mapped_column(Text)
    next_checks: Mapped[list[str]] = mapped_column(JSONB, default=list)

    investigation: Mapped[Investigation] = relationship(back_populates="hypotheses")

    __table_args__ = (UniqueConstraint("investigation_id", "rank", name="hypotheses_rank_uq"),)


class HypothesisFeedback(Base):
    __tablename__ = "hypothesis_feedback"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    hypothesis_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("hypotheses.id", ondelete="CASCADE"), index=True
    )
    user_login: Mapped[str] = mapped_column(String(100))
    vote: Mapped[int] = mapped_column(SmallInteger)
    created_at: Mapped[datetime] = _ts()

    __table_args__ = (
        UniqueConstraint("hypothesis_id", "user_login", name="hypothesis_feedback_user_uq"),
        CheckConstraint("vote IN (-1, 1)", name="hypothesis_feedback_vote_ck"),
    )


class LlmDailyUsage(Base):
    __tablename__ = "llm_daily_usage"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    tokens: Mapped[int] = mapped_column(Integer, default=0)


class LlmCacheEntry(Base):
    __tablename__ = "llm_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    response: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _ts()


class DemoRun(Base):
    """A public "break it" fault (ADR 0011). Ground truth: never read by the investigator."""

    __tablename__ = "demo_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    fault: Mapped[str] = mapped_column(String(40))
    # Salted SHA-256 of the client IP; the IP itself is never stored.
    visitor: Mapped[str] = mapped_column(String(64), index=True)
    handle: Mapped[str | None] = mapped_column(String(100))
    started_at: Mapped[datetime] = _ts()
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    stopped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
