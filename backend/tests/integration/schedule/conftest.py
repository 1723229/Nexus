"""Fixtures of the schedule tests.  The database comes from tests/integration/conftest.py."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import pytest_asyncio
from crudauth import get_password_hash

from src.modules.project.models import Project, ProjectMember
from src.modules.project.policy import ProjectRole
from src.modules.schedule.models import ScheduleExecution, ScheduleJob
from src.modules.team.models import Team
from src.modules.user.models import User

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
"""A Monday, 09:00 UTC."""


@dataclass(frozen=True)
class Workspace:
    user_id: int
    viewer_id: int
    project_id: int


@pytest_asyncio.fixture
async def workspace(session_factory) -> Workspace:
    """An owner, a viewer of the same project, and the project."""
    tag = uuid4().hex[:12]
    async with session_factory() as db:
        users = []
        for kind in ("owner", "viewer"):
            user = User(
                name=kind,
                username=f"{kind}-{tag}",
                email=f"{kind}-{tag}@example.com",
                hashed_password=get_password_hash("Password123!"),
            )
            db.add(user)
            users.append(user)
        await db.flush()
        team = Team(name="team-" + tag, created_by=users[0].id)
        db.add(team)
        await db.flush()
        project = Project(team_id=team.id, name="project-" + tag, created_by=users[0].id)
        db.add(project)
        await db.flush()
        db.add(ProjectMember(project_id=project.id, user_id=users[0].id, role=ProjectRole.OWNER.value))
        db.add(ProjectMember(project_id=project.id, user_id=users[1].id, role=ProjectRole.VIEWER.value))
        await db.commit()
        return Workspace(users[0].id, users[1].id, project.id)


@pytest_asyncio.fixture
async def make_job(session_factory, workspace) -> Callable[..., Awaitable[int]]:
    """Insert a job directly (the service tests make theirs through the service) and return its id."""

    async def make(*, created_at: datetime = T0, **fields) -> int:
        values = {"name": "job", "cron": "0 9 * * *", "prompt": "Say hello"} | fields
        job = ScheduleJob(project_id=workspace.project_id, created_by=workspace.user_id, **values)
        job.created_at = created_at
        async with session_factory() as db:
            db.add(job)
            await db.commit()
            return job.id

    return make


@pytest_asyncio.fixture
async def add_execution(session_factory) -> Callable[..., Awaitable[int]]:
    async def add(job_id: int, tick: str, status: str, *, created_at: datetime = T0, **fields) -> int:
        row = ScheduleExecution(job_id=job_id, tick=tick, status=status, **fields)
        row.created_at = created_at
        async with session_factory() as db:
            db.add(row)
            await db.commit()
            return row.id

    return add
