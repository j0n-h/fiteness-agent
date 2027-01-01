"""外部 AI 的設定、加密後的金鑰與報告"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade() -> None:
    op.create_table("settings",
                    sa.Column("name", sa.String(40), primary_key=True),
                    sa.Column("value", sa.JSON(), nullable=False))
    op.create_table("secrets",
                    sa.Column("name", sa.String(40), primary_key=True),
                    sa.Column("token", sa.String(), nullable=False))
    op.create_table(
        "reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("comparison_id", sa.String(16), sa.ForeignKey("comparisons.id"), nullable=False),
        sa.Column("created_at", sa.Double(), nullable=False),
        sa.Column("model", sa.String(), nullable=False),
        sa.Column("basis", sa.String(16), nullable=False),
        sa.Column("content", sa.JSON(), nullable=False),
        sa.Column("usage", sa.JSON(), nullable=False),
    )
    op.create_index("ix_reports_comparison_id", "reports", ["comparison_id"])


def downgrade() -> None:
    for table in ("reports", "secrets", "settings"):
        op.drop_table(table)
