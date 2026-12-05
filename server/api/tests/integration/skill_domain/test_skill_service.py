"""The skill registry on a real Postgres: versions, frozen publishes, rollback, files, permissions, resolution."""

import base64

import pytest
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.skill import policy
from src.modules.skill.exceptions import (
    GlobalSkillAdminOnlyError,
    InvalidSkillPathError,
    NoDraftError,
    NotAllowedToChangeSkillError,
    NotRollbackableError,
    ProjectScopeNotOpenError,
    ScopedCredentialRefusedError,
    SkillBindingNotFoundError,
    SkillFileNotFoundError,
    SkillNameTakenError,
    SkillNotFoundError,
    SkillTooLargeError,
    SkillVersionConflictError,
    SkillVersionNotFoundError,
)
from src.modules.skill.files import clean_path, content_hash, sha256_hex
from src.modules.skill.models import MAX_FILE_BYTES, Skill, SkillBinding, SkillFile, SkillVersion
from src.modules.skill.schemas import (
    DraftUpdate,
    SkillBindingCreate,
    SkillBindingUpdate,
    SkillCreate,
    SkillFileIn,
    SkillUpdate,
)
from src.modules.skill.service import SkillService, resolve_for_session

service = SkillService()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _skill(**change: object) -> SkillCreate:
    base: dict[str, object] = {"name": "review", "content": "# review\nbe careful", "description": "reviews"}

    return SkillCreate(**{**base, **change})


def _file(path: str, data: bytes = b"echo hi\n", mode: int = 0o755) -> SkillFileIn:
    return SkillFileIn(path=path, mode=mode, content_base64=b64(data))


async def made(db: AsyncSession, user: dict, publish: bool = True, **change: object) -> int:
    skill = await service.create(_skill(**change), user["id"], False, db)
    if publish:
        await service.publish(skill.id, user["id"], False, db)

    return skill.id


async def test_a_new_skill_has_a_first_draft_and_nothing_published(db_session: AsyncSession, test_user: dict) -> None:
    skill = await service.create(_skill(), test_user["id"], False, db_session)

    assert skill.published is None
    assert skill.has_draft is True
    assert [(b.scope, b.user_id, b.name) for b in skill.bindings] == [("user", test_user["id"], "review")]
    version = await service.get_version(skill.id, 1, test_user["id"], False, db_session)
    assert (version.status, version.content_hash) == ("draft", content_hash("# review\nbe careful"))


async def test_publishing_freezes_the_draft_as_the_published_version(db_session: AsyncSession, test_user: dict) -> None:
    skill = await service.create(_skill(), test_user["id"], False, db_session)

    published = await service.publish(skill.id, test_user["id"], False, db_session)

    assert (published.version, published.status) == (1, "published")
    assert published.published_at is not None
    read = await service.get_visible(skill.id, test_user["id"], False, db_session)
    assert read.published is not None and read.published.version == 1 and read.has_draft is False


async def test_a_published_version_cannot_be_edited_and_publish_needs_a_draft(
    db_session: AsyncSession, test_user: dict
) -> None:
    skill_id = await made(db_session, test_user)

    with pytest.raises(NoDraftError):
        await service.edit_draft(skill_id, DraftUpdate(content="sneaky"), test_user["id"], False, db_session)
    with pytest.raises(NoDraftError):
        await service.publish(skill_id, test_user["id"], False, db_session)

    row = (await db_session.execute(select(SkillVersion).where(SkillVersion.skill_id == skill_id))).scalar_one()
    assert row.content == "# review\nbe careful"


async def test_a_draft_is_edited_in_place_and_its_hash_follows(db_session: AsyncSession, test_user: dict) -> None:
    skill = await service.create(_skill(), test_user["id"], False, db_session)

    edited = await service.edit_draft(skill.id, DraftUpdate(content="new body", note="why"), test_user["id"], False, db_session)

    assert (edited.version, edited.note, edited.content_hash) == (1, "why", content_hash("new body"))
    assert edited.description == "reviews"


