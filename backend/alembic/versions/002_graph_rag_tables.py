"""GraphRAG tables: entities and mentions

Revision ID: 002_graph_rag_tables
Revises: 001_initial_schema
Create Date: 2026-07-13 12:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "002_graph_rag_tables"
down_revision = "001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "graph_entities",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "collection_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_collections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(512), nullable=False),
        sa.Column("name_normalized", sa.String(512), nullable=False),
        sa.Column(
            "entity_type", sa.String(64), nullable=False, server_default="concept"
        ),
        sa.Column("mention_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.UniqueConstraint(
            "collection_id",
            "name_normalized",
            name="uq_graph_entities_collection_name",
        ),
    )
    op.create_index(
        "ix_graph_entities_tenant_id", "graph_entities", ["tenant_id"]
    )
    op.create_index(
        "ix_graph_entities_collection_id", "graph_entities", ["collection_id"]
    )
    op.create_index(
        "ix_graph_entities_name_normalized", "graph_entities", ["name_normalized"]
    )

    op.create_table(
        "graph_mentions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("uuid_generate_v4()"),
        ),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "collection_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_collections.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "entity_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("graph_entities.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("qdrant_point_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )
    op.create_index("ix_graph_mentions_tenant_id", "graph_mentions", ["tenant_id"])
    op.create_index(
        "ix_graph_mentions_collection_id", "graph_mentions", ["collection_id"]
    )
    op.create_index("ix_graph_mentions_entity_id", "graph_mentions", ["entity_id"])
    op.create_index(
        "ix_graph_mentions_document_id", "graph_mentions", ["document_id"]
    )
    op.create_index(
        "ix_graph_mentions_qdrant_point_id", "graph_mentions", ["qdrant_point_id"]
    )
    op.create_index(
        "ix_graph_mentions_entity_point",
        "graph_mentions",
        ["entity_id", "qdrant_point_id"],
    )

    # Tenant isolation (Row-Level Security), consistent with the core tables.
    # FORCE is required in addition to ENABLE: without it the policy is
    # bypassed entirely for the table's OWNER, which is exactly the role most
    # deployments connect the application with.
    for table in ["graph_entities", "graph_mentions"]:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (
                tenant_id = NULLIF(current_setting('app.current_tenant_id', true), '')::uuid
            )
        """)


def downgrade() -> None:
    for table in ["graph_entities", "graph_mentions"]:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    op.drop_table("graph_mentions")
    op.drop_table("graph_entities")
