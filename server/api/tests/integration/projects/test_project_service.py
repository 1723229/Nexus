"""Projects, their members and their join requests, against a real Postgres."""

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.project import policy
from src.modules.project.exceptions import (
    AlreadyAProjectMemberError,
    JoinRequestAlreadyAnsweredError,
    JoinRequestAlreadyPendingError,
    JoinRequestNotFoundError,
    LastMaintainerError,
    MemberNotFoundError,
    NotAProjectMaintainerError,
    ProjectNameTakenError,
    ProjectNotFoundError,
    ProjectNotListedError,
)
from src.modules.project.models import JoinRequestStatus, ProjectMemberRole, ProjectVisibility
from src.modules.project.schemas import (
    JoinRequestCreate,
    ProjectCreate,
    ProjectMemberAdd,
    ProjectUpdate,
)
from src.modules.project.service import ProjectService

pytestmark = pytest.mark.asyncio

PRIVATE = ProjectCreate(name="private one", visibility=ProjectVisibility.PRIVATE)
LISTED = ProjectCreate(name="listed one", visibility=ProjectVisibility.LISTED)


async def test_creating_a_project_makes_its_creator_the_first_maintainer(db_session: AsyncSession, test_user: dict):
    project = await ProjectService().create(PRIVATE, test_user["id"], db_session)

    assert project.created_by == test_user["id"]
    assert project.visibility is ProjectVisibility.PRIVATE
    assert await policy.role_of(db_session, project.id, test_user["id"]) == ProjectMemberRole.MAINTAINER.value


async def test_a_live_project_holds_its_name_and_a_deleted_one_gives_it_back(db_session: AsyncSession, test_user: dict):
    service = ProjectService()
    project = await service.create(PRIVATE, test_user["id"], db_session)

    with pytest.raises(ProjectNameTakenError):
        await service.create(PRIVATE, test_user["id"], db_session)

    await service.delete(project.id, test_user["id"], db_session)

    again = await service.create(PRIVATE, test_user["id"], db_session)

    assert again.id != project.id


