"""Add disc_votes table for community dispute voting (ADR-0003).

Revision ID: 900000000015
Revises: 900000000014
Create Date: 2026-12-13 01:35:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "900000000015"
down_revision = "900000000014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "disc_votes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("disc_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("dispute_round", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("vote", sa.String(length=16), nullable=False),
        sa.Column("weight", sa.SmallInteger(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["disc_id"], ["discs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "disc_id",
            "user_id",
            "dispute_round",
            name="uq_disc_votes_disc_user_round",
        ),
    )
    op.create_index("ix_disc_votes_disc_id", "disc_votes", ["disc_id"])


def downgrade() -> None:
    op.drop_index("ix_disc_votes_disc_id", table_name="disc_votes")
    op.drop_table("disc_votes")
