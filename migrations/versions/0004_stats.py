"""stats: время последнего визита пользователя и дневные счётчики событий

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-11
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("last_seen", sa.DateTime(), nullable=True))
    op.create_table(
        "stats_daily",
        sa.Column("day", sa.String(10), primary_key=True),
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("stats_daily")
    op.drop_column("users", "last_seen")
