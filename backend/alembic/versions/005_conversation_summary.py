"""Add a running summary column to conversations.

Backs the long-term conversation memory feature: once a conversation's raw
message history no longer fits the context-window budget, the messages that
age out are summarized once (LLM call) and folded into this column instead
of being silently dropped (see app.rag.conversation_memory).

Revision ID: 005_conversation_summary
Revises: 004_mfa_recovery_codes
Create Date: 2026-08-19 16:00:00.000000

"""

import sqlalchemy as sa

from alembic import op

revision = "005_conversation_summary"
down_revision = "004_mfa_recovery_codes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column("summary", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("conversations", "summary")
