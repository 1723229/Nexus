"""Move the sandbox limits from the environment into a table an administrator can change.

The platform row is written here, from the environment the migration runs under, so a deployment that had set
SANDBOX_MAX_LIVE and the others keeps its numbers; one that had not gets the defaults the settings had.
"""

import os

import sqlalchemy as sa
from alembic import op

revision = "4b8e2f6a1c93"
down_revision = "2dc924681f9b"
branch_labels = None
depends_on = None

DEFAULTS = {
    "max_live": ("SANDBOX_MAX_LIVE", 8),
    "max_per_user": ("SANDBOX_MAX_PER_USER", 5),
    "idle_minutes": ("SANDBOX_IDLE_MINUTES", 10),
    "retain_days": ("SANDBOX_RETAIN_DAYS", 7),
}
CEILINGS = {
    "memory_mib": "SANDBOX_HOST_MAX_MEMORY_MIB",
    "cpu_millicores": "SANDBOX_HOST_MAX_CPU_MILLICORES",
}


def _from_environment(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw else default


def upgrade() -> None:
    op.create_table(
        "sandbox_quota",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("scope", sa.String(length=10), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("max_per_user", sa.Integer(), nullable=True),
        sa.Column("memory_mib", sa.Integer(), nullable=True),
        sa.Column("cpu_millicores", sa.Integer(), nullable=True),
        sa.Column("pids_limit", sa.Integer(), nullable=True),
        sa.Column("max_live", sa.Integer(), nullable=True),
        sa.Column("idle_minutes", sa.Integer(), nullable=True),
        sa.Column("retain_days", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("scope IN ('platform', 'user')", name=op.f("ck_sandbox_quota_scope")),
        sa.CheckConstraint(
            "(scope = 'platform' AND user_id IS NULL) OR (scope = 'user' AND user_id IS NOT NULL)",
            name=op.f("ck_sandbox_quota_scope_owner"),
        ),
        sa.CheckConstraint(
            "scope = 'platform' OR (max_live IS NULL AND idle_minutes IS NULL AND retain_days IS NULL)",
            name=op.f("ck_sandbox_quota_user_overrides"),
        ),
        sa.CheckConstraint("max_per_user IS NULL OR max_per_user >= 0", name=op.f("ck_sandbox_quota_max_per_user")),
        sa.CheckConstraint("memory_mib IS NULL OR memory_mib > 0", name=op.f("ck_sandbox_quota_memory")),
        sa.CheckConstraint("cpu_millicores IS NULL OR cpu_millicores > 0", name=op.f("ck_sandbox_quota_cpu")),
        sa.CheckConstraint("pids_limit IS NULL OR pids_limit > 0", name=op.f("ck_sandbox_quota_pids")),
        sa.CheckConstraint("max_live IS NULL OR max_live >= 0", name=op.f("ck_sandbox_quota_max_live")),
        sa.CheckConstraint("idle_minutes IS NULL OR idle_minutes > 0", name=op.f("ck_sandbox_quota_idle")),
        sa.CheckConstraint("retain_days IS NULL OR retain_days > 0", name=op.f("ck_sandbox_quota_retain")),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user_account.id"], name=op.f("fk_sandbox_quota_user_id_user_account"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["user_account.id"], name=op.f("fk_sandbox_quota_updated_by_user_account"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sandbox_quota")),
    )
    op.create_index(
        "uq_sandbox_quota_platform", "sandbox_quota", ["scope"], unique=True, postgresql_where=sa.text("scope = 'platform'")
    )
    op.create_index(
        "uq_sandbox_quota_user", "sandbox_quota", ["user_id"], unique=True, postgresql_where=sa.text("scope = 'user'")
    )

    values: dict[str, int | None] = {column: _from_environment(*source) for column, source in DEFAULTS.items()}
    for column, name in CEILINGS.items():
        values[column] = _from_environment(name, 0) or None
    columns = ", ".join(values)
    placeholders = ", ".join(f":{column}" for column in values)
    op.get_bind().execute(
        sa.text(f"INSERT INTO sandbox_quota (scope, {columns}, created_at) VALUES ('platform', {placeholders}, now())"),
        values,
    )


def downgrade() -> None:
    op.drop_index("uq_sandbox_quota_user", table_name="sandbox_quota")
    op.drop_index("uq_sandbox_quota_platform", table_name="sandbox_quota")
    op.drop_table("sandbox_quota")