async def test_a_private_project_is_not_there_for_an_outsider(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    project = await ProjectService().create(PRIVATE, test_user["id"], db_session)

    with pytest.raises(ProjectNotFoundError):
        await ProjectService().get(project.id, test_user_2["id"], db_session)


async def test_a_listed_project_is_readable_and_listed_for_a_non_member(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    service = ProjectService()
    project = await service.create(LISTED, test_user["id"], db_session)

    read = await service.get(project.id, test_user_2["id"], db_session)

    assert read.id == project.id
    visible, _ = await service.list_visible(test_user_2["id"], db_session)
    assert project.id in [found.id for found in visible]


async def test_a_private_project_appears_in_its_members_listing(db_session: AsyncSession, test_user: dict):
    service = ProjectService()
    project = await service.create(PRIVATE, test_user["id"], db_session)

    visible, total = await service.list_visible(test_user["id"], db_session)

    assert [found.id for found in visible] == [project.id]
    assert total == 1


async def test_a_viewer_reads_the_members_and_cannot_add_one(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    service = ProjectService()
    project = await service.create(PRIVATE, test_user["id"], db_session)
    await service.add_member(
        project.id,
        test_user["id"],
        ProjectMemberAdd(user_id=test_user_2["id"], role=ProjectMemberRole.VIEWER),
        db_session,
    )

    members = await service.members(project.id, test_user_2["id"], db_session)

    assert {member.user_id for member in members} == {test_user["id"], test_user_2["id"]}

    with pytest.raises(NotAProjectMaintainerError):
        await service.add_member(
            project.id,
            test_user_2["id"],
            ProjectMemberAdd(user_id=1, role=ProjectMemberRole.MEMBER),
            db_session,
        )


async def test_a_request_to_join_waits_once_and_approving_makes_a_member(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    service = ProjectService()
    project = await service.create(LISTED, test_user["id"], db_session)

    request = await service.request_to_join(project.id, test_user_2["id"], JoinRequestCreate(message="let me in"), db_session)

    assert request.status is JoinRequestStatus.PENDING
    with pytest.raises(JoinRequestAlreadyPendingError):
        await service.request_to_join(project.id, test_user_2["id"], JoinRequestCreate(), db_session)

    decided = await service.decide(project.id, test_user["id"], request.id, JoinRequestStatus.APPROVED, db_session)

    assert decided.status is JoinRequestStatus.APPROVED
    assert decided.decided_by == test_user["id"]
    assert await policy.role_of(db_session, project.id, test_user_2["id"]) == ProjectMemberRole.MEMBER.value

    with pytest.raises(JoinRequestAlreadyAnsweredError):
        await service.decide(project.id, test_user["id"], request.id, JoinRequestStatus.REJECTED, db_session)


async def test_a_private_project_refuses_a_request_to_join(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    project = await ProjectService().create(PRIVATE, test_user["id"], db_session)

    with pytest.raises(ProjectNotListedError):
        await ProjectService().request_to_join(project.id, test_user_2["id"], JoinRequestCreate(), db_session)


async def test_a_member_cannot_ask_to_join_again(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    service = ProjectService()
    project = await service.create(LISTED, test_user["id"], db_session)
    await service.add_member(project.id, test_user["id"], ProjectMemberAdd(user_id=test_user_2["id"]), db_session)

    with pytest.raises(AlreadyAProjectMemberError):
        await service.request_to_join(project.id, test_user_2["id"], JoinRequestCreate(), db_session)


async def test_a_request_can_be_withdrawn_by_its_own_author(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    service = ProjectService()
    project = await service.create(LISTED, test_user["id"], db_session)
    request = await service.request_to_join(project.id, test_user_2["id"], JoinRequestCreate(), db_session)

    await service.cancel_request(project.id, test_user_2["id"], request.id, db_session)

    assert await service.requests(project.id, test_user["id"], db_session) == []

    with pytest.raises(JoinRequestAlreadyAnsweredError):
        await service.cancel_request(project.id, test_user_2["id"], request.id, db_session)


async def test_somebody_elses_request_looks_like_none(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    service = ProjectService()
    project = await service.create(LISTED, test_user["id"], db_session)
    request = await service.request_to_join(project.id, test_user_2["id"], JoinRequestCreate(), db_session)

    with pytest.raises(JoinRequestNotFoundError):
        await service.cancel_request(project.id, test_user["id"], request.id, db_session)


async def test_the_last_maintainer_cannot_be_demoted_or_removed(db_session: AsyncSession, test_user: dict):
    service = ProjectService()
    project = await service.create(PRIVATE, test_user["id"], db_session)

    with pytest.raises(LastMaintainerError):
        await service.set_member_role(project.id, test_user["id"], test_user["id"], ProjectMemberRole.MEMBER, db_session)

    with pytest.raises(LastMaintainerError):
        await service.remove_member(project.id, test_user["id"], test_user["id"], db_session)


async def test_a_second_maintainer_lets_the_first_stand_down(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    service = ProjectService()
    project = await service.create(PRIVATE, test_user["id"], db_session)
    await service.add_member(
        project.id,
        test_user["id"],
        ProjectMemberAdd(user_id=test_user_2["id"], role=ProjectMemberRole.MAINTAINER),
        db_session,
    )

    demoted = await service.set_member_role(
        project.id, test_user_2["id"], test_user["id"], ProjectMemberRole.VIEWER, db_session
    )

    assert demoted.role is ProjectMemberRole.VIEWER
    assert await policy.role_of(db_session, project.id, test_user_2["id"]) == ProjectMemberRole.MAINTAINER.value


async def test_removing_somebody_who_is_not_a_member_names_nothing(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    service = ProjectService()
    project = await service.create(PRIVATE, test_user["id"], db_session)

    with pytest.raises(MemberNotFoundError):
        await service.remove_member(project.id, test_user["id"], test_user_2["id"], db_session)


async def test_changing_a_project_changes_only_what_was_named(db_session: AsyncSession, test_user: dict):
    service = ProjectService()
    project = await service.create(PRIVATE, test_user["id"], db_session)

    changed = await service.update(project.id, test_user["id"], ProjectUpdate(visibility=ProjectVisibility.LISTED), db_session)

    assert changed.visibility is ProjectVisibility.LISTED
    assert changed.name == PRIVATE.name

    renamed = await service.update(project.id, test_user["id"], ProjectUpdate(name="renamed"), db_session)

    assert renamed.name == "renamed"


async def test_a_member_that_is_not_a_maintainer_cannot_change_the_project(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    service = ProjectService()
    project = await service.create(PRIVATE, test_user["id"], db_session)
    await service.add_member(project.id, test_user["id"], ProjectMemberAdd(user_id=test_user_2["id"]), db_session)

    with pytest.raises(NotAProjectMaintainerError):
        await service.update(project.id, test_user_2["id"], ProjectUpdate(name="mine now"), db_session)

    with pytest.raises(NotAProjectMaintainerError):
        await service.delete(project.id, test_user_2["id"], db_session)
