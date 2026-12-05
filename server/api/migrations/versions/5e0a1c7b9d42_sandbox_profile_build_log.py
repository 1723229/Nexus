"""sandbox profile build log

Revision ID: 5e0a1c7b9d42
Revises: dbc2b6b00cca
Create Date: 2026-12-04 10:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5e0a1c7b9d42"
down_revision: str | Sequence[str] | None = "dbc2b6b00cca"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("sandbox_profile", sa.Column("build_started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("sandbox_profile", sa.Column("build_log", sa.Text(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("sandbox_profile", "build_log")
    op.drop_column("sandbox_profile", "build_started_at")
