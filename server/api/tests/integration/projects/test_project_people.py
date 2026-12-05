"""Who is in a project, shown by name, and which role the caller holds in it, against a real Postgres."""

import asyncio

import pytest
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.project.exceptions import (
    AccountNotFoundError,
    AlreadyAProjectMemberError,
    JoinRequestAlreadyAnsweredError,
    LastMaintainerError,
)
from src.modules.project.models import JoinRequestStatus, ProjectJoinRequest, ProjectMemberRole, ProjectVisibility
from src.modules.project.schemas import JoinRequestCreate, ProjectCreate, ProjectMemberAdd
from src.modules.project.service import ProjectService
from src.modules.user.models import User

pytestmark = pytest.mark.asyncio

PRIVATE = ProjectCreate(name="people private", visibility=ProjectVisibility.PRIVATE)
LISTED = ProjectCreate(name="people listed", visibility=ProjectVisibility.LISTED)


async def test_unknown_and_deleted_member_ids_are_refused(db_session, test_user, test_user_2):
    service = ProjectService()
    project = await service.create(PRIVATE, test_user["id"], db_session)
    await db_session.execute(update(User).where(User.id == test_user_2["id"]).values(is_deleted=True))
    await db_session.commit()
    for identifier in (test_user_2["id"], 2_000_000_000):
        with pytest.raises(AccountNotFoundError):
            await service.add_member(project.id, test_user["id"], ProjectMemberAdd(user_id=identifier), db_session)


async def test_concurrent_self_demotion_and_removal_leave_one_maintainer(db_session, test_db_engine, test_user, test_user_2):
    service = ProjectService()
    a, b = test_user["id"], test_user_2["id"]
    project = await service.create(LISTED, a, db_session)
    await service.add_member(project.id, a, ProjectMemberAdd(user_id=b, role=ProjectMemberRole.MAINTAINER), db_session)
    async with AsyncSession(test_db_engine) as first, AsyncSession(test_db_engine) as second:
        results = await asyncio.gather(
            service.set_member_role(project.id, a, a, ProjectMemberRole.VIEWER, first),
            service.remove_member(project.id, b, b, second),
            return_exceptions=True,
        )
    assert sum(isinstance(r, Exception) for r in results) == 1
    assert any(isinstance(r, LastMaintainerError) for r in results)
    members = await service.members(project.id, a, db_session)
    assert sum(m.role == ProjectMemberRole.MAINTAINER for m in members) == 1


async def test_approval_racing_withdrawal_has_one_winner(db_session, test_db_engine, test_user, test_user_2):
    service = ProjectService()
    owner, applicant = test_user["id"], test_user_2["id"]
    project = await service.create(LISTED, owner, db_session)
    request = await service.request_to_join(project.id, applicant, JoinRequestCreate(), db_session)
    async with AsyncSession(test_db_engine) as first, AsyncSession(test_db_engine) as second:
        results = await asyncio.gather(
            service.decide(project.id, owner, request.id, JoinRequestStatus.APPROVED, first),
            service.cancel_request(project.id, applicant, request.id, second),
            return_exceptions=True,
        )
    assert sum(isinstance(r, Exception) for r in results) == 1
    assert any(isinstance(r, JoinRequestAlreadyAnsweredError) for r in results)
    status = await db_session.scalar(select(ProjectJoinRequest.status).where(ProjectJoinRequest.id == request.id))
    members = await service.members(project.id, owner, db_session)
    assert (applicant in {m.user_id for m in members}) == (status == JoinRequestStatus.APPROVED)


async def test_the_creator_and_a_reader_see_the_role_they_hold(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    service = ProjectService()
    made = await service.create(LISTED, test_user["id"], db_session)
    await service.add_member(
        made.id, test_user["id"], ProjectMemberAdd(user_id=test_user_2["id"], role=ProjectMemberRole.VIEWER), db_session
    )

    creator_sees = await service.get(made.id, test_user["id"], db_session)
    viewer_sees = await service.get(made.id, test_user_2["id"], db_session)

    assert made.my_role is ProjectMemberRole.MAINTAINER
    assert creator_sees.my_role is ProjectMemberRole.MAINTAINER
    assert viewer_sees.my_role is ProjectMemberRole.VIEWER


async def test_a_listed_project_shows_a_stranger_no_role_and_the_list_carries_each_role(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    service = ProjectService()
    listed = await service.create(LISTED, test_user["id"], db_session)
    private = await service.create(PRIVATE, test_user["id"], db_session)

    stranger_list, _ = await service.list_visible(test_user_2["id"], db_session)
    owner_list, _ = await service.list_visible(test_user["id"], db_session)

    assert {project.id: project.my_role for project in stranger_list} == {listed.id: None}
    assert {project.id: project.my_role for project in owner_list} == {
        listed.id: ProjectMemberRole.MAINTAINER,
        private.id: ProjectMemberRole.MAINTAINER,
    }


async def test_members_are_listed_with_their_username_and_name(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    service = ProjectService()
    made = await service.create(PRIVATE, test_user["id"], db_session)
    await service.add_member(made.id, test_user["id"], ProjectMemberAdd(user_id=test_user_2["id"]), db_session)

    members = await service.members(made.id, test_user["id"], db_session)

    assert {member.user_id: member.username for member in members} == {
        test_user["id"]: test_user["username"],
        test_user_2["id"]: test_user_2["username"],
    }
    assert all(member.name for member in members)


async def test_an_account_is_added_by_username_and_an_unknown_one_is_refused(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    service = ProjectService()
    made = await service.create(PRIVATE, test_user["id"], db_session)

    added = await service.add_member(
        made.id, test_user["id"], ProjectMemberAdd(username=test_user_2["username"], role=ProjectMemberRole.VIEWER), db_session
    )

    assert added.user_id == test_user_2["id"] and added.role is ProjectMemberRole.VIEWER
    assert added.username == test_user_2["username"]
    with pytest.raises(AccountNotFoundError):
        await service.add_member(made.id, test_user["id"], ProjectMemberAdd(username="nobody-here"), db_session)
    with pytest.raises(AlreadyAProjectMemberError):
        await service.add_member(made.id, test_user["id"], ProjectMemberAdd(username=test_user_2["username"]), db_session)


def test_an_account_must_be_named_one_way_not_none_and_not_both() -> None:
    with pytest.raises(ValidationError):
        ProjectMemberAdd()
    with pytest.raises(ValidationError):
        ProjectMemberAdd(user_id=1, username="x")


async def test_waiting_requests_name_who_asked(db_session: AsyncSession, test_user: dict, test_user_2: dict) -> None:
    service = ProjectService()
    made = await service.create(LISTED, test_user["id"], db_session)
    asked = await service.request_to_join(made.id, test_user_2["id"], JoinRequestCreate(message="please"), db_session)

    waiting = await service.requests(made.id, test_user["id"], db_session)

    assert asked.username == test_user_2["username"]
    assert [(request.username, request.message) for request in waiting] == [(test_user_2["username"], "please")]
