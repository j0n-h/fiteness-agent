"""比較紀錄"""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    op.create_table(
        "comparisons",
        sa.Column("id", sa.String(16), primary_key=True),
        sa.Column("created_at", sa.Double(), nullable=False),
        sa.Column("queued_at", sa.Double(), nullable=False),
        sa.Column("started_at", sa.Double()),
        sa.Column("finished_at", sa.Double()),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("stage", sa.String(), nullable=False),
        sa.Column("error", sa.String()),
        sa.Column("request", sa.JSON(), nullable=False),
        sa.Column("ranges", sa.JSON(), nullable=False),
        sa.Column("timing", sa.JSON(), nullable=False),
        sa.Column("exercise", sa.String(60), nullable=False),
        sa.Column("sets", sa.String(60), nullable=False),
        sa.Column("load", sa.String(60), nullable=False),
        sa.Column("note", sa.String(), nullable=False),
    )
    op.create_index("ix_comparisons_status", "comparisons", ["status"])


def downgrade() -> None:
    op.drop_table("comparisons")
