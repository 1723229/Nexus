import pytest
from httpx import AsyncClient

pytestmark = pytest.mark.asyncio


async def test_member_can_create_team_and_project(auth_client: AsyncClient):
    team = await auth_client.post("/api/teams/", json={"name": "Platform", "description": "Core"})
    assert team.status_code == 201
    team_id = team.json()["id"]

    project = await auth_client.post(
        "/api/projects/",
        json={"team_id": team_id, "name": "Console", "description": "First project"},
    )
    assert project.status_code == 201
    assert project.json()["team_id"] == team_id


async def test_anonymous_cannot_list_teams(client: AsyncClient):
    response = await client.get("/api/teams/")

    assert response.status_code == 401
