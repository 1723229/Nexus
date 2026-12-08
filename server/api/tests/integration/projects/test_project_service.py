"""Projects and their members, against a real Postgres."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.project import policy
from src.modules.project.exceptions import (
    MemberNotFoundError,
    NotAProjectMaintainerError,
    NotAProjectOwnerError,
    ProjectNameTakenError,
    ProjectNotFoundError,
    ProjectOwnerRequiredError,
)
from src.modules.project.models import ProjectMemberRole
from src.modules.project.schemas import (
    ProjectCreate,
    ProjectMemberAdd,
    ProjectUpdate,
)
from src.modules.project.service import ProjectService

pytestmark = pytest.mark.asyncio

PROJECT = ProjectCreate(name="Delivery")


async def test_creating_a_project_makes_its_creator_the_first_maintainer(db_session: AsyncSession, test_user: dict):
    project = await ProjectService().create(PROJECT, test_user["id"], db_session)

    assert project.created_by == test_user["id"]
    assert await policy.role_of(db_session, project.id, test_user["id"]) == ProjectMemberRole.MAINTAINER.value


async def test_a_live_project_holds_its_name_and_a_deleted_one_gives_it_back(db_session: AsyncSession, test_user: dict):
    service = ProjectService()
    project = await service.create(PROJECT, test_user["id"], db_session)

    with pytest.raises(ProjectNameTakenError):
        await service.create(PROJECT, test_user["id"], db_session)

    await service.delete(project.id, test_user["id"], db_session)

    again = await service.create(PROJECT, test_user["id"], db_session)

    assert again.id != project.id


async def test_a_project_is_not_there_for_an_outsider(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    project = await ProjectService().create(PROJECT, test_user["id"], db_session)

    with pytest.raises(ProjectNotFoundError):
        await ProjectService().get(project.id, test_user_2["id"], db_session)


async def test_a_project_appears_in_its_members_listing(db_session: AsyncSession, test_user: dict):
    service = ProjectService()
    project = await service.create(PROJECT, test_user["id"], db_session)

    visible, total = await service.list_visible(test_user["id"], db_session)

    assert [found.id for found in visible] == [project.id]
    assert total == 1


async def test_a_viewer_reads_the_members_and_cannot_add_one(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    service = ProjectService()
    project = await service.create(PROJECT, test_user["id"], db_session)
    await service.add_member(
        project.id,
        test_user["id"],
        ProjectMemberAdd(user_id=test_user_2["id"], role=ProjectMemberRole.VIEWER),
        db_session,
    )

    members = await service.members(project.id, test_user_2["id"], db_session)

    assert {member.user_id for member in members} == {test_user["id"], test_user_2["id"]}

    with pytest.raises(NotAProjectOwnerError):
        await service.add_member(
            project.id,
            test_user_2["id"],
            ProjectMemberAdd(user_id=1, role=ProjectMemberRole.MEMBER),
            db_session,
        )


async def test_the_owner_cannot_be_demoted_or_removed(db_session: AsyncSession, test_user: dict):
    service = ProjectService()
    project = await service.create(PROJECT, test_user["id"], db_session)

    with pytest.raises(ProjectOwnerRequiredError):
        await service.set_member_role(project.id, test_user["id"], test_user["id"], ProjectMemberRole.MEMBER, db_session)

    with pytest.raises(ProjectOwnerRequiredError):
        await service.remove_member(project.id, test_user["id"], test_user["id"], db_session)


async def test_removing_somebody_who_is_not_a_member_names_nothing(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    service = ProjectService()
    project = await service.create(PROJECT, test_user["id"], db_session)

    with pytest.raises(MemberNotFoundError):
        await service.remove_member(project.id, test_user["id"], test_user_2["id"], db_session)


async def test_changing_a_project_changes_only_what_was_named(db_session: AsyncSession, test_user: dict):
    service = ProjectService()
    project = await service.create(PROJECT, test_user["id"], db_session)

    changed = await service.update(project.id, test_user["id"], ProjectUpdate(description="Read this purpose"), db_session)

    assert changed.description == "Read this purpose"
    assert changed.name == PROJECT.name

    renamed = await service.update(project.id, test_user["id"], ProjectUpdate(name="renamed"), db_session)

    assert renamed.name == "renamed"


async def test_a_member_that_is_not_a_maintainer_cannot_change_the_project(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    service = ProjectService()
    project = await service.create(PROJECT, test_user["id"], db_session)
    await service.add_member(project.id, test_user["id"], ProjectMemberAdd(user_id=test_user_2["id"]), db_session)

    with pytest.raises(NotAProjectMaintainerError):
        await service.update(project.id, test_user_2["id"], ProjectUpdate(name="mine now"), db_session)

    with pytest.raises(NotAProjectMaintainerError):
        await service.delete(project.id, test_user_2["id"], db_session)
