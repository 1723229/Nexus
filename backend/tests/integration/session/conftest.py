"""Fixtures of the session tests.  The database comes from tests/integration/conftest.py."""

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

import pytest_asyncio
from crudauth import get_password_hash

from src.modules.conversation.models import Conversation
from src.modules.project.models import Project
from src.modules.session.models import SessionTurn
from src.modules.team.models import Team
from src.modules.user.models import User


@pytest_asyncio.fixture
async def make_conversation(session_factory) -> Callable[[], Awaitable[int]]:
    """Create a user, team, project and conversation, and return the conversation id."""

    async def make() -> int:
        tag = uuid4().hex[:12]
        async with session_factory() as db:
            user = User(
                name="Journal User",
                username="user-" + tag,
                email=tag + "@example.com",
                hashed_password=get_password_hash("Password123!"),
            )
            db.add(user)
            await db.flush()
            team = Team(name="team-" + tag, created_by=user.id)
            db.add(team)
            await db.flush()
            project = Project(team_id=team.id, name="project-" + tag, created_by=user.id)
            db.add(project)
            await db.flush()
            conversation = Conversation(project_id=project.id, created_by=user.id, title="journal", provider="mock")
            db.add(conversation)
            await db.commit()
            return conversation.id

    return make


@pytest_asyncio.fixture
async def in_session(session_factory) -> Callable[..., Awaitable[Any]]:
    """Call function(db, ...) in a session of its own and commit, so concurrent calls are as independent as requests."""

    async def call(function, *args, **kwargs):
        async with session_factory() as db:
            result = await function(db, *args, **kwargs)
            await db.commit()
            return result

    return call


@pytest_asyncio.fixture
async def stored_turn(session_factory) -> Callable[[int], Awaitable[SessionTurn]]:
    """The turn as the database holds it now."""

    async def load(turn_id: int) -> SessionTurn:
        async with session_factory() as db:
            row = await db.get(SessionTurn, turn_id)
            assert row is not None
            return row

    return load
