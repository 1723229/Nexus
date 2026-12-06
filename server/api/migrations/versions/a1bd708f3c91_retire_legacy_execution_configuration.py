"""Retire legacy execution configuration and shared project mounts

Revision ID: a1bd708f3c91
Revises: 9b7f341dce62
Create Date: 2026-12-05 12:56:42.124898

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "a1bd708f3c91"
down_revision: str | Sequence[str] | None = "9b7f341dce62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Existing platform credentials become drafts. A native validation is required before activation.
    op.execute("""
        WITH retained AS (
            INSERT INTO model_provider (owner_id, name, protocol, base_url, api_key_ciphertext,
                                        credential_revision, revision, revoked, created_at, updated_at)
            SELECT NULL, name, CASE agent_kind WHEN 'codex' THEN 'openai-responses' ELSE 'anthropic-messages' END,
                   base_url, api_key_ciphertext, 1, 1, NOT enabled, created_at, updated_at FROM model_endpoint
            RETURNING id, name, revoked
        )
        INSERT INTO model_route (provider_id, model, revision, revoked, created_at)
        SELECT p.id, e.default_model, 1, p.revoked, e.created_at
        FROM retained p JOIN model_endpoint e ON e.name = p.name
        WHERE e.default_model IS NOT NULL AND e.default_model <> ''
    """)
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
    op.drop_index(op.f("ix_model_endpoint_created_by"), table_name="model_endpoint")
    op.drop_index(op.f("uq_model_endpoint_default"), table_name="model_endpoint", postgresql_where="is_default")
    op.drop_table("model_endpoint")
    op.drop_constraint(op.f("ck_conversation_agent_kind"), "conversation", type_="check")
    op.alter_column(
        "conversation", "agent_kind", existing_type=sa.VARCHAR(length=20), type_=sa.String(length=64), existing_nullable=False
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.alter_column(
        "conversation", "agent_kind", existing_type=sa.String(length=64), type_=sa.VARCHAR(length=20), existing_nullable=False
    )
    op.create_check_constraint(op.f("ck_conversation_agent_kind"), "conversation", "agent_kind IN ('claude-code', 'codex')")
    op.create_table(
        "model_endpoint",
        sa.Column("id", sa.INTEGER(), autoincrement=True, nullable=False),
        sa.Column("agent_kind", sa.VARCHAR(length=20), autoincrement=False, nullable=False),
        sa.Column("name", sa.VARCHAR(length=100), autoincrement=False, nullable=False),
        sa.Column("base_url", sa.VARCHAR(length=300), autoincrement=False, nullable=False),
        sa.Column("api_key_ciphertext", sa.TEXT(), autoincrement=False, nullable=False),
        sa.Column("created_by", sa.INTEGER(), autoincrement=False, nullable=False),
        sa.Column("default_model", sa.VARCHAR(length=200), autoincrement=False, nullable=True),
        sa.Column("models", postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=False),
        sa.Column("enabled", sa.BOOLEAN(), autoincrement=False, nullable=False),
        sa.Column("is_default", sa.BOOLEAN(), autoincrement=False, nullable=False),
        sa.Column("created_at", postgresql.TIMESTAMP(timezone=True), autoincrement=False, nullable=False),
        sa.Column("updated_at", postgresql.TIMESTAMP(timezone=True), autoincrement=False, nullable=True),
        sa.CheckConstraint(
            "agent_kind::text = ANY (ARRAY['claude-code'::character varying, 'codex'::character varying]::text[])",
            name=op.f("ck_model_endpoint_agent_kind"),
        ),
        sa.ForeignKeyConstraint(["created_by"], ["user_account.id"], name=op.f("fk_model_endpoint_created_by_user_account")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_endpoint")),
        sa.UniqueConstraint(
            "name", name=op.f("uq_model_endpoint_name"), postgresql_include=[], postgresql_nulls_not_distinct=False
        ),
    )
    op.create_index(
        op.f("uq_model_endpoint_default"), "model_endpoint", ["agent_kind"], unique=True, postgresql_where="is_default"
    )
    op.create_index(op.f("ix_model_endpoint_created_by"), "model_endpoint", ["created_by"], unique=False)
