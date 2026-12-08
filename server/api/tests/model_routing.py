"""Verified personal model route for integration tests that exercise conversation behavior."""

from datetime import UTC, datetime

from src.modules.conversation.exceptions import SandboxLimitReachedError
from src.modules.conversation.reservation import Identity, reserve
from src.modules.conversation.schemas import ConversationCreate
from src.modules.model.adapters import ADAPTERS
from src.modules.model.models import ExecutionPolicy, ModelProvider, ModelRoute
from src.modules.model.routing import Selection, choose, scope_key
from src.modules.model.sealing import seal


async def seed_selection(db, owner, master, *, model="test-model", key="test-key"):
    adapter = ADAPTERS["claude-code"]
    provider = ModelProvider(
        owner_id=owner,
        name="Test provider",
        protocol=adapter.protocol,
        base_url="http://127.0.0.1:9",
        api_key_ciphertext=seal(master, key),
    )
    db.add(provider)
    await db.flush()
    route = ModelRoute(
        provider_id=provider.id,
        model=model,
        tested_at=datetime.now(UTC),
        tested_provider_revision=provider.revision,
        tested_executor=adapter.id,
    )
    db.add(route)
    await db.flush()
    db.add(
        ExecutionPolicy(scope_key=scope_key(owner), active_route_id=route.id, executor_id=adapter.id if owner is None else None)
    )
    await db.commit()
    return Selection(route, provider, adapter, 1)


def selection_identity(selected) -> Identity:
    """What a reservation records, read while the route is still attached to a live session."""
    return Identity(agent_kind=selected.executor.id, model=selected.route.model, snapshot=selected.snapshot())


async def reserve_test_conversation(db, owner: int, request: ConversationCreate, **limits) -> str:
    selected = await choose(db, owner) or await seed_selection(db, owner, "reservation-test-master")
    reservation = await reserve(db, owner, request, identity=selection_identity(selected), **limits)
    if reservation.conversation_id is None:
        raise SandboxLimitReachedError()

    return reservation.conversation_id
