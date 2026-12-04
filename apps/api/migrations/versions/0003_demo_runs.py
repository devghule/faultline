"""Public demo fault runs (ADR 0011).

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "demo_runs",
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("fault", sa.String(40), nullable=False),
        sa.Column("visitor", sa.String(64), nullable=False),
        sa.Column("handle", sa.String(100)),
        sa.Column(
            "started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stopped_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_demo_runs_visitor", "demo_runs", ["visitor"])


def downgrade() -> None:
    op.drop_table("demo_runs")
