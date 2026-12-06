"""Members see the effective model without administration metadata or credentials."""

from tests.model_routing import seed_selection


async def test_model_status_is_account_scoped_and_secret_free(live):
    owner = await live.signed_in("owner")
    other = await live.signed_in("other")
    route = "/api/model-routes/effective"
    assert (await owner.get(route)).json() == {"source": "none", "model": None}
    async with live.sessions() as db:
        await seed_selection(db, live.users["owner"], "gateway-e2e-secret-key-of-at-least-32-bytes")
    assert (await owner.get(route)).json() == {"source": "personal", "model": "test-model"}
    assert (await other.get(route)).json() == {"source": "none", "model": None}
