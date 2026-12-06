"""Starting the conversation a scheduled run stands for, as the account that owns the task.

It goes through the same function a person's new conversation does, so the account's own model key, skills,
servers and limits all apply. The prompt is then sent to the new conversation's engine, which starts the run.
A task may only use up to half of the host's sandboxes, so a busy schedule cannot take the room people need.
"""

import httpx
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import settings
from ..conversation.creation import Provisioning, create
from ..conversation.deletion import retire
from ..conversation.exceptions import SandboxLimitReachedError
from ..conversation.models import Conversation
from ..conversation.schemas import ConversationCreate
from ..gateway.keys import session_key
from ..model.routing import lock as lock_routing
from ..model.routing import pin_available
from ..sandbox.driver import SandboxDriver
from ..sandbox.models import InstanceState, SandboxInstance
from .models import ScheduleJob
from .poller import LaunchAccessError, TransientLaunchError, require_launch_access

SEND_TIMEOUT_SECONDS = 30

TITLE_TAG = "automationname"
ID_TAG = "automationid"


def provisioning() -> Provisioning:
    """What a scheduled start may use: the host's limits, with the sandbox cap halved."""
    return Provisioning(
        image=settings.SANDBOX_IMAGE,
        data_dir=settings.SANDBOX_DATA_DIR,
        master_key=settings.SECRET_KEY,
        max_live=max(1, settings.SANDBOX_MAX_LIVE // 2),
        max_per_user=settings.SANDBOX_MAX_PER_USER,
    )


def message_body(prompt: str) -> dict[str, object]:
    """The engine's request that saves a user message and starts the run."""
    return {"role": "user", "content": [{"type": "text", "text": prompt}], "run": True}


def make_launcher(*, driver: SandboxDriver, client: httpx.AsyncClient, config: Provisioning | None = None):
    """A launcher for ``poller.start_queued``: it makes the conversation, sends the prompt, answers the id."""
    held = config or provisioning()

    async def launch(db: AsyncSession, job: ScheduleJob) -> str:
        tags = {ID_TAG: str(job.id), TITLE_TAG: job.name[:200]}
        payload = ConversationCreate(project_id=job.project_id, tags=tags)
        try:
            conversation_id = await create(db, job.owner_id, payload, driver=driver, config=held, client=client)
        except SandboxLimitReachedError as error:
            raise TransientLaunchError("No sandbox was free for this run.") from error

        found = await db.execute(
            select(SandboxInstance.endpoint, SandboxInstance.key_generation)
            .join(Conversation, Conversation.id == SandboxInstance.conversation_id)
            .where(
                Conversation.id == conversation_id,
                Conversation.owner_id == job.owner_id,
                Conversation.project_id == job.project_id,
                Conversation.is_deleted.is_(False),
                SandboxInstance.state == InstanceState.RUNNING.value,
            )
            # Match the move/delete order and keep the checked project through prompt dispatch.
            .with_for_update(of=Conversation)
        )
        row = found.first()
        if row is None or row.endpoint is None:
            raise RuntimeError("The scheduled conversation has no running sandbox in its original scope.")

        try:
            await require_launch_access(db, job, lock_project=True)
        except LaunchAccessError:
            await retire(db, conversation_id, driver=driver)
            raise
        await lock_routing(db)
        if not await pin_available(db, conversation_id):
            await retire(db, conversation_id, driver=driver)
            raise RuntimeError("The scheduled model credential was revoked before dispatch.")
        key = session_key(held.master_key, conversation_id, row.key_generation)
        sent = await client.post(
            f"{row.endpoint}/api/conversations/{conversation_id}/events",
            headers={"x-session-api-key": key},
            json=message_body(job.prompt),
            timeout=SEND_TIMEOUT_SECONDS,
        )
        if sent.status_code >= 300:
            raise RuntimeError(f"The engine answered {sent.status_code} to the prompt.")

        await db.execute(update(Conversation).where(Conversation.id == conversation_id).values(title=job.name[:200]))
        await db.commit()

        return conversation_id

    return launch
