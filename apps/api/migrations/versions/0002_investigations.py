"""Investigations, hypotheses, feedback, LLM usage and cache (ADR 0008).

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "investigations",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "incident_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("incidents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("trigger", sa.String(20), nullable=False),
        sa.Column("requested_by", sa.String(100)),
        sa.Column("summary", sa.Text()),
        sa.Column("error", sa.Text()),
        sa.Column("usage", pg.JSONB(), nullable=False),
        sa.Column("calls", pg.JSONB(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_investigations_incident_id", "investigations", ["incident_id"])
    op.create_table(
        "hypotheses",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "investigation_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("investigations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rank", sa.SmallInteger(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("service", sa.String(100)),
        sa.Column("category", sa.String(40), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("evidence_ids", pg.ARRAY(pg.UUID(as_uuid=True)), nullable=False),
        sa.Column("reasoning", sa.Text(), nullable=False),
        sa.Column("next_checks", pg.JSONB(), nullable=False),
        sa.UniqueConstraint("investigation_id", "rank", name="hypotheses_rank_uq"),
    )
    op.create_index("ix_hypotheses_investigation_id", "hypotheses", ["investigation_id"])
    op.create_table(
        "hypothesis_feedback",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "hypothesis_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("hypotheses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("user_login", sa.String(100), nullable=False),
        sa.Column("vote", sa.SmallInteger(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.UniqueConstraint("hypothesis_id", "user_login", name="hypothesis_feedback_user_uq"),
        sa.CheckConstraint("vote IN (-1, 1)", name="hypothesis_feedback_vote_ck"),
    )
    op.create_index(
        "ix_hypothesis_feedback_hypothesis_id", "hypothesis_feedback", ["hypothesis_id"]
    )
    op.create_table(
        "llm_daily_usage",
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("tokens", sa.Integer(), nullable=False),
    )
    op.create_table(
        "llm_cache",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("response", pg.JSONB(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    # Similar-incident search: cosine distance over 768-dim embeddings.
    op.create_index(
        "incidents_embedding_hnsw",
        "incidents",
        ["embedding"],
        postgresql_using="hnsw",
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_index("incidents_embedding_hnsw", table_name="incidents")
    op.drop_table("llm_cache")
    op.drop_table("llm_daily_usage")
    op.drop_table("hypothesis_feedback")
    op.drop_table("hypotheses")
    op.drop_table("investigations")
