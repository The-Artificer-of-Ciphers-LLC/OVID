"""Add federation_outbox table for federated node mode (ADR-0004).

Revision ID: 900000000016
Revises: 900000000015
Create Date: 2026-12-13 02:00:00.000000
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "900000000016"
down_revision = "900000000015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "federation_outbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("disc_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("source_node_id", sa.String(length=80), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column(
            "status", sa.String(length=20), nullable=False, server_default="pending"
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("upstream_status_code", sa.SmallInteger(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["disc_id"], ["discs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_federation_outbox_disc_id", "federation_outbox", ["disc_id"]
    )
    op.create_index(
        "ix_federation_outbox_fingerprint", "federation_outbox", ["fingerprint"]
    )
    op.create_index(
        "ix_federation_outbox_status", "federation_outbox", ["status"]
    )


def downgrade() -> None:
    op.drop_index("ix_federation_outbox_status", table_name="federation_outbox")
    op.drop_index(
        "ix_federation_outbox_fingerprint", table_name="federation_outbox"
    )
    op.drop_index("ix_federation_outbox_disc_id", table_name="federation_outbox")
    op.drop_table("federation_outbox")