async def test_a_new_draft_copies_content_and_files_from_the_published_version(
    db_session: AsyncSession, test_user: dict
) -> None:
    skill_id = await made(db_session, test_user, files=[_file("scripts/run.sh", b"#!/bin/sh\n", 0o755)])

    draft = await service.start_draft(skill_id, test_user["id"], False, db_session)

    assert (draft.version, draft.status, draft.parent_version_id) is not None
    assert draft.version == 2 and draft.status == "draft"
    assert [(f.path, f.mode) for f in draft.files] == [("scripts/run.sh", 0o755)]
    first = await service.get_version(skill_id, 1, test_user["id"], False, db_session)
    assert draft.parent_version_id == first.id
    assert draft.content_hash == first.content_hash


async def test_only_one_draft_at_a_time(db_session: AsyncSession, test_user: dict) -> None:
    skill_id = await made(db_session, test_user)
    await service.start_draft(skill_id, test_user["id"], False, db_session)

    with pytest.raises(SkillVersionConflictError):
        await service.start_draft(skill_id, test_user["id"], False, db_session)


async def test_publishing_a_second_version_archives_the_first(db_session: AsyncSession, test_user: dict) -> None:
    skill_id = await made(db_session, test_user)
    await service.start_draft(skill_id, test_user["id"], False, db_session)
    await service.edit_draft(skill_id, DraftUpdate(content="v2"), test_user["id"], False, db_session)
    await service.publish(skill_id, test_user["id"], False, db_session)

    versions = await service.list_versions(skill_id, test_user["id"], False, db_session)

    assert [(v.version, v.status) for v in versions] == [(1, "archived"), (2, "published")]


async def test_a_rollback_puts_the_old_version_back_and_archives_the_current(db_session: AsyncSession, test_user: dict) -> None:
    skill_id = await made(db_session, test_user)
    await service.start_draft(skill_id, test_user["id"], False, db_session)
    await service.edit_draft(skill_id, DraftUpdate(content="v2"), test_user["id"], False, db_session)
    await service.publish(skill_id, test_user["id"], False, db_session)

    back = await service.rollback(skill_id, 1, test_user["id"], False, db_session)

    assert (back.version, back.status) == (1, "published")
    versions = await service.list_versions(skill_id, test_user["id"], False, db_session)
    assert [(v.version, v.status) for v in versions] == [(1, "published"), (2, "archived")]


async def test_only_an_archived_version_can_be_rolled_back_to(db_session: AsyncSession, test_user: dict) -> None:
    skill_id = await made(db_session, test_user)
    await service.start_draft(skill_id, test_user["id"], False, db_session)

    with pytest.raises(NotRollbackableError):
        await service.rollback(skill_id, 1, test_user["id"], False, db_session)
    with pytest.raises(NotRollbackableError):
        await service.rollback(skill_id, 2, test_user["id"], False, db_session)
    with pytest.raises(SkillVersionNotFoundError):
        await service.rollback(skill_id, 9, test_user["id"], False, db_session)


async def test_versions_are_never_deleted_not_even_with_the_skill(db_session: AsyncSession, test_user: dict) -> None:
    skill_id = await made(db_session, test_user)
    await service.start_draft(skill_id, test_user["id"], False, db_session)

    await service.remove(skill_id, test_user["id"], False, db_session)

    versions = (await db_session.execute(select(SkillVersion).where(SkillVersion.skill_id == skill_id))).scalars().all()
    skill = await db_session.get(Skill, skill_id)
    assert len(versions) == 2
    assert skill is not None and skill.is_deleted
    assert (await db_session.execute(select(SkillBinding))).scalars().all() == []
    assert await service.list_visible(test_user["id"], False, db_session) == []
    with pytest.raises(SkillNotFoundError):
        await service.get_visible(skill_id, test_user["id"], False, db_session)


async def test_file_modes_and_bytes_round_trip(db_session: AsyncSession, test_user: dict) -> None:
    data = bytes(range(256))
    skill_id = await made(
        db_session, test_user, files=[_file("scripts/run.sh", b"#!/bin/sh\n", 0o755), _file("data/blob.bin", data, 0o600)]
    )

    version = await service.get_version(skill_id, 1, test_user["id"], False, db_session)
    stored = await service.get_file(skill_id, 1, "data/blob.bin", test_user["id"], False, db_session)

    assert [(f.path, f.mode, f.size) for f in version.files] == [
        ("data/blob.bin", 0o600, 256),
        ("scripts/run.sh", 0o755, 10),
    ]
    assert stored.content == data and stored.sha256 == sha256_hex(data)
    with pytest.raises(SkillFileNotFoundError):
        await service.get_file(skill_id, 1, "nope.txt", test_user["id"], False, db_session)


