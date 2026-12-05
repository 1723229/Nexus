"""Track the gateway traffic lease for each sandbox instance."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2461ccf3b017"
down_revision: str | Sequence[str] | None = "5e0a1c7b9d42"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sandbox_instance", sa.Column("gateway_lease_until", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("sandbox_instance", "gateway_lease_until")
