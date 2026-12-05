"""Changing, deleting and binding MCP servers, on a real Postgres."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.mcp.exceptions import (
    GlobalMcpAdminOnlyError,
    McpBindingNotFoundError,
    McpInvalidChangeError,
    McpNameTakenError,
    McpServerNotFoundError,
    NotAllowedToChangeMcpServerError,
)
from src.modules.mcp.models import McpBinding, McpServer
from src.modules.mcp.sealing import MASK, unseal_secrets
from src.modules.mcp.server_schemas import McpBindingCreate, McpBindingUpdate, McpServerCreate, McpServerUpdate
from src.modules.mcp.service import McpService
from src.modules.project.exceptions import NotAProjectMaintainerError
from src.modules.project.models import Project, ProjectMember

MASTER = "a-master-key-for-the-tests-0123456789"
service = McpService()


def _stdio(**change: object) -> McpServerCreate:
    base: dict[str, object] = {
        "name": "files",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "server"],
        "env": {"TOKEN": "sk-live-secret-value", "REGION": "eu"},
    }

    return McpServerCreate(**{**base, **change})


def _remote(**change: object) -> McpServerCreate:
    base: dict[str, object] = {
        "name": "search",
        "transport": "http",
        "url": "https://mcp.example.com/api",
        "headers": {"Authorization": "Bearer sk-live-header-value"},
    }

    return McpServerCreate(**{**base, **change})


async def a_project(db: AsyncSession, owner: int, name: str, members: dict[int, str]) -> int:
    project = Project(name=name, created_by=owner)
    db.add(project)
    await db.commit()
    for user, role in members.items():
        db.add(ProjectMember(project_id=project.id, user_id=user, role=role))
    await db.commit()

    return int(project.id)


async def test_a_description_and_a_command_change_and_the_rest_stays(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    changed = await service.change(
        made.id, McpServerUpdate(description="files", command="uvx"), test_user["id"], False, db_session, MASTER
    )

    assert (changed.description, changed.command, changed.args) == ("files", "uvx", ["-y", "server"])
    assert changed.secrets == {"env": {"TOKEN": MASK, "REGION": MASK}}
    assert changed.updated_at is not None


async def test_a_secret_patch_keeps_masks_deletes_nulls_and_sets_strings(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    await service.change(
        made.id,
        McpServerUpdate(env={"TOKEN": MASK, "REGION": None, "NEW": "fresh"}),
        test_user["id"],
        False,
        db_session,
        MASTER,
    )

    row = await db_session.get(McpServer, made.id)
    assert row is not None and row.secrets_ciphertext is not None
    assert unseal_secrets(MASTER, row.secrets_ciphertext) == {"env": {"TOKEN": "sk-live-secret-value", "NEW": "fresh"}}


async def test_deleting_every_secret_leaves_no_ciphertext(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    changed = await service.change(
        made.id, McpServerUpdate(env={"TOKEN": None, "REGION": None}), test_user["id"], False, db_session, MASTER
    )

    row = await db_session.get(McpServer, made.id)
    assert row is not None and row.secrets_ciphertext is None
    assert changed.secrets == {}


async def test_a_rename_follows_into_every_binding(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    db_session.add(McpBinding(mcp_server_id=made.id, scope="global", name="files"))
    await db_session.commit()

    await service.change(made.id, McpServerUpdate(name="renamed"), test_user["id"], True, db_session, MASTER)

    names = (await db_session.execute(select(McpBinding.name).where(McpBinding.mcp_server_id == made.id))).scalars().all()
    assert sorted(names) == ["renamed", "renamed"]


async def test_a_rename_onto_a_taken_name_is_refused_and_changes_nothing(db_session: AsyncSession, test_user: dict) -> None:
    await service.create(_stdio(name="taken"), test_user["id"], False, db_session, MASTER)
    made = await service.create(_stdio(name="mine"), test_user["id"], False, db_session, MASTER)

    with pytest.raises(McpNameTakenError):
        await service.change(made.id, McpServerUpdate(name="taken"), test_user["id"], False, db_session, MASTER)

    row = await db_session.get(McpServer, made.id)
    assert row is not None
    await db_session.refresh(row)
    assert row.name == "mine"
    names = (await db_session.execute(select(McpBinding.name).where(McpBinding.mcp_server_id == made.id))).scalars().all()
    assert names == ["mine"]


async def test_a_url_for_a_command_server_and_a_command_for_a_remote_one_are_refused(
    db_session: AsyncSession, test_user: dict
) -> None:
    local = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    remote = await service.create(_remote(), test_user["id"], False, db_session, MASTER)

    with pytest.raises(McpInvalidChangeError):
        await service.change(
            local.id, McpServerUpdate(url="https://mcp.example.com"), test_user["id"], False, db_session, MASTER
        )
    with pytest.raises(McpInvalidChangeError):
        await service.change(remote.id, McpServerUpdate(command="npx"), test_user["id"], False, db_session, MASTER)
    with pytest.raises(McpInvalidChangeError):
        await service.change(remote.id, McpServerUpdate(env={"A": "b"}), test_user["id"], False, db_session, MASTER)
    with pytest.raises(McpInvalidChangeError):
        await service.change(local.id, McpServerUpdate(headers={"A": "b"}), test_user["id"], False, db_session, MASTER)


async def test_a_command_or_url_cannot_be_nulled(db_session: AsyncSession, test_user: dict) -> None:
    local = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    with pytest.raises(McpInvalidChangeError):
        await service.change(local.id, McpServerUpdate(command=None), test_user["id"], False, db_session, MASTER)


async def test_a_remote_timeout_and_headers_change(db_session: AsyncSession, test_user: dict) -> None:
    remote = await service.create(_remote(), test_user["id"], False, db_session, MASTER)

    changed = await service.change(
        remote.id,
        McpServerUpdate(timeout=45, headers={"X-Team": "blue"}),
        test_user["id"],
        False,
        db_session,
        MASTER,
    )

    assert changed.timeout == 45
    assert changed.secrets == {"headers": {"Authorization": MASK, "X-Team": MASK}}


async def test_somebody_who_sees_a_definition_but_did_not_make_it_cannot_change_it(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    made = await service.create(_stdio(scope="global"), test_user["id"], True, db_session, MASTER)

    with pytest.raises(NotAllowedToChangeMcpServerError):
        await service.change(made.id, McpServerUpdate(description="x"), test_user_2["id"], False, db_session, MASTER)

    row = await db_session.get(McpServer, made.id)
    assert row is not None and row.description is None


async def test_an_administrator_changes_somebody_elses_definition(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    made = await service.create(_stdio(scope="global"), test_user["id"], True, db_session, MASTER)

    changed = await service.change(made.id, McpServerUpdate(description="x"), test_user_2["id"], True, db_session, MASTER)

    assert changed.description == "x"


async def test_somebody_who_cannot_see_a_definition_is_told_it_is_not_there(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    with pytest.raises(McpServerNotFoundError):
        await service.change(made.id, McpServerUpdate(description="x"), test_user_2["id"], False, db_session, MASTER)
    with pytest.raises(McpServerNotFoundError):
        await service.remove(made.id, test_user_2["id"], False, db_session)


async def test_deleting_a_definition_removes_its_bindings_and_hides_it(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    db_session.add(McpBinding(mcp_server_id=made.id, scope="global", name="files"))
    await db_session.commit()

    await service.remove(made.id, test_user["id"], False, db_session)

    row = await db_session.get(McpServer, made.id)
    assert row is not None and row.is_deleted and row.deleted_at is not None
    assert (await db_session.execute(select(McpBinding))).scalars().all() == []
    assert await service.list_visible(test_user["id"], db_session, MASTER) == []


async def test_somebody_else_cannot_delete_a_definition_they_can_see(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    made = await service.create(_stdio(scope="global"), test_user["id"], True, db_session, MASTER)

    with pytest.raises(NotAllowedToChangeMcpServerError):
        await service.remove(made.id, test_user_2["id"], False, db_session)

    row = await db_session.get(McpServer, made.id)
    assert row is not None and not row.is_deleted


async def test_a_second_binding_puts_the_server_in_force_in_another_scope(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    project = await a_project(db_session, test_user["id"], "p-bind-1", {test_user["id"]: "maintainer"})
    bound = await service.bind(
        made.id, McpBindingCreate(scope="project", project_id=project), test_user["id"], False, db_session, MASTER
    )

    assert sorted(b.scope for b in bound.bindings) == ["project", "user"]
    assert {b.name for b in bound.bindings} == {"files"}


async def test_a_global_binding_needs_an_administrator_and_nothing_is_written(
    db_session: AsyncSession, test_user: dict
) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    with pytest.raises(GlobalMcpAdminOnlyError):
        await service.bind(made.id, McpBindingCreate(scope="global"), test_user["id"], False, db_session, MASTER)

    assert len((await db_session.execute(select(McpBinding))).scalars().all()) == 1


async def test_a_plain_member_cannot_bind_into_the_project(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    project = await a_project(
        db_session, test_user["id"], "p-bind-2", {test_user["id"]: "maintainer", test_user_2["id"]: "member"}
    )
    made = await service.create(_stdio(), test_user_2["id"], False, db_session, MASTER)

    with pytest.raises(NotAProjectMaintainerError):
        await service.bind(
            made.id, McpBindingCreate(scope="project", project_id=project), test_user_2["id"], False, db_session, MASTER
        )


async def test_a_maintainer_cannot_bind_somebody_elses_definition_into_the_project(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    project = await a_project(db_session, test_user["id"], "p-bind-3", {test_user["id"]: "maintainer"})
    others = await service.create(_stdio(scope="global"), test_user_2["id"], True, db_session, MASTER)

    with pytest.raises(NotAllowedToChangeMcpServerError):
        await service.bind(
            others.id, McpBindingCreate(scope="project", project_id=project), test_user["id"], False, db_session, MASTER
        )


async def test_binding_twice_in_one_scope_is_refused(db_session: AsyncSession, test_user: dict) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)

    with pytest.raises(McpNameTakenError):
        await service.bind(made.id, McpBindingCreate(scope="user"), test_user["id"], False, db_session, MASTER)


async def test_a_binding_is_switched_off_and_on_and_the_definition_keeps_everything(
    db_session: AsyncSession, test_user: dict
) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    binding_id = made.bindings[0].id

    off = await service.switch(binding_id, McpBindingUpdate(enabled=False), test_user["id"], False, db_session)
    on = await service.switch(binding_id, McpBindingUpdate(enabled=True), test_user["id"], False, db_session)

    assert (off.enabled, on.enabled) == (False, True)
    row = await db_session.get(McpServer, made.id)
    assert row is not None and row.secrets_ciphertext is not None


async def test_somebody_else_cannot_switch_or_remove_a_binding_they_cannot_see(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    made = await service.create(_stdio(), test_user["id"], False, db_session, MASTER)
    binding_id = made.bindings[0].id

    with pytest.raises(McpBindingNotFoundError):
        await service.switch(binding_id, McpBindingUpdate(enabled=False), test_user_2["id"], False, db_session)
    with pytest.raises(McpBindingNotFoundError):
        await service.unbind(binding_id, test_user_2["id"], False, db_session)
    with pytest.raises(McpBindingNotFoundError):
        await service.unbind(999_999, test_user["id"], False, db_session)


async def test_a_global_binding_is_switched_only_by_an_administrator(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    made = await service.create(_stdio(scope="global"), test_user["id"], True, db_session, MASTER)
    binding_id = made.bindings[0].id

    with pytest.raises(GlobalMcpAdminOnlyError):
        await service.switch(binding_id, McpBindingUpdate(enabled=False), test_user_2["id"], False, db_session)
    with pytest.raises(GlobalMcpAdminOnlyError):
        await service.unbind(binding_id, test_user_2["id"], False, db_session)


async def test_a_maintainer_removes_any_binding_in_the_project_and_the_definition_stays(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    project = await a_project(
        db_session, test_user["id"], "p-bind-4", {test_user["id"]: "maintainer", test_user_2["id"]: "member"}
    )
    definition = await service.create(_stdio(), test_user_2["id"], False, db_session, MASTER)
    db_session.add(McpBinding(mcp_server_id=definition.id, scope="project", name="files", project_id=project))
    await db_session.commit()
    project_binding = (await db_session.execute(select(McpBinding).where(McpBinding.scope == "project"))).scalar_one()

    await service.unbind(project_binding.id, test_user["id"], False, db_session)

    assert (await db_session.execute(select(McpBinding).where(McpBinding.scope == "project"))).scalars().all() == []
    row = await db_session.get(McpServer, definition.id)
    assert row is not None and not row.is_deleted
