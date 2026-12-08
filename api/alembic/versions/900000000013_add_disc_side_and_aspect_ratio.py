"""Add disc_side and aspect_ratio columns to discs.

Revision ID: 900000000013
Revises: 900000000012
Create Date: 2026-12-08 04:00:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "900000000013"
down_revision = "900000000012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("discs", sa.Column("disc_side", sa.SmallInteger(), nullable=True))
    op.add_column("discs", sa.Column("aspect_ratio", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("discs", "aspect_ratio")
    op.drop_column("discs", "disc_side")
