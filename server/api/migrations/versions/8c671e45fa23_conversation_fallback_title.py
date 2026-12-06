"""Persist a readable first-message title as a fallback for conversations."""

import sqlalchemy as sa
from alembic import op

revision = "8c671e45fa23"
down_revision = "a1bd708f3c91"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("conversation", sa.Column("fallback_title", sa.String(length=200), nullable=True))


def downgrade() -> None:
    op.drop_column("conversation", "fallback_title")
