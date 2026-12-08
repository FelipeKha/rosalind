"""Add SMTP routing projection and submission credentials.

Revision ID: 0006_mail_routing
Revises: 0005_principal_mail_address
Create Date: 2026-12-07

Postfix never reads the control-plane tables directly. It reads the
``mail_routing`` schema through a least-privilege role:

* ``mail_routing.domains`` / ``mail_domains`` — hosted relay domains.
* ``mail_routing.mailbox_routes`` — recipient -> private LMTP next hop.

Successful LMTP readiness is recorded by making the environment ``ready`` and
writing its ``lmtp_host``/``lmtp_port``; routes are never published before that.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_mail_routing"
down_revision: str | None = "0005_principal_mail_address"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "control"
ROUTING_SCHEMA = "mail_routing"

_MAILBOX_ROUTES = f"""
CREATE VIEW {ROUTING_SCHEMA}.mailbox_routes AS
SELECT
    lower(p.mail_address) AS address,
    p.account_id AS mailbox_id,
    m.environment_id AS instance_id,
    m.lmtp_host AS lmtp_host,
    m.lmtp_port AS lmtp_port,
    CASE m.status
        WHEN 'ready' THEN 'active'
        WHEN 'suspended' THEN 'suspended'
        ELSE m.status
    END AS status,
    EXTRACT(EPOCH FROM m.updated_at)::bigint AS route_version,
    m.updated_at AS updated_at
FROM {SCHEMA}.principals p
JOIN {SCHEMA}.mail_environments m ON m.account_id = p.account_id
WHERE p.mail_address IS NOT NULL
  AND m.status <> 'deleted'
"""


def upgrade() -> None:
    op.add_column(
        "mail_environments",
        sa.Column("lmtp_host", sa.Text(), nullable=True),
        schema=SCHEMA,
    )
    op.add_column(
        "mail_environments",
        sa.Column("lmtp_port", sa.Integer(), nullable=True),
        schema=SCHEMA,
    )

    op.create_table(
        "mail_relay_credentials",
        sa.Column("environment_id", sa.Uuid(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("password_verifier", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["environment_id"],
            [f"{SCHEMA}.mail_environments.environment_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("environment_id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_mail_relay_credentials_username",
        "mail_relay_credentials",
        ["username"],
        unique=True,
        schema=SCHEMA,
    )

    op.execute(f"CREATE SCHEMA IF NOT EXISTS {ROUTING_SCHEMA}")
    op.execute(
        f"""
        CREATE TABLE {ROUTING_SCHEMA}.domains (
            domain text PRIMARY KEY,
            status text NOT NULL DEFAULT 'active',
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        f"""
        CREATE VIEW {ROUTING_SCHEMA}.mail_domains AS
        SELECT domain, status FROM {ROUTING_SCHEMA}.domains
        """
    )
    op.execute(_MAILBOX_ROUTES)


def downgrade() -> None:
    op.execute(f"DROP VIEW IF EXISTS {ROUTING_SCHEMA}.mailbox_routes")
    op.execute(f"DROP VIEW IF EXISTS {ROUTING_SCHEMA}.mail_domains")
    op.execute(f"DROP TABLE IF EXISTS {ROUTING_SCHEMA}.domains")
    op.execute(f"DROP SCHEMA IF EXISTS {ROUTING_SCHEMA}")

    op.drop_index(
        "ix_mail_relay_credentials_username",
        table_name="mail_relay_credentials",
        schema=SCHEMA,
    )
    op.drop_table("mail_relay_credentials", schema=SCHEMA)

    op.drop_column("mail_environments", "lmtp_port", schema=SCHEMA)
    op.drop_column("mail_environments", "lmtp_host", schema=SCHEMA)
