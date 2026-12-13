"""Add episode mapping columns to disc_titles.

Revision ID: 900000000014
Revises: 900000000013
Create Date: 2026-12-13 01:15:00.000000
"""

from alembic import op
import sqlalchemy as sa

revision = "900000000014"
down_revision = "900000000013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("disc_titles", sa.Column("season_number", sa.SmallInteger(), nullable=True))
    op.add_column("disc_titles", sa.Column("episode_number", sa.SmallInteger(), nullable=True))
    op.add_column("disc_titles", sa.Column("episode_end_number", sa.SmallInteger(), nullable=True))
    op.add_column("disc_titles", sa.Column("episode_name", sa.String(length=200), nullable=True))
    op.add_column("disc_titles", sa.Column("tmdb_episode_id", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("disc_titles", "tmdb_episode_id")
    op.drop_column("disc_titles", "episode_name")
    op.drop_column("disc_titles", "episode_end_number")
    op.drop_column("disc_titles", "episode_number")
    op.drop_column("disc_titles", "season_number")