async def test_replacing_the_files_of_a_draft_replaces_the_whole_set(db_session: AsyncSession, test_user: dict) -> None:
    skill = await service.create(_skill(files=[_file("a.sh"), _file("b.sh")]), test_user["id"], False, db_session)

    edited = await service.edit_draft(skill.id, DraftUpdate(files=[_file("c.sh")]), test_user["id"], False, db_session)

    assert [f.path for f in edited.files] == ["c.sh"]
    count = (await db_session.execute(select(SkillFile))).scalars().all()
    assert len(count) == 1


@pytest.mark.parametrize("path", ["../escape.sh", "a/../b", "/abs.sh", "a\\b.sh", "a//b.sh", "./a.sh", "a/.", "a/b$.sh"])
async def test_a_path_that_could_leave_the_directory_is_refused(db_session: AsyncSession, test_user: dict, path: str) -> None:
    with pytest.raises(InvalidSkillPathError):
        await service.create(_skill(files=[_file(path)]), test_user["id"], False, db_session)

    assert (await db_session.execute(select(Skill))).scalars().all() == []


def test_an_empty_or_overlong_path_is_refused_by_the_request_schema() -> None:
    with pytest.raises(ValidationError):
        _file("")
    with pytest.raises(ValidationError):
        _file("x" * 501)
    with pytest.raises(ValidationError):
        _file("a/\x00b")
    for path in ("", "x" * 501):
        with pytest.raises(InvalidSkillPathError):
            clean_path(path)


def test_a_path_inside_the_directory_is_kept() -> None:
    assert clean_path("scripts/run.sh") == "scripts/run.sh"
    assert clean_path("a b/c-d_e.f") == "a b/c-d_e.f"


async def test_the_same_path_twice_is_refused(db_session: AsyncSession, test_user: dict) -> None:
    with pytest.raises(InvalidSkillPathError):
        await service.create(_skill(files=[_file("a.sh"), _file("a.sh")]), test_user["id"], False, db_session)


async def test_a_file_past_one_mib_is_refused_and_exactly_one_mib_is_kept(db_session: AsyncSession, test_user: dict) -> None:
    with pytest.raises(SkillTooLargeError):
        await service.create(_skill(files=[_file("big.bin", b"x" * (MAX_FILE_BYTES + 1))]), test_user["id"], False, db_session)

    skill = await service.create(_skill(files=[_file("ok.bin", b"x" * MAX_FILE_BYTES)]), test_user["id"], False, db_session)

    assert skill.id is not None
    assert len((await db_session.execute(select(SkillFile))).scalars().all()) == 1


async def test_a_version_past_ten_mib_is_refused(db_session: AsyncSession, test_user: dict) -> None:
    files = [_file(f"f{i}.bin", b"x" * MAX_FILE_BYTES) for i in range(10)]

    with pytest.raises(SkillTooLargeError):
        await service.create(_skill(files=files), test_user["id"], False, db_session)
    with pytest.raises(SkillTooLargeError):
        await service.create(
            _skill(files=[*files[:9], _file("one.bin", b"z")], content="y" * MAX_FILE_BYTES),
            test_user["id"],
            False,
            db_session,
        )


async def test_an_edit_that_pushes_a_draft_past_ten_mib_is_refused_and_changes_nothing(
    db_session: AsyncSession, test_user: dict
) -> None:
    files = [*[_file(f"f{i}.bin", b"x" * MAX_FILE_BYTES) for i in range(9)], _file("small.bin", b"s" * 100)]
    skill = await service.create(_skill(content="short", files=files), test_user["id"], False, db_session)

    with pytest.raises(SkillTooLargeError):
        await service.edit_draft(skill.id, DraftUpdate(content="y" * MAX_FILE_BYTES), test_user["id"], False, db_session)

    version = await service.get_version(skill.id, 1, test_user["id"], False, db_session)
    assert version.content == "short"


async def test_the_same_name_twice_in_one_scope_is_refused(db_session: AsyncSession, test_user: dict) -> None:
    await service.create(_skill(), test_user["id"], False, db_session)

    with pytest.raises(SkillNameTakenError):
        await service.create(_skill(), test_user["id"], False, db_session)

    assert len((await db_session.execute(select(Skill))).scalars().all()) == 1


