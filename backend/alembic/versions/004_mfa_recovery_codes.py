"""Add single-use MFA recovery codes to users.

Stores only SHA-256 hashes of the codes, as a JSONB list of
``{"hash": "<sha256>", "used_at": <iso8601 or null>}``. The plaintext codes
are shown to the user exactly once, at MFA setup time.

Revision ID: 004_mfa_recovery_codes
Revises: 003_postgresql_rls
Create Date: 2026-08-19 12:00:00.000000

"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "004_mfa_recovery_codes"
down_revision = "003_postgresql_rls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "mfa_recovery_codes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "mfa_recovery_codes")
