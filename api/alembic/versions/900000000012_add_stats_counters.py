"""Add stats_counters table for aggregate lookup counters.

Revision ID: 900000000012
Revises: 900000000011
Create Date: 2026-12-08 02:42:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "900000000012"
down_revision = "900000000011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "stats_counters",
        sa.Column("key", sa.String(length=64), primary_key=True),
        sa.Column("value", sa.BigInteger(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_table("stats_counters")