async def test_two_accounts_may_each_hold_the_same_name(db_session: AsyncSession, test_user: dict, test_user_2: dict) -> None:
    await service.create(_skill(), test_user["id"], False, db_session)
    await service.create(_skill(), test_user_2["id"], False, db_session)

    assert len((await db_session.execute(select(SkillBinding))).scalars().all()) == 2


async def test_a_rename_follows_into_bindings_and_a_taken_name_is_refused(db_session: AsyncSession, test_user: dict) -> None:
    await service.create(_skill(name="taken"), test_user["id"], False, db_session)
    skill = await service.create(_skill(name="mine"), test_user["id"], False, db_session)

    renamed = await service.rename(skill.id, SkillUpdate(name="other"), test_user["id"], False, db_session)
    assert [b.name for b in renamed.bindings] == ["other"]

    with pytest.raises(SkillNameTakenError):
        await service.rename(skill.id, SkillUpdate(name="taken"), test_user["id"], False, db_session)
    row = await db_session.get(Skill, skill.id)
    assert row is not None
    await db_session.refresh(row)
    assert row.name == "other"


async def test_an_ordinary_account_cannot_create_a_global_skill(db_session: AsyncSession, test_user: dict) -> None:
    with pytest.raises(GlobalSkillAdminOnlyError):
        await service.create(_skill(scope="global"), test_user["id"], False, db_session)

    assert (await db_session.execute(select(Skill))).scalars().all() == []


