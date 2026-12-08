"""Store capacity planning settings and identify audited sandbox incarnations."""

import sqlalchemy as sa
from alembic import op

revision = "59ebad340c21"
down_revision = "f2b9a7d4136c"
branch_labels = None
depends_on = None

OLD_OVERRIDES = "scope = 'platform' OR (max_live IS NULL AND idle_minutes IS NULL AND retain_days IS NULL)"
NEW_OVERRIDES = (
    "scope = 'platform' OR (max_live IS NULL AND idle_minutes IS NULL AND retain_days IS NULL "
    "AND planning_memory_mib IS NULL AND reserve_percent IS NULL)"
)


def upgrade() -> None:
    op.add_column("sandbox_quota", sa.Column("planning_memory_mib", sa.Integer(), nullable=True))
    op.add_column("sandbox_quota", sa.Column("reserve_percent", sa.Integer(), nullable=True))
    op.create_check_constraint(op.f("ck_sandbox_quota_planning_memory"), "sandbox_quota", "planning_memory_mib > 0")
    op.create_check_constraint(op.f("ck_sandbox_quota_reserve_percent"), "sandbox_quota", "reserve_percent BETWEEN 0 AND 99")
    op.drop_constraint(op.f("ck_sandbox_quota_user_overrides"), "sandbox_quota", type_="check")
    op.create_check_constraint(op.f("ck_sandbox_quota_user_overrides"), "sandbox_quota", NEW_OVERRIDES)
    op.execute("UPDATE sandbox_quota SET planning_memory_mib = 768, reserve_percent = 20 WHERE scope = 'platform'")
    op.add_column("sandbox_event", sa.Column("instance_id", sa.Integer(), nullable=True))
    for name in ("memory_mib", "cpu_millicores", "pids_limit"):
        op.add_column("sandbox_instance", sa.Column(name, sa.Integer(), nullable=True))


def downgrade() -> None:
    for name in ("pids_limit", "cpu_millicores", "memory_mib"):
        op.drop_column("sandbox_instance", name)
    op.drop_column("sandbox_event", "instance_id")
    op.drop_constraint(op.f("ck_sandbox_quota_user_overrides"), "sandbox_quota", type_="check")
    op.create_check_constraint(op.f("ck_sandbox_quota_user_overrides"), "sandbox_quota", OLD_OVERRIDES)
    op.drop_column("sandbox_quota", "reserve_percent")
    op.drop_column("sandbox_quota", "planning_memory_mib")
