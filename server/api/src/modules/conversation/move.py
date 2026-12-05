"""Change the sharing boundary only after the old runtime has stopped."""

from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..common.exceptions import ResourceExistsError
from ..model.personal import user_dir
from ..project.policy import lock_projects, requiring
from ..sandbox.driver import SandboxDriver
from ..sandbox.models import ACTIVE_STATES, SandboxInstance
from .exceptions import ConversationNotFoundError, ProjectMemoryMountConflictError
from .launch import project_memory_dir, session_dirs
from .models import Conversation
from .recovery import has_memory_mount
from .runtime import stop_runtime
from .schemas import ConversationMove


async def move(
    db: AsyncSession, cid: str, owner: int, payload: ConversationMove, driver: Callable[[], SandboxDriver], data_dir: str
) -> None:
    async def owned() -> Conversation:
        row = await db.scalar(
            select(Conversation)
            .where(Conversation.id == cid, Conversation.owner_id == owner, Conversation.is_deleted.is_(False))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            raise ConversationNotFoundError()
        if row.project_id not in (payload.from_project_id, payload.project_id):
            raise ResourceExistsError("The conversation has moved. Refresh and try again.")
        project_ids = {p for p in (row.project_id, payload.project_id) if p is not None}
        if project_ids:
            archived = await lock_projects(db, project_ids)
            for project_id in sorted(project_ids):
                if project_id == payload.project_id or project_id not in archived:
                    await requiring(db, project_id, owner, "member", lock_role=True)
        return row

    row = await owned()
    if row.project_id == payload.project_id:
        return
    active = select(SandboxInstance.id).where(SandboxInstance.conversation_id == cid, SandboxInstance.state.in_(ACTIVE_STATES))
    if await db.scalar(active) is not None:
        await stop_runtime(db, cid, owner, driver())
        row = await owned()
        if row.project_id == payload.project_id:
            return
        if await db.scalar(active) is not None:
            raise ResourceExistsError("The sandbox is active again. Retry the move.")
    if has_memory_mount(row, data_dir):
        dirs = session_dirs(data_dir, cid)
        if payload.project_id is None:
            memory = user_dir(data_dir, owner) / "memory"
        else:
            mount = dirs.project_memory_mount
            if (
                mount.parent.is_symlink()
                or (mount.parent.exists() and not mount.parent.is_dir())
                or mount.is_symlink()
                or (mount.exists() and (not mount.is_dir() or any(mount.iterdir())))
            ):
                raise ProjectMemoryMountConflictError()
            mount.mkdir(parents=True, exist_ok=True)
            memory = project_memory_dir(data_dir, payload.project_id)
        memory.mkdir(parents=True, exist_ok=True)
        memory.chmod(0o777)
    row.project_id = payload.project_id
    row.injected = {**row.injected, "schedule_tools": False}
    row.updated_at = datetime.now(UTC)
    await db.commit()
