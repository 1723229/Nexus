"""A log of what happened to the sandboxes and to the rules they run under, for an administrator to read."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "6d2a9c4e7b15"
down_revision = "4b8e2f6a1c93"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "sandbox_event",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("actor_type", sa.String(length=10), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=True),
        sa.Column("conversation_id", sa.String(length=64), nullable=True),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("actor_type IN ('system', 'admin', 'user')", name=op.f("ck_sandbox_event_actor_type")),
        sa.ForeignKeyConstraint(
            ["actor_id"], ["user_account.id"], name=op.f("fk_sandbox_event_actor_id_user_account"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sandbox_event")),
    )
    op.create_index("ix_sandbox_event_created_at", "sandbox_event", ["created_at"])
    op.create_index("ix_sandbox_event_conversation_id", "sandbox_event", ["conversation_id"])


def downgrade() -> None:
    op.drop_index("ix_sandbox_event_conversation_id", table_name="sandbox_event")
    op.drop_index("ix_sandbox_event_created_at", table_name="sandbox_event")
    op.drop_table("sandbox_event")
