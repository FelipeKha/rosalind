"""Add dispatch scheduling, lease and terminal fields to the indexing outbox.

Revision ID: 0002_outbox_leases
Revises: 0001_indexing_schema
Create Date: 2026-12-10

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_outbox_leases"
down_revision: str | None = "0001_indexing_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "indexing"


def upgrade() -> None:
    op.add_column(
        "outbox_events",
        sa.Column(
            "next_attempt_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        schema=SCHEMA,
    )
    op.add_column(
        "outbox_events",
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "outbox_events",
        sa.Column("locked_by", sa.Text(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "outbox_events",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "outbox_events",
        sa.Column("terminal_at", sa.DateTime(timezone=True), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "outbox_events",
        sa.Column("last_error_code", sa.Text(), nullable=True),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_indexing_outbox_dispatchable",
        "outbox_events",
        ["next_attempt_at"],
        schema=SCHEMA,
        postgresql_where=sa.text("published_at IS NULL AND terminal_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index(
        "ix_indexing_outbox_dispatchable",
        table_name="outbox_events",
        schema=SCHEMA,
    )
    op.drop_column("outbox_events", "last_error_code", schema=SCHEMA)
    op.drop_column("outbox_events", "terminal_at", schema=SCHEMA)
    op.drop_column("outbox_events", "lease_expires_at", schema=SCHEMA)
    op.drop_column("outbox_events", "locked_by", schema=SCHEMA)
    op.drop_column("outbox_events", "locked_at", schema=SCHEMA)
    op.drop_column("outbox_events", "next_attempt_at", schema=SCHEMA)
