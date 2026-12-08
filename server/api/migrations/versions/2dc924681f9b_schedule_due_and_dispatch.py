"""Index schedule deadlines and persist a prompt while its dispatch is unconfirmed."""

import sqlalchemy as sa
from alembic import op

revision = "2dc924681f9b"
down_revision = "3f6c1d8a2b47"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # An unset deadline is calculated by the first poll using the original schedule's history.
    op.add_column("schedule_job", sa.Column("next_run_at", sa.DateTime(timezone=True)))
    op.create_index(
        "ix_schedule_job_due",
        "schedule_job",
        ["next_run_at", "id"],
        postgresql_where=sa.text("enabled AND NOT is_deleted AND trigger_type = 'cron'"),
    )
    op.add_column("schedule_execution", sa.Column("dispatch_prompt", sa.Text()))


def downgrade() -> None:
    op.drop_column("schedule_execution", "dispatch_prompt")
    op.drop_index("ix_schedule_job_due", table_name="schedule_job")
    op.drop_column("schedule_job", "next_run_at")
