"""The new tables reject a bad write on a real Postgres: every partial unique index and CHECK constraint."""

from typing import Any

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.conversation.models import Conversation
from src.modules.mcp.models import McpBinding, McpServer
from src.modules.model.models import ModelEndpoint
from src.modules.project.models import Project, ProjectJoinRequest, ProjectMember
from src.modules.sandbox.models import SandboxInstance, SandboxProfile
from src.modules.schedule.models import ScheduleDisableEvent, ScheduleExecution, ScheduleJob
from src.modules.skill.models import Skill, SkillBinding, SkillFile, SkillVersion

pytestmark = pytest.mark.asyncio


async def accepted(db: AsyncSession, row: Any) -> Any:
    db.add(row)
    await db.commit()

    return row


async def rejected(db: AsyncSession, row: Any, constraint: str) -> None:
    db.add(row)
    with pytest.raises(IntegrityError) as caught:
        await db.commit()
    await db.rollback()

    assert constraint in str(caught.value)


async def a_project(db: AsyncSession, owner: int, name: str = "project", visibility: str = "private") -> int:
    return int((await accepted(db, Project(name=name, created_by=owner, visibility=visibility))).id)


async def a_skill(db: AsyncSession, owner: int, name: str = "skill") -> int:
    return int((await accepted(db, Skill(name=name, created_by=owner))).id)


def a_version(skill_id: int, owner: int, number: int, status: str) -> SkillVersion:
    return SkillVersion(skill_id=skill_id, version=number, created_by=owner, content="x", content_hash="0" * 64, status=status)


