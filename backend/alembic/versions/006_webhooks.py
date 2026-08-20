"""Add persistent storage for tenant-registered webhooks.

Webhook registration previously lived only in an in-memory dict
(`app.api.v1.webhooks.MOCK_WEBHOOKS`), which loses every registration on
restart and is explicitly refused in production. This gives it a real,
tenant-isolated table (same fail-closed RLS policy as the other tenant-scoped
tables — see 003_postgresql_rls) so the webhook system actually works in
production instead of just in dev.

Revision ID: 006_webhooks
Revises: 005_conversation_summary
Create Date: 2026-08-19 17:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "006_webhooks"
down_revision = "005_conversation_summary"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "webhooks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("url", sa.String(length=2048), nullable=False),
        sa.Column("events", postgresql.ARRAY(sa.String(length=100)), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("secret", sa.String(length=255), nullable=False),
    )
    op.create_index("ix_webhooks_tenant_id", "webhooks", ["tenant_id"])

    # Same fail-closed tenant isolation as documents/document_chunks/
    # conversations/messages (003_postgresql_rls) — webhook secrets are
    # sensitive enough to warrant the same guarantee.
    op.execute("ALTER TABLE webhooks ENABLE ROW LEVEL SECURITY;")
    op.execute("ALTER TABLE webhooks FORCE ROW LEVEL SECURITY;")
    op.execute(
        """
        CREATE POLICY tenant_isolation_policy ON webhooks
        USING (
            tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS tenant_isolation_policy ON webhooks;")
    op.drop_index("ix_webhooks_tenant_id", table_name="webhooks")
    op.drop_table("webhooks")
