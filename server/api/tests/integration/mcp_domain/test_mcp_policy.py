"""Who may put an MCP server in force where, and who may change a definition, on a real Postgres."""

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.mcp import policy
from src.modules.mcp.exceptions import GlobalMcpAdminOnlyError, NotAllowedToChangeMcpServerError


async def accepted(db: AsyncSession, row: Any) -> Any:
    db.add(row)
    await db.commit()

    return row


async def test_a_global_binding_is_written_by_an_administrator(db_session: AsyncSession, test_user: dict) -> None:
    policy.require_binding_write("global", is_superuser=True)


async def test_a_global_binding_is_refused_to_anybody_else(db_session: AsyncSession, test_user: dict) -> None:
    with pytest.raises(GlobalMcpAdminOnlyError):
        policy.require_binding_write("global", is_superuser=False)


async def test_an_account_writes_its_own_scope_without_more(db_session: AsyncSession, test_user: dict) -> None:
    policy.require_binding_write("user", is_superuser=False)


def test_the_creator_changes_their_own_definition() -> None:
    policy.require_definition_write(created_by=3, user_id=3, is_superuser=False)


def test_an_administrator_changes_anybodys_definition() -> None:
    policy.require_definition_write(created_by=3, user_id=9, is_superuser=True)


def test_somebody_else_cannot_change_a_definition() -> None:
    with pytest.raises(NotAllowedToChangeMcpServerError):
        policy.require_definition_write(created_by=3, user_id=9, is_superuser=False)
