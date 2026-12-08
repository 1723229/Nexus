"""Let a conversation be recorded as stuck, which the engine reports and the table used to fold into error."""

from alembic import op

revision = "3f6c1d8a2b47"
down_revision = "8c671e45fa23"
branch_labels = None
depends_on = None

# The metadata convention is ``ck_%(table_name)s_%(constraint_name)s``, so a bare name would come out
# with the table prefix twice; ``op.f`` marks this as the whole name, as the constraint was first created.
NAME = "ck_conversation_execution_status"
BEFORE = "execution_status IN ('idle', 'running', 'waiting_for_confirmation', 'paused', 'finished', 'error')"
AFTER = "execution_status IN ('idle', 'running', 'waiting_for_confirmation', 'paused', 'finished', 'error', 'stuck')"


def upgrade() -> None:
    op.drop_constraint(op.f(NAME), "conversation", type_="check")
    op.create_check_constraint(op.f(NAME), "conversation", AFTER)


def downgrade() -> None:
    op.execute("UPDATE conversation SET execution_status = 'error' WHERE execution_status = 'stuck'")
    op.drop_constraint(op.f(NAME), "conversation", type_="check")
    op.create_check_constraint(op.f(NAME), "conversation", BEFORE)
