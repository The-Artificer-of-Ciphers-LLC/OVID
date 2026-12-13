"""Add sync_tombstones table for Tier-2 cascading rejection tombstones.

Revision ID: 900000000017
Revises: 900000000016
Create Date: 2026-12-13 20:00:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "900000000017"
down_revision = "900000000016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sync_tombstones",
        sa.Column("fingerprint", sa.String(length=255), nullable=False),
        sa.Column("format", sa.String(length=20), nullable=False, server_default="dvd"),
        sa.Column("seq_num", sa.BigInteger(), nullable=False),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("fingerprint"),
    )
    op.create_index(
        "ix_sync_tombstones_seq_num", "sync_tombstones", ["seq_num"]
    )


def downgrade() -> None:
    op.drop_index("ix_sync_tombstones_seq_num", table_name="sync_tombstones")
    op.drop_table("sync_tombstones")