async def test_an_administrator_creates_a_global_skill_everybody_sees(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    skill = await service.create(_skill(scope="global"), test_user["id"], True, db_session)

    seen = await service.list_visible(test_user_2["id"], False, db_session)

    assert [s.id for s in seen] == [skill.id]
    assert seen[0].has_draft is False


async def test_somebody_elses_user_scope_skill_is_not_found(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    skill_id = await made(db_session, test_user)

    assert await service.list_visible(test_user_2["id"], False, db_session) == []
    with pytest.raises(SkillNotFoundError):
        await service.get_visible(skill_id, test_user_2["id"], False, db_session)
    with pytest.raises(SkillNotFoundError):
        await service.start_draft(skill_id, test_user_2["id"], False, db_session)


async def test_who_sees_a_global_skill_cannot_change_it_but_an_administrator_can(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    skill = await service.create(_skill(scope="global"), test_user["id"], True, db_session)

    for call in (
        service.start_draft(skill.id, test_user_2["id"], False, db_session),
        service.publish(skill.id, test_user_2["id"], False, db_session),
        service.edit_draft(skill.id, DraftUpdate(content="x"), test_user_2["id"], False, db_session),
        service.rename(skill.id, SkillUpdate(name="x"), test_user_2["id"], False, db_session),
        service.remove(skill.id, test_user_2["id"], False, db_session),
        service.rollback(skill.id, 1, test_user_2["id"], False, db_session),
    ):
        with pytest.raises(NotAllowedToChangeSkillError):
            await call

    published = await service.publish(skill.id, test_user_2["id"], True, db_session)
    assert published.status == "published"


async def test_a_draft_is_hidden_from_somebody_who_may_not_change_the_skill(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    skill = await service.create(_skill(scope="global"), test_user["id"], True, db_session)

    assert await service.list_versions(skill.id, test_user_2["id"], False, db_session) == []
    with pytest.raises(SkillVersionNotFoundError):
        await service.get_version(skill.id, 1, test_user_2["id"], False, db_session)
    assert len(await service.list_versions(skill.id, test_user["id"], True, db_session)) == 1


async def test_a_second_binding_and_its_rules(db_session: AsyncSession, test_user: dict, test_user_2: dict) -> None:
    skill_id = await made(db_session, test_user)

    with pytest.raises(GlobalSkillAdminOnlyError):
        await service.bind(skill_id, SkillBindingCreate(scope="global"), test_user["id"], False, db_session)
    with pytest.raises(SkillNameTakenError):
        await service.bind(skill_id, SkillBindingCreate(scope="user"), test_user["id"], False, db_session)

    bound = await service.bind(skill_id, SkillBindingCreate(scope="global"), test_user["id"], True, db_session)
    assert sorted(b.scope for b in bound.bindings) == ["global", "user"]


async def test_binding_switch_and_unbind_follow_scope_rules(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    skill = await service.create(_skill(scope="global"), test_user["id"], True, db_session)
    global_binding = skill.bindings[0].id
    mine = await service.create(_skill(name="mine"), test_user["id"], False, db_session)
    own_binding = mine.bindings[0].id

    off = await service.switch(own_binding, SkillBindingUpdate(enabled=False), test_user["id"], False, db_session)
    assert off.enabled is False
    with pytest.raises(GlobalSkillAdminOnlyError):
        await service.switch(global_binding, SkillBindingUpdate(enabled=False), test_user_2["id"], False, db_session)
    with pytest.raises(GlobalSkillAdminOnlyError):
        await service.unbind(global_binding, test_user_2["id"], False, db_session)
    with pytest.raises(SkillBindingNotFoundError):
        await service.switch(own_binding, SkillBindingUpdate(enabled=True), test_user_2["id"], False, db_session)
    with pytest.raises(SkillBindingNotFoundError):
        await service.unbind(999_999, test_user["id"], False, db_session)

    await service.unbind(own_binding, test_user["id"], False, db_session)
    assert (await db_session.get(Skill, mine.id)) is not None


def test_project_scope_is_refused_by_the_request_schema_and_by_the_policy() -> None:
    with pytest.raises(ValidationError):
        SkillCreate(name="x", content="y", scope="project")
    with pytest.raises(ValidationError):
        SkillBindingCreate(scope="project")
    with pytest.raises(ProjectScopeNotOpenError):
        policy.require_binding_write("project", True)


def test_a_scoped_credential_is_refused_for_writes() -> None:
    policy.require_unscoped(False)
    with pytest.raises(ScopedCredentialRefusedError):
        policy.require_unscoped(True)


async def test_resolution_takes_enabled_published_skills_and_the_users_own_wins(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    glob = await service.create(
        _skill(name="shared", content="global body", scope="global"), test_user_2["id"], True, db_session
    )
    await service.publish(glob.id, test_user_2["id"], True, db_session)
    own = await made(db_session, test_user, name="shared", content="own body", files=[_file("run.sh")])
    await made(db_session, test_user, name="extra", content="extra body")
    await made(db_session, test_user_2, name="theirs")
    await made(db_session, test_user, publish=False, name="draft-only")
    switched_off = await service.create(_skill(name="off", enabled=False), test_user["id"], False, db_session)
    await service.publish(switched_off.id, test_user["id"], False, db_session)

    resolved = await resolve_for_session(db_session, test_user["id"])

    assert [(r.name, r.scope, r.content) for r in resolved] == [
        ("extra", "user", "extra body"),
        ("shared", "user", "own body"),
    ]
    shared = resolved[1]
    assert shared.skill_id == own and shared.content_hash == content_hash("own body")
    assert [(f.path, f.mode, f.sha256) for f in shared.files] == [("run.sh", 0o755, sha256_hex(b"echo hi\n"))]
    other = await resolve_for_session(db_session, test_user_2["id"])
    assert [(r.name, r.scope) for r in other] == [("shared", "global"), ("theirs", "user")]


async def test_resolution_follows_the_published_version_after_a_rollback(db_session: AsyncSession, test_user: dict) -> None:
    skill_id = await made(db_session, test_user, content="v1 body")
    await service.start_draft(skill_id, test_user["id"], False, db_session)
    await service.edit_draft(skill_id, DraftUpdate(content="v2 body"), test_user["id"], False, db_session)
    await service.publish(skill_id, test_user["id"], False, db_session)
    assert [r.content for r in await resolve_for_session(db_session, test_user["id"])] == ["v2 body"]

    await service.rollback(skill_id, 1, test_user["id"], False, db_session)

    resolved = await resolve_for_session(db_session, test_user["id"])
    assert [(r.content, r.version) for r in resolved] == [("v1 body", 1)]


async def test_a_deleted_skill_is_not_resolved(db_session: AsyncSession, test_user: dict) -> None:
    skill_id = await made(db_session, test_user)
    await service.remove(skill_id, test_user["id"], False, db_session)

    assert await resolve_for_session(db_session, test_user["id"]) == []
