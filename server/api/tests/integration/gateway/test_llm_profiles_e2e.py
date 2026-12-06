"""Profile and credential storage endpoints are private to sandbox engines."""


async def test_engine_configuration_endpoints_are_unreachable_through_the_platform(live):
    member = await live.signed_in("member")
    for path in ("profiles", "meta-profiles", "agent-profiles", "provider-connections", "settings/secrets", "acp/models"):
        assert (await member.get(f"/api/{path}")).status_code == 404
        assert (await member.post(f"/api/{path}", json={})).status_code == 404
