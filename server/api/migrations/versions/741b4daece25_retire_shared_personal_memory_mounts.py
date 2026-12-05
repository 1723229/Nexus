"""Retire project sandboxes that could still mount the creator's personal memory."""

from collections.abc import Sequence

from alembic import op

revision: str = "741b4daece25"
down_revision: str | Sequence[str] | None = "2461ccf3b017"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Running containers keep their original mounts. Fence them from the gateway
    # and let the existing stopping-state reconciler remove them before a restore.
    op.execute(
        """
        WITH candidates AS (
            SELECT instance.id, conversation.id AS conversation_id,
                   instance.state = 'creating' AND instance.image_digest IS NULL AS unfinished
            FROM conversation
            JOIN sandbox_instance AS instance ON instance.conversation_id = conversation.id
            WHERE conversation.project_id IS NOT NULL
              AND (conversation.injected #>> '{sandbox,memory}') IS DISTINCT FROM 'false'
              AND instance.state IN ('running', 'creating')
            FOR UPDATE OF conversation, instance
        ), retired AS (
            UPDATE sandbox_instance AS instance
            SET state = 'stopping', key_generation = instance.key_generation + 1
            FROM candidates
            WHERE instance.id = candidates.id
            RETURNING candidates.conversation_id, candidates.unfinished
        )
        UPDATE conversation
        SET is_deleted = true, deleted_at = now(), updated_at = now()
        FROM retired
        WHERE conversation.id = retired.conversation_id AND retired.unfinished AND NOT conversation.is_deleted
        """
    )


def downgrade() -> None:
    # The stopped containers are recreated on demand by the installed application.
    pass
