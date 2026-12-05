"""Tool router for Nexus SDK."""

import asyncio

from fastapi import APIRouter, Depends
from pydantic import BaseModel

# Same for ask_user, which the ask_user feature gives to new conversations.
import nexus.tools.ask_user  # noqa: E402, F401

# Registered only in the agent-server: these tools need a server to start a
# conversation on or to read the project from, so they are deliberately absent from
# get_default_tools().
import nexus.tools.child_conversation  # noqa: E402, F401

# Mention tools read this server's conversations, so they live here too.
import nexus.tools.conversation_mentions  # noqa: E402, F401

# Reactions and message edits work in any conversation; registering them here
# makes them available to agents this server runs.
import nexus.tools.message_edit  # noqa: E402, F401
import nexus.tools.reaction  # noqa: E402, F401
from nexus.agent_server.config import Config
from nexus.agent_server.dependencies import get_config
from nexus.agent_server.launch import configured_browser_available
from nexus.sdk.tool import BROWSER_TOOL_NAME
from nexus.sdk.tool.registry import (
    ToolCatalogEntry,
    list_registered_tools,
    list_tool_catalog,
)
from nexus.tools.preset.default import (
    register_builtins_agents,
    register_default_tools,
)


tool_router = APIRouter(prefix="/tools", tags=["Tools"])
register_default_tools(enable_browser=True)
register_builtins_agents(enable_browser=True)


# Tool listing
@tool_router.get("/")
async def list_available_tools() -> list[str]:
    """List all available tools."""
    tools = list_registered_tools()
    return tools


class ToolCatalogResponse(BaseModel):
    tools: list[ToolCatalogEntry]


@tool_router.get("/catalog")
async def get_tool_catalog(
    config: Config = Depends(get_config),
) -> ToolCatalogResponse:
    """List the tools this server offers for configuring an agent.

    Clients offer the ``user_selectable`` entries; ``usable`` says whether the
    runtime conversations run in can run the tool.
    """
    entries = await asyncio.to_thread(
        list_tool_catalog, check_usable=True
    )
    browser = configured_browser_available(config)
    if browser is not None:
        entries = [
            entry.model_copy(update={"usable": browser})
            if entry.name == BROWSER_TOOL_NAME
            else entry
            for entry in entries
        ]
    return ToolCatalogResponse(tools=entries)
