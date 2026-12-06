"""Add skill discovery metadata and versioned account discovery evidence."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "9b7f341dce62"
down_revision = "a1bd708f3c90"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("skill_version", sa.Column("category", sa.String(80)))
    op.add_column("skill_version", sa.Column("triggers", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")))
    op.alter_column("skill_version", "triggers", server_default=None)
    op.add_column("mcp_authorization", sa.Column("discovery", JSONB()))
    op.add_column("mcp_authorization", sa.Column("grant_revision", sa.Integer(), nullable=False, server_default="0"))
    op.alter_column("mcp_authorization", "grant_revision", server_default=None)


def downgrade() -> None:
    op.drop_column("mcp_authorization", "grant_revision")
    op.drop_column("mcp_authorization", "discovery")
    op.drop_column("skill_version", "triggers")
    op.drop_column("skill_version", "category")