async def test_a_live_project_name_is_unique_and_visibility_is_checked(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    await a_project(db_session, owner)

    await rejected(db_session, Project(name="project", created_by=owner), "uq_project_name")
    await rejected(db_session, Project(name="other", created_by=owner, visibility="secret"), "ck_project_visibility")


async def test_one_pending_join_request_per_account_and_project(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    project = await a_project(db_session, test_user["id"], visibility="listed")
    await accepted(db_session, ProjectJoinRequest(project_id=project, user_id=test_user_2["id"]))

    await rejected(
        db_session, ProjectJoinRequest(project_id=project, user_id=test_user_2["id"]), "uq_project_join_request_pending"
    )
    await rejected(
        db_session,
        ProjectJoinRequest(project_id=project, user_id=test_user_2["id"], status="maybe"),
        "ck_project_join_request_status",
    )
    await accepted(db_session, ProjectJoinRequest(project_id=project, user_id=test_user_2["id"], status="rejected"))


async def test_a_conversation_holds_one_active_sandbox_instance(db_session: AsyncSession, test_user: dict):
    await accepted(db_session, Conversation(id="c1", owner_id=test_user["id"]))
    await accepted(db_session, SandboxInstance(conversation_id="c1", state="running"))

    await rejected(db_session, SandboxInstance(conversation_id="c1", state="creating"), "uq_sandbox_instance_active")
    await rejected(db_session, SandboxInstance(conversation_id="c1", state="paused"), "ck_sandbox_instance_state")
    await accepted(db_session, SandboxInstance(conversation_id="c1", state="removed"))


async def test_at_most_one_default_sandbox_profile(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    await accepted(db_session, SandboxProfile(name="first", created_by=owner, is_default=True))

    await rejected(db_session, SandboxProfile(name="second", created_by=owner, is_default=True), "uq_sandbox_profile_default")
    await rejected(db_session, SandboxProfile(name="first", created_by=owner), "uq_sandbox_profile_name")
    await accepted(db_session, SandboxProfile(name="third", created_by=owner))


async def test_a_skill_has_one_published_and_one_draft_version(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    skill = await a_skill(db_session, owner)
    await accepted(db_session, a_version(skill, owner, 1, "published"))

    await rejected(db_session, a_version(skill, owner, 2, "published"), "uq_skill_version_published")
    await accepted(db_session, a_version(skill, owner, 3, "draft"))
    await rejected(db_session, a_version(skill, owner, 4, "draft"), "uq_skill_version_draft")
    await rejected(db_session, a_version(skill, owner, 1, "archived"), "uq_skill_version_skill_id")
    await rejected(db_session, a_version(skill, owner, 0, "archived"), "ck_skill_version_version")


async def test_skill_binding_names_are_unique_per_layer(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    owner, other = test_user["id"], test_user_2["id"]
    skill = await a_skill(db_session, owner)
    project = await a_project(db_session, owner)

    await accepted(db_session, SkillBinding(skill_id=skill, scope="global", name="n"))
    await rejected(db_session, SkillBinding(skill_id=skill, scope="global", name="n"), "uq_skill_binding_global")
    await accepted(db_session, SkillBinding(skill_id=skill, scope="user", name="n", user_id=owner))
    await rejected(db_session, SkillBinding(skill_id=skill, scope="user", name="n", user_id=owner), "uq_skill_binding_user")
    await accepted(db_session, SkillBinding(skill_id=skill, scope="user", name="n", user_id=other))
    await accepted(db_session, SkillBinding(skill_id=skill, scope="project", name="n", project_id=project))
    await rejected(
        db_session, SkillBinding(skill_id=skill, scope="project", name="n", project_id=project), "uq_skill_binding_project"
    )


async def test_a_skill_binding_scope_must_match_its_owner(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    skill = await a_skill(db_session, owner)
    project = await a_project(db_session, owner)

    await rejected(
        db_session, SkillBinding(skill_id=skill, scope="global", name="a", user_id=owner), "ck_skill_binding_scope_owner"
    )
    await rejected(db_session, SkillBinding(skill_id=skill, scope="user", name="b"), "ck_skill_binding_scope_owner")
    await rejected(
        db_session,
        SkillBinding(skill_id=skill, scope="project", name="c", user_id=owner, project_id=project),
        "ck_skill_binding_scope_owner",
    )
    await rejected(db_session, SkillBinding(skill_id=skill, scope="team", name="d"), "ck_skill_binding_scope")


async def test_mcp_servers_and_bindings_are_checked_and_unique(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    await rejected(db_session, McpServer(name="bad", created_by=owner, transport="smtp"), "ck_mcp_server_transport")
    server = int((await accepted(db_session, McpServer(name="srv", created_by=owner, transport="stdio"))).id)

    await accepted(db_session, McpBinding(mcp_server_id=server, scope="global", name="n"))
    await rejected(db_session, McpBinding(mcp_server_id=server, scope="global", name="n"), "uq_mcp_binding_global")
    await rejected(db_session, McpBinding(mcp_server_id=server, scope="user", name="m"), "ck_mcp_binding_scope_owner")


async def test_schedule_jobs_and_executions_are_unique_and_checked(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    job = int((await accepted(db_session, ScheduleJob(owner_id=owner, name="job", cron="* * * * *", prompt="go"))).id)

    await rejected(
        db_session, ScheduleJob(owner_id=owner, name="job", cron="* * * * *", prompt="go"), "uq_schedule_job_owner_name"
    )
    await rejected(
        db_session,
        ScheduleJob(owner_id=owner, name="hook", cron="* * * * *", prompt="go", trigger_type="webhook"),
        "ck_schedule_job_trigger_type",
    )
    await accepted(db_session, ScheduleExecution(job_id=job, tick="2026-12-03T00:00:00"))
    await rejected(db_session, ScheduleExecution(job_id=job, tick="2026-12-03T00:00:00"), "uq_schedule_execution_job_id")
    await rejected(db_session, ScheduleExecution(job_id=job, tick="next", status="lost"), "ck_schedule_execution_status")


async def test_one_default_model_endpoint_per_agent_kind(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]

    def endpoint(kind: str, name: str, default: bool) -> ModelEndpoint:
        return ModelEndpoint(
            agent_kind=kind, name=name, base_url="http://x", api_key_ciphertext="c", created_by=owner, is_default=default
        )

    await accepted(db_session, endpoint("claude-code", "a", True))
    await rejected(db_session, endpoint("claude-code", "b", True), "uq_model_endpoint_default")
    await accepted(db_session, endpoint("codex", "c", True))
    await rejected(db_session, endpoint("gemini", "d", False), "ck_model_endpoint_agent_kind")


async def test_project_members_are_keyed_by_project_and_account_and_role_is_checked(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    project = await a_project(db_session, test_user["id"])
    await accepted(db_session, ProjectMember(project_id=project, user_id=test_user["id"], role="maintainer"))

    await rejected(db_session, ProjectMember(project_id=project, user_id=test_user["id"]), "pk_project_member")
    await rejected(
        db_session, ProjectMember(project_id=project, user_id=test_user_2["id"], role="owner"), "ck_project_member_role"
    )
    await accepted(db_session, ProjectMember(project_id=project, user_id=test_user_2["id"], role="viewer"))


async def test_a_version_holds_one_file_per_path_and_file_mode_and_size_are_bounded(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    skill = await a_skill(db_session, owner)
    version = int((await accepted(db_session, a_version(skill, owner, 1, "draft"))).id)

    def a_file(path: str, mode: int = 0o755, size: int = 1) -> SkillFile:
        return SkillFile(version_id=version, path=path, mode=mode, size=size, sha256="0" * 64, content=b"x")

    await accepted(db_session, a_file("scripts/run.sh"))
    await rejected(db_session, a_file("scripts/run.sh"), "uq_skill_file_version_id")
    await rejected(db_session, a_file("a", mode=4096), "ck_skill_file_mode")
    await rejected(db_session, a_file("b", mode=-1), "ck_skill_file_mode")
    await rejected(db_session, a_file("c", size=1024 * 1024 + 1), "ck_skill_file_size")
    await accepted(db_session, a_file("d", size=1024 * 1024))


async def test_mcp_binding_names_are_unique_in_the_user_and_project_layers(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    owner, other = test_user["id"], test_user_2["id"]
    server = int((await accepted(db_session, McpServer(name="srv", created_by=owner, transport="http"))).id)
    project = await a_project(db_session, owner)

    await accepted(db_session, McpBinding(mcp_server_id=server, scope="user", name="n", user_id=owner))
    await rejected(db_session, McpBinding(mcp_server_id=server, scope="user", name="n", user_id=owner), "uq_mcp_binding_user")
    await accepted(db_session, McpBinding(mcp_server_id=server, scope="user", name="n", user_id=other))
    await accepted(db_session, McpBinding(mcp_server_id=server, scope="project", name="n", project_id=project))
    await rejected(
        db_session, McpBinding(mcp_server_id=server, scope="project", name="n", project_id=project), "uq_mcp_binding_project"
    )
    await rejected(db_session, McpBinding(mcp_server_id=server, scope="team", name="x"), "ck_mcp_binding_scope")


async def test_a_disable_event_names_its_source(db_session: AsyncSession, test_user: dict):
    job = int((await accepted(db_session, ScheduleJob(owner_id=test_user["id"], name="job", cron="* * * * *", prompt="go"))).id)

    await accepted(db_session, ScheduleDisableEvent(job_id=job, reason="invalid_cron", source="system"))
    await rejected(
        db_session, ScheduleDisableEvent(job_id=job, reason="invalid_cron", source="robot"), "ck_schedule_disable_event_source"
    )


async def test_model_endpoint_names_are_unique(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]

    def endpoint(kind: str) -> ModelEndpoint:
        return ModelEndpoint(agent_kind=kind, name="same", base_url="http://x", api_key_ciphertext="c", created_by=owner)

    await accepted(db_session, endpoint("claude-code"))
    await rejected(db_session, endpoint("codex"), "uq_model_endpoint_name")
