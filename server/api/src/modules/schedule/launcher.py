"""Starting the conversation a scheduled run stands for, as the account that owns the task.

It goes through the same function a person's new conversation does, so the account's own model key, skills,
servers and limits all apply. The prompt is then sent to the new conversation's engine, which starts the run.
A task may only use up to half of the host's sandboxes, so a busy schedule cannot take the room people need.
"""

from uuid import NAMESPACE_URL, uuid5

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import settings
from ..conversation.creation import Provisioning, create
from ..conversation.deletion import retire
from ..conversation.exceptions import SandboxLimitReachedError
from ..conversation.models import Conversation
from ..conversation.runtime import provisioning
from ..conversation.schemas import ConversationCreate
from ..gateway.keys import session_key
from ..model.routing import lock as lock_routing
from ..model.routing import pin_available
from ..sandbox.driver import SandboxDriver
from ..sandbox.models import InstanceState, SandboxInstance
from .models import ScheduleExecution, ScheduleJob
from .poller import (
    DispatchUnconfirmedError,
    LaunchAccessError,
    LaunchCancelledError,
    Launcher,
    TransientLaunchError,
    launch_allowed,
    require_launch_access,
)

SEND_TIMEOUT_SECONDS = 30

TITLE_TAG = "automationname"
ID_TAG = "automationid"


def message_body(prompt: str, message_id: str) -> dict[str, object]:
    """The engine's request that saves a user message and starts the run."""
    return {
        "role": "user",
        "content": [{"type": "text", "text": prompt}],
        "run": True,
        "client_message_id": message_id,
    }


def make_launcher(*, driver: SandboxDriver, client: httpx.AsyncClient, config: Provisioning | None = None) -> Launcher:
    """Provision a conversation once, then send its prepared message idempotently."""

    master_key = config.master_key if config is not None else settings.SECRET_KEY

    async def launch(db: AsyncSession, job: ScheduleJob, execution: ScheduleExecution) -> str:
        recovering = execution.conversation_id is not None
        if execution.conversation_id is None:
            # Provisioning commits independently of the execution. Keep the original
            # prompt and title across that boundary, even if the transaction rolled back.
            owner_id, title, original_prompt = job.owner_id, job.name[:200], job.prompt
            held = config if config is not None else await provisioning(db, owner_id, driver=driver)
            payload = ConversationCreate(project_id=job.project_id, tags={ID_TAG: str(job.id), TITLE_TAG: title})
            try:
                conversation_id = await create(db, owner_id, payload, driver=driver, config=held, client=client, scheduled=True)
            except SandboxLimitReachedError as error:
                raise TransientLaunchError("No sandbox was free for this run.") from error
            conversation = await db.get(Conversation, conversation_id)
            if conversation is None:
                raise RuntimeError("The scheduled conversation was not saved.")
            await db.refresh(execution, with_for_update=True)
            conversation.title = title
            execution.conversation_id = conversation_id
            execution.dispatch_prompt = original_prompt
            await db.commit()

        conversation_id = execution.conversation_id
        prompt = execution.dispatch_prompt
        if conversation_id is None or prompt is None:
            raise RuntimeError("The scheduled message was not prepared.")
        # Keep the job and conversation in this scope through permission checks and send.
        await db.refresh(job, with_for_update=True)
        found = await db.execute(
            select(Conversation, SandboxInstance.endpoint, SandboxInstance.key_generation)
            .outerjoin(
                SandboxInstance,
                (SandboxInstance.conversation_id == Conversation.id) & (SandboxInstance.state == InstanceState.RUNNING.value),
            )
            .where(
                Conversation.id == conversation_id,
                Conversation.owner_id == job.owner_id,
                Conversation.project_id == job.project_id,
            )
            .with_for_update(of=Conversation)
            .execution_options(populate_existing=True)
        )
        row = found.first()
        if row is not None and row[0].is_deleted:
            raise LaunchCancelledError("The scheduled conversation was deleted before dispatch.")
        if row is None or row.endpoint is None:
            raise DispatchUnconfirmedError("The scheduled conversation's sandbox is unavailable during dispatch.")

        key = session_key(master_key, conversation_id, row.key_generation)
        headers = {"x-session-api-key": key}
        events = f"{row.endpoint}/api/conversations/{conversation_id}/events"
        message_id = str(uuid5(NAMESPACE_URL, f"nexus:schedule:{conversation_id}:{execution.id}"))
        if not await launch_allowed(db, job, execution):
            await retire(db, conversation_id, driver=driver)
            raise LaunchCancelledError("The schedule was stopped before dispatch.")
        try:
            await require_launch_access(db, job, lock_project=True)
        except LaunchAccessError:
            await retire(db, conversation_id, driver=driver)
            raise
        await lock_routing(db)
        if not await pin_available(db, conversation_id):
            await retire(db, conversation_id, driver=driver)
            raise RuntimeError("The scheduled model credential was revoked before dispatch.")
        try:
            sent = await client.post(
                events, headers=headers, json=message_body(prompt, message_id), timeout=SEND_TIMEOUT_SECONDS
            )
        except httpx.HTTPError as error:
            raise DispatchUnconfirmedError("The sandbox did not confirm the scheduled message.") from error
        if sent.status_code >= 500 or sent.status_code in (408, 429):
            raise DispatchUnconfirmedError(f"The sandbox did not confirm the scheduled message ({sent.status_code}).")
        if sent.status_code >= 300:
            raise RuntimeError(f"The engine answered {sent.status_code} to the prompt.")
        if recovering:
            # A pinned older engine may acknowledge a replay without starting the
            # saved turn. Keep the durable intent until the runtime confirms progress.
            try:
                info = await client.get(events.removesuffix("/events"), headers=headers, timeout=SEND_TIMEOUT_SECONDS)
                info.raise_for_status()
                status = info.json()["execution_status"]
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
                raise DispatchUnconfirmedError("The sandbox did not confirm the scheduled run.") from error
            if status not in ("running", "waiting_for_confirmation", "finished", "error", "stuck"):
                raise DispatchUnconfirmedError("The sandbox has not started the saved scheduled turn.")

        return conversation_id

    return launch
