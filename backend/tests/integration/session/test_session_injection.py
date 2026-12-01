"""Injection on the real test-stack PostgreSQL: the skills a conversation's session is given."""

import json
from typing import NamedTuple
from uuid import uuid4

import pytest
from crudauth import get_password_hash
from sqlalchemy import select

from src.infrastructure.object_storage import MemoryObjectStorage
from src.modules.agent.models import AgentDefinition, AgentVersion
from src.modules.conversation.models import Conversation
from src.modules.project.models import Project, ProjectMember
from src.modules.session.injection import load_injection, selected_skill_ids
from src.modules.skill.lifecycle import SkillState
from src.modules.skill.models import Skill, SkillVersion
from src.modules.skill.schemas import NativeSkillUpdate, SkillCreate, SkillEvaluationCreate, SkillEvolutionCreate
from src.modules.skill.service import SkillService
from src.modules.team.models import Team
from src.modules.user.models import User

PUBLISHED, DRAFT = SkillState.PUBLISHED.value, SkillState.DRAFT.value


class World(NamedTuple):
    user_id: int
    project_id: int


async def add_user(session_factory) -> int:
    tag = uuid4().hex[:12]
    async with session_factory() as db:
        user = User(
            name="Injection User",
            username="user-" + tag,
            email=tag + "@example.com",
            hashed_password=get_password_hash("Password123!"),
        )
        db.add(user)
        await db.commit()
        return user.id


@pytest.fixture
async def world(session_factory) -> World:
    user_id = await add_user(session_factory)
    tag = uuid4().hex[:12]
    async with session_factory() as db:
        team = Team(name="team-" + tag, created_by=user_id)
        db.add(team)
        await db.flush()
        project = Project(team_id=team.id, name="project-" + tag, created_by=user_id)
        db.add(project)
        await db.flush()
        db.add(ProjectMember(project_id=project.id, user_id=user_id, role="owner"))
        await db.commit()
        return World(user_id, project.id)


async def add_skill(session_factory, user_id: int, name: str, *versions: tuple[int, str]) -> int:
    """A skill with the given (version, state) pairs."""
    async with session_factory() as db:
        skill = Skill(created_by=user_id, name=name)
        db.add(skill)
        await db.flush()
        for number, state in versions:
            db.add(SkillVersion(skill_id=skill.id, version=number, content=f"{name} v{number}", state=state))
        await db.commit()
        return skill.id


async def add_agent(session_factory, user_id: int, config: dict, *, published: bool = True) -> int:
    async with session_factory() as db:
        agent = AgentDefinition(created_by=user_id, name="agent-" + uuid4().hex[:8], provider="mock")
        db.add(agent)
        await db.flush()
        db.add(AgentVersion(agent_id=agent.id, version=1, config_json=json.dumps(config), published=published))
        await db.commit()
        return agent.id


async def converse(session_factory, world: World, agent_id: int | None = None) -> Conversation:
    async with session_factory() as db:
        conversation = Conversation(
            project_id=world.project_id, created_by=world.user_id, title="injection", agent_id=agent_id, provider="mock"
        )
        db.add(conversation)
        await db.commit()
        return conversation


async def inject(session_factory, conversation: Conversation):
    async with session_factory() as db:
        return await load_injection(db, conversation)


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ({}, set()),
        ({"skills": [1, 2]}, set()),
        ({"skills_enabled": False, "skills": [1]}, set()),
        ({"skills_enabled": True}, set()),
        ({"skills_enabled": True, "skills": []}, set()),
        ({"skills_enabled": True, "skills": "all"}, set()),
        ({"skills_enabled": True, "skills": [3, "skill_4", "5", 0, -1, "x", "²", "skill_"]}, {3, 4, 5}),
    ],
)
def test_an_agent_selects_exactly_the_skills_it_lists(config, expected):
    assert selected_skill_ids(config) == expected


async def test_a_conversation_without_an_agent_is_given_no_skills(session_factory, world):
    await add_skill(session_factory, world.user_id, "review", (1, PUBLISHED))

    given = await inject(session_factory, await converse(session_factory, world))

    assert given.skills == ()


async def test_skills_enabled_with_an_empty_list_is_zero_skills_though_the_user_has_published_ones(session_factory, world):
    await add_skill(session_factory, world.user_id, "review", (1, PUBLISHED))
    agent = await add_agent(session_factory, world.user_id, {"skills_enabled": True, "skills": []})

    given = await inject(session_factory, await converse(session_factory, world, agent))

    assert given.skills == ()


async def test_only_listed_skills_come_in_each_at_its_latest_published_version(session_factory, world):
    listed = await add_skill(session_factory, world.user_id, "review", (1, PUBLISHED), (2, PUBLISHED), (3, DRAFT))
    await add_skill(session_factory, world.user_id, "other", (1, PUBLISHED))
    agent = await add_agent(session_factory, world.user_id, {"skills_enabled": True, "skills": [f"skill_{listed}"]})

    given = await inject(session_factory, await converse(session_factory, world, agent))

    assert [(s.skill_id, s.version, s.doc.name, s.doc.content) for s in given.skills] == [(listed, 2, "review", "review v2")]
    assert [doc.name for doc in given.docs] == ["review"]


async def test_a_listed_skill_with_no_published_version_is_left_out(session_factory, world):
    draft_only = await add_skill(session_factory, world.user_id, "draft", (1, DRAFT))
    agent = await add_agent(session_factory, world.user_id, {"skills_enabled": True, "skills": [draft_only]})

    given = await inject(session_factory, await converse(session_factory, world, agent))

    assert given.skills == ()


