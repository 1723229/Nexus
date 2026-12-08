"""Use project membership as the only project access policy."""

import sqlalchemy as sa
from alembic import op

revision = "e7af1bd3c926"
down_revision = "746b0512aa7e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Choose an existing active member if the former creator no longer manages
    # the project. Prefer a maintainer and never re-admit a departed account.
    op.execute("""
        WITH preferred AS (
            SELECT DISTINCT ON (m.project_id) m.project_id, m.user_id
            FROM project_member AS m
            JOIN project AS p ON p.id = m.project_id
            JOIN user_account AS u ON u.id = m.user_id
            WHERE NOT p.is_deleted AND NOT u.is_deleted
            ORDER BY m.project_id, (m.role = 'maintainer') DESC,
                     (m.user_id = p.created_by) DESC, m.created_at, m.user_id
        )
        UPDATE project AS p SET created_by = preferred.user_id
        FROM preferred
        WHERE p.id = preferred.project_id AND p.created_by <> preferred.user_id
    """)
    op.execute("""
        UPDATE project_member AS m SET role = 'maintainer'
        FROM project AS p JOIN user_account AS u ON p.created_by = u.id
        WHERE m.project_id = p.id AND m.user_id = p.created_by
          AND NOT p.is_deleted AND NOT u.is_deleted AND m.role <> 'maintainer'
    """)
    op.execute("""
        UPDATE conversation AS c SET project_id = NULL
        WHERE c.project_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM project_member AS m JOIN project AS p ON p.id = m.project_id
            WHERE m.project_id = c.project_id AND m.user_id = c.owner_id AND NOT p.is_deleted
        )
    """)
    op.create_index("ix_project_member_user_project", "project_member", ["user_id", "project_id"])
    op.drop_table("project_join_request")
    op.drop_column("project", "visibility")


def downgrade() -> None:
    """Restore the old schema with private projects and an empty request queue."""
    op.add_column("project", sa.Column("visibility", sa.String(20), server_default="private", nullable=False))
    op.alter_column("project", "visibility", server_default=None)
    op.create_check_constraint(op.f("ck_project_visibility"), "project", "visibility IN ('private', 'listed')")
    op.drop_index("ix_project_member_user_project", table_name="project_member")
    op.create_table(
        "project_join_request",
        sa.Column("id", sa.Integer(), autoincrement=True, primary_key=True),
        sa.Column("project_id", sa.Integer(), sa.ForeignKey("project.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("user_account.id", ondelete="CASCADE"), nullable=False),
        sa.Column("message", sa.Text()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("decided_by", sa.Integer(), sa.ForeignKey("user_account.id")),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'cancelled')", name=op.f("ck_project_join_request_status")
        ),
    )
    op.create_index(op.f("ix_project_join_request_project_id"), "project_join_request", ["project_id"])
    op.create_index(op.f("ix_project_join_request_user_id"), "project_join_request", ["user_id"])
    op.create_index(
        "uq_project_join_request_pending",
        "project_join_request",
        ["project_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
