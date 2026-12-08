"""Store the effort settings advertised by the verified model route."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "f2b9a7d4136c"
down_revision = "6d2a9c4e7b15"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("model_route", sa.Column("tested_effort", postgresql.JSONB(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("model_route", "tested_effort")
