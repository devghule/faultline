"""Sources that failed in the latest evidence collection (UI banner, investigator fact).

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Expand-only: a new column with a default, so old code keeps working during a rollout.
    op.add_column(
        "incidents",
        sa.Column(
            "evidence_failures",
            sa.ARRAY(sa.String(30)),
            server_default="{}",
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("incidents", "evidence_failures")
