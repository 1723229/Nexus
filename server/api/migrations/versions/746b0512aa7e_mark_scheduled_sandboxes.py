"""Count existing scheduled conversations against the automation ceiling."""

from alembic import op

revision = "746b0512aa7e"
down_revision = "59ebad340c21"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        DO $$ BEGIN
            IF to_regclass('schedule_execution') IS NOT NULL THEN
                UPDATE conversation SET injected = injected || '{"scheduled": true}'::jsonb
                WHERE EXISTS (
                    SELECT 1 FROM schedule_execution WHERE conversation_id = conversation.id
                );
            END IF;
        END $$
    """)


def downgrade() -> None:
    op.execute("UPDATE conversation SET injected = injected - 'scheduled' WHERE injected ? 'scheduled'")
