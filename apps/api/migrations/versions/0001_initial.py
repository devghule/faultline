"""Initial schema: Procrastinate, incidents, alerts, incident_events, evidence.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from procrastinate.schema import SchemaManager
from sqlalchemy.dialects import postgresql as pg

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    # Procrastinate's own tables/functions (job queue on Faultline's Postgres, ADR 0002).
    # exec_driver_sql: no bind-param parsing of ":"; the driver still formats "%", so escape it.
    op.get_bind().exec_driver_sql(SchemaManager.get_schema().replace("%", "%%"))

    op.create_table(
        "incidents",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("services", pg.ARRAY(sa.String(100)), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True)),
        sa.Column("resolved_by", sa.String(100)),
        sa.Column("embedding", Vector(768)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('open','investigating','resolved')", name="incidents_status_ck"
        ),
    )
    op.create_index("ix_incidents_status", "incidents", ["status"])
    op.create_index("incidents_opened_id_idx", "incidents", ["opened_at", "id"])
    op.create_index("incidents_services_gin", "incidents", ["services"], postgresql_using="gin")

    op.create_table(
        "alerts",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("alertname", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("service", sa.String(100)),
        sa.Column("labels", pg.JSONB, nullable=False),
        sa.Column("annotations", pg.JSONB, nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True)),
        sa.Column(
            "received_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "incident_id", pg.UUID(as_uuid=True), sa.ForeignKey("incidents.id", ondelete="SET NULL")
        ),
        sa.UniqueConstraint("fingerprint", "starts_at", name="alerts_instance_uq"),
        sa.CheckConstraint("status IN ('firing','resolved')", name="alerts_status_ck"),
    )
    op.create_index("ix_alerts_alertname", "alerts", ["alertname"])
    op.create_index("ix_alerts_service", "alerts", ["service"])
    op.create_index("ix_alerts_incident_id", "alerts", ["incident_id"])

    op.create_table(
        "incident_events",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "incident_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("service", sa.String(100)),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("detail", pg.JSONB, nullable=False),
        sa.Column("dedupe_key", sa.String(300), nullable=False),
        sa.UniqueConstraint("incident_id", "dedupe_key", name="incident_events_dedupe_uq"),
    )
    op.create_index("incident_events_incident_at_idx", "incident_events", ["incident_id", "at"])

    op.create_table(
        "evidence",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "incident_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(30), nullable=False),
        sa.Column("service", sa.String(100)),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("source", sa.String(20), nullable=False),
        sa.Column("query", sa.Text, nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data", pg.JSONB, nullable=False),
        sa.Column("link", sa.Text),
        sa.Column(
            "captured_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("dedupe_key", sa.String(300), nullable=False),
        sa.UniqueConstraint("incident_id", "dedupe_key", name="evidence_dedupe_uq"),
    )
    op.create_index("ix_evidence_incident_id", "evidence", ["incident_id"])


def downgrade() -> None:
    op.drop_table("evidence")
    op.drop_table("incident_events")
    op.drop_table("alerts")
    op.drop_table("incidents")
