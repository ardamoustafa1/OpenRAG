"""Enable PostgreSQL Native Row-Level Security (RLS) policies for multi-tenancy.

Revision ID: 003_postgresql_rls
Revises: 002_graph_rag_tables
Create Date: 2026-08-04 12:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "003_postgresql_rls"
down_revision = "002_graph_rag_tables"
branch_labels = None
depends_on = None

# NOTE: these must match the ACTUAL table names created in 001_initial_schema.
# They previously read ["documents", "chunks", "chat_sessions", "chat_messages"];
# three of those tables have never existed, so this migration aborted on the
# first ALTER and no RLS policy was ever installed anywhere.
TABLES = ["documents", "document_chunks", "conversations", "messages"]


def upgrade() -> None:
    for table in TABLES:
        # Enable RLS on target table
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        # FORCE is required in addition to ENABLE: without it the policy is
        # skipped entirely for the table OWNER, which is typically the very
        # role the application connects as — making RLS a no-op in practice.
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        # Drop existing policy if any
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_policy ON {table};")
        # Fail-CLOSED tenant isolation: when app.current_tenant_id is unset or
        # empty, NULLIF(...)::uuid is NULL, the comparison evaluates to NULL,
        # and the row is filtered out. The policy deliberately has NO
        # "tenant is unset -> allow everything" escape hatch: any code path
        # that forgets to set the tenant context must see zero rows, not the
        # whole table. Consistent with 002's graph tables.
        op.execute(
            f"""
            CREATE POLICY tenant_isolation_policy ON {table}
            USING (
                tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            );
            """
        )


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation_policy ON {table};")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")
