"""The platform schedule tools offered to an interactive, private conversation."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from hmac import compare_digest
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import APIRouter
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy import select
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from ...infrastructure.config.settings import settings
from ...infrastructure.database.session import local_session
from ..common.exceptions import DomainError
from ..conversation.models import Conversation
from ..gateway.keys import schedule_key
from ..user.models import User
from .schemas import ScheduleCreate, ScheduleExecutionRead, ScheduleRead, ScheduleUpdate
from .service import ScheduleService

PATH = "/api/schedules/agent-tools"
NAME = "nexus-platform-schedules"
server = MCPServer(NAME, instructions="Use these tools for Nexus scheduled tasks shown on the Automations page.")
jobs = ScheduleService()


def connection(base: str, master: str, cid: str) -> dict:
    return {
        "url": base.rstrip("/") + PATH,
        "transport": "streamable-http",
        "headers": {"Authorization": f"Bearer {cid}.{schedule_key(master, cid)}"},
    }


def _conversation(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    scheme, _, token = auth.partition(" ")
    cid, _, key = token.partition(".")
    try:
        if str(UUID(cid)) != cid or scheme.lower() != "bearer":
            return None
    except ValueError:
        return None
    return cid if compare_digest(key.encode(), schedule_key(settings.SECRET_KEY, cid).encode()) else None


@asynccontextmanager
async def _owner(ctx: Context):
    request = ctx.request_context.request
    cid = _conversation(request) if isinstance(request, Request) else None
    async with local_session() as db:
        # Moving or deleting the conversation revokes access. Serialize that change with a tool mutation.
        owner = await db.scalar(
            select(Conversation.owner_id)
            .join(User, User.id == Conversation.owner_id)
            .where(
                Conversation.id == cid,
                Conversation.is_deleted.is_(False),
                Conversation.project_id.is_(None),
                Conversation.injected["schedule_tools"].as_boolean().is_(True),
                User.is_deleted.is_(False),
            )
            .with_for_update(of=Conversation)
        )
        if owner is None:
            raise ToolError("Platform schedules are unavailable in this conversation.")
        try:
            yield db, owner
        except DomainError as error:
            raise ToolError(error.public_detail or "The scheduled task operation failed.") from error


@server.tool()
async def list_schedules(ctx: Context) -> list[ScheduleRead]:
    """List the signed-in user's Nexus Automations, including paused tasks and their IDs."""
    async with _owner(ctx) as (db, owner):
        return await jobs.list_mine(owner, db)


@server.tool()
async def create_schedule(task: ScheduleCreate, ctx: Context) -> ScheduleRead:
    """Create a Nexus Automation. Supply a unique name, five-field cron, prompt, and IANA timezone."""
    async with _owner(ctx) as (db, owner):
        return await jobs.create(task, owner, db)


@server.tool()
async def update_schedule(job_id: int, changes: ScheduleUpdate, ctx: Context) -> ScheduleRead:
    """Edit a Nexus Automation by ID. Set enabled to false to pause or true to resume."""
    async with _owner(ctx) as (db, owner):
        return await jobs.change(job_id, changes, owner, db)


@server.tool()
async def delete_schedule(job_id: int, ctx: Context) -> str:
    """Delete the selected Nexus Automation by ID."""
    async with _owner(ctx) as (db, owner):
        await jobs.remove(job_id, owner, db)
        return "Deleted"


@server.tool()
async def run_schedule(job_id: int, ctx: Context) -> ScheduleExecutionRead:
    """Queue one immediate run of this Nexus Automation."""
    async with _owner(ctx) as (db, owner):
        return await jobs.run_now(job_id, owner, db)


@server.tool()
async def schedule_history(job_id: int, ctx: Context) -> list[ScheduleExecutionRead]:
    """List recent runs of a Nexus Automation, including errors and result conversation IDs."""
    async with _owner(ctx) as (db, owner):
        return await jobs.executions(job_id, owner, db)


class _Endpoint:
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if _conversation(Request(scope)) is None:
            await Response(status_code=401)(scope, receive, send)
            return
        await scope["app"].state.schedule_mcp(scope, receive, send)


@asynccontextmanager
async def _lifespan(app) -> AsyncIterator[None]:
    host = urlsplit(settings.SANDBOX_PLATFORM_API_URL).netloc
    mcp = server.streamable_http_app(
        streamable_http_path=PATH,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=[host] if host else []),
    )
    async with mcp.router.lifespan_context(mcp):
        app.state.schedule_mcp = mcp
        yield


router = APIRouter(lifespan=_lifespan)
router.routes.append(Route(PATH, _Endpoint(), methods=["GET", "POST", "DELETE"]))
