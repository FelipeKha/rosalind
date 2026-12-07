"""Add the rendered-plan version to mail environments.

Revision ID: 0007_mail_config_version
Revises: 0006_mail_routing
Create Date: 2026-12-07

The reconciler re-applies the Stalwart plan to environments whose
``config_version`` is below the control plane's current version. Existing rows
default to ``0`` so the SMTP-edge rollout upgrades them automatically.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_mail_config_version"
down_revision: str | None = "0006_mail_routing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "control"


def upgrade() -> None:
    op.add_column(
        "mail_environments",
        sa.Column(
            "config_version",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_column("mail_environments", "config_version", schema=SCHEMA)