async def test_a_skill_of_another_user_is_never_loaded_even_when_the_agent_lists_it(session_factory, world):
    stranger = await add_user(session_factory)
    theirs = await add_skill(session_factory, stranger, "theirs", (1, PUBLISHED))
    agent = await add_agent(session_factory, world.user_id, {"skills_enabled": True, "skills": [theirs]})

    given = await inject(session_factory, await converse(session_factory, world, agent))

    assert given.skills == ()


async def test_skills_with_one_name_stay_apart_in_the_catalog(session_factory, world):
    first = await add_skill(session_factory, world.user_id, "review", (1, PUBLISHED))
    second = await add_skill(session_factory, world.user_id, "review", (1, PUBLISHED))
    agent = await add_agent(session_factory, world.user_id, {"skills_enabled": True, "skills": [first, second]})

    given = await inject(session_factory, await converse(session_factory, world, agent))

    names = [doc.name for doc in given.docs]
    assert names == ["review", f"review ({second})"]


async def test_an_agent_with_no_published_version_selects_nothing(session_factory, world):
    skill = await add_skill(session_factory, world.user_id, "review", (1, PUBLISHED))
    agent = await add_agent(session_factory, world.user_id, {"skills_enabled": True, "skills": [skill]}, published=False)

    given = await inject(session_factory, await converse(session_factory, world, agent))

    assert given.skills == ()


# What the chat client saves is live at once: the client has no step in which a version is scored and published.


async def _saved(session_factory, world: World, *bodies: str) -> tuple[int, list[SkillVersion]]:
    """A skill created and then edited through the service, as the chat client does; its id and its versions."""

    service = SkillService(MemoryObjectStorage())
    async with session_factory() as db:
        skill, _ = await service.create(SkillCreate(name="saved-" + uuid4().hex[:6], content=bodies[0]), world.user_id, db)
    for body in bodies[1:]:
        async with session_factory() as db:
            await service.update_native(skill.id, NativeSkillUpdate(body=body), world.user_id, db)
    async with session_factory() as db:
        versions = list(
            await db.scalars(select(SkillVersion).where(SkillVersion.skill_id == skill.id).order_by(SkillVersion.version))
        )
    return skill.id, versions


async def test_a_skill_saved_by_its_owner_is_given_to_the_session_at_once(session_factory, world):
    skill_id, versions = await _saved(session_factory, world, "Say PINEAPPLE")
    agent = await add_agent(session_factory, world.user_id, {"skills_enabled": True, "skills": [f"skill_{skill_id}"]})

    given = await inject(session_factory, await converse(session_factory, world, agent))

    assert [v.state for v in versions] == [PUBLISHED]
    assert [(s.skill_id, s.version, s.doc.content) for s in given.skills] == [(skill_id, 1, "Say PINEAPPLE")]


async def test_saving_again_replaces_the_live_version_and_archives_the_old_one(session_factory, world):
    skill_id, versions = await _saved(session_factory, world, "first", "second", "third")
    agent = await add_agent(session_factory, world.user_id, {"skills_enabled": True, "skills": [skill_id]})

    given = await inject(session_factory, await converse(session_factory, world, agent))

    assert [(v.version, v.state) for v in versions] == [(1, "archived"), (2, "archived"), (3, PUBLISHED)]
    assert [(s.version, s.doc.content) for s in given.skills] == [(3, "third")]


async def test_uploading_skill_md_saves_a_live_version_too(session_factory, world):

    skill_id, _ = await _saved(session_factory, world, "typed")
    async with session_factory() as db:
        await SkillService(MemoryObjectStorage()).upload_file(
            skill_id, "SKILL.md", "SKILL.md", "text/markdown", b"uploaded", world.user_id, db
        )
    async with session_factory() as db:
        states = list(
            await db.scalars(select(SkillVersion.state).where(SkillVersion.skill_id == skill_id).order_by(SkillVersion.version))
        )
    agent = await add_agent(session_factory, world.user_id, {"skills_enabled": True, "skills": [skill_id]})

    given = await inject(session_factory, await converse(session_factory, world, agent))

    assert states == ["archived", PUBLISHED]
    assert [s.doc.content for s in given.skills] == ["uploaded"]


async def test_a_proposed_version_stays_a_draft_and_is_not_given_until_it_is_evaluated_and_published(session_factory, world):

    skill_id, versions = await _saved(session_factory, world, "live")
    service = SkillService(MemoryObjectStorage())
    async with session_factory() as db:
        proposed = await service.evolve(
            versions[0].id, SkillEvolutionCreate(content="proposed", reason="better"), world.user_id, db
        )
    agent = await add_agent(session_factory, world.user_id, {"skills_enabled": True, "skills": [skill_id]})
    conversation = await converse(session_factory, world, agent)

    before = await inject(session_factory, conversation)
    async with session_factory() as db:
        await service.evaluate(proposed.id, SkillEvaluationCreate(score=90, feedback="ok"), world.user_id, db)
        await service.publish(proposed.id, world.user_id, db)
    after = await inject(session_factory, conversation)
    async with session_factory() as db:
        states = list(
            await db.scalars(select(SkillVersion.state).where(SkillVersion.skill_id == skill_id).order_by(SkillVersion.version))
        )

    assert [(s.version, s.doc.content) for s in before.skills] == [(1, "live")]
    assert [(s.version, s.doc.content) for s in after.skills] == [(2, "proposed")]
    assert states == ["archived", PUBLISHED]
