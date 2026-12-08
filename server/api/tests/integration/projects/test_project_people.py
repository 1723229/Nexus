"""Who is in a project, shown by name, and which role the caller holds in it, against a real Postgres."""

import asyncio

import pytest
from pydantic import ValidationError
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.project.exceptions import (
    AccountNotFoundError,
    AlreadyAProjectMemberError,
    ProjectMembersChangedError,
)
from src.modules.project.models import ProjectMemberRole
from src.modules.project.schemas import ProjectCreate, ProjectMemberAdd, ProjectMembersUpdate
from src.modules.project.service import ProjectService
from src.modules.user.models import User

pytestmark = pytest.mark.asyncio

PROJECT = ProjectCreate(name="Delivery")
OTHER_PROJECT = ProjectCreate(name="Platform")


async def test_unknown_and_deleted_member_ids_are_refused(db_session, test_user, test_user_2):
    service = ProjectService()
    project = await service.create(PROJECT, test_user["id"], db_session)
    await db_session.execute(update(User).where(User.id == test_user_2["id"]).values(is_deleted=True))
    await db_session.commit()
    for identifier in (test_user_2["id"], 2_000_000_000):
        with pytest.raises(AccountNotFoundError):
            await service.add_member(project.id, test_user["id"], ProjectMemberAdd(user_id=identifier), db_session)


async def test_the_creator_and_a_reader_see_the_role_they_hold(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    service = ProjectService()
    made = await service.create(OTHER_PROJECT, test_user["id"], db_session)
    await service.add_member(
        made.id, test_user["id"], ProjectMemberAdd(user_id=test_user_2["id"], role=ProjectMemberRole.VIEWER), db_session
    )

    creator_sees = await service.get(made.id, test_user["id"], db_session)
    viewer_sees = await service.get(made.id, test_user_2["id"], db_session)

    assert made.my_role is ProjectMemberRole.MAINTAINER
    assert creator_sees.my_role is ProjectMemberRole.MAINTAINER
    assert viewer_sees.my_role is ProjectMemberRole.VIEWER


async def test_a_project_list_contains_only_memberships_with_their_role(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    service = ProjectService()
    joined = await service.create(OTHER_PROJECT, test_user["id"], db_session)
    excluded = await service.create(PROJECT, test_user["id"], db_session)

    await service.add_member(joined.id, test_user["id"], ProjectMemberAdd(user_id=test_user_2["id"], role="viewer"), db_session)
    member_list, total = await service.list_visible(test_user_2["id"], db_session)
    owner_list, _ = await service.list_visible(test_user["id"], db_session)

    assert total == 1
    assert {project.id: project.my_role for project in member_list} == {joined.id: ProjectMemberRole.VIEWER}
    assert {project.id: project.my_role for project in owner_list} == {
        joined.id: ProjectMemberRole.MAINTAINER,
        excluded.id: ProjectMemberRole.MAINTAINER,
    }


async def test_members_are_listed_with_their_username_and_name(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    service = ProjectService()
    made = await service.create(PROJECT, test_user["id"], db_session)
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
    made = await service.create(PROJECT, test_user["id"], db_session)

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


async def test_a_concurrent_member_import_has_one_winner(db_session, test_db_engine, test_user, test_user_2, test_superuser):
    service = ProjectService()
    owner, first_user, second_user = test_user["id"], test_user_2["id"], test_superuser["id"]
    project = await service.create(PROJECT, owner, db_session)
    async with (
        AsyncSession(test_db_engine, expire_on_commit=False) as first,
        AsyncSession(test_db_engine, expire_on_commit=False) as second,
    ):
        results = await asyncio.gather(
            service.replace_members(
                project.id, owner, ProjectMembersUpdate(user_ids={owner, first_user}, expected_user_ids={owner}), first
            ),
            service.replace_members(
                project.id, owner, ProjectMembersUpdate(user_ids={owner, second_user}, expected_user_ids={owner}), second
            ),
            return_exceptions=True,
        )
    assert sum(isinstance(result, ProjectMembersChangedError) for result in results) == 1
    assert sum(isinstance(result, list) for result in results) == 1
    assert len(await service.members(project.id, owner, db_session)) == 2


async def test_member_picker_returns_active_accounts_only_and_searches_display_names(db_session, test_user, test_user_2):
    service = ProjectService()
    owner, inactive = test_user["id"], test_user_2["id"]
    project = await service.create(PROJECT, owner, db_session)
    await db_session.execute(update(User).where(User.id == inactive).values(is_deleted=True))
    await db_session.commit()
    visible, total = await service.candidates(project.id, owner, db_session, search="", offset=0, limit=100)
    assert total == 1
    assert [item.user_id for item in visible] == [owner]
    by_name, total = await service.candidates(
        project.id, owner, db_session, search=test_user["name"].upper(), offset=0, limit=100
    )
    assert total == 1 and by_name == visible
    assert await service.candidates(project.id, owner, db_session, search="%_", offset=0, limit=100) == ([], 0)
    with pytest.raises(AccountNotFoundError):
        await service.replace_members(
            project.id, owner, ProjectMembersUpdate(user_ids={owner, inactive}, expected_user_ids={owner}), db_session
        )
