"""The personal override falls back only after an explicit release."""

from src.modules.model.models import ExecutionPolicy
from src.modules.model.routing import choose
from tests.model_routing import seed_selection


async def test_an_incompatible_personal_route_never_uses_platform_credentials(db_session, test_user):
    own = await seed_selection(db_session, test_user["id"], "test-master")
    shared = await seed_selection(db_session, None, "test-master")
    shared.provider.protocol = "openai-responses"
    shared.route.tested_executor = "codex"
    global_policy = await db_session.get(ExecutionPolicy, "global")
    global_policy.executor_id = "codex"
    await db_session.commit()
    assert await choose(db_session, test_user["id"]) is None
    selected = await choose(db_session, test_user["id"] + 1)
    assert selected is not None and selected.route.id == shared.route.id
    assert own.route.id != shared.route.id
