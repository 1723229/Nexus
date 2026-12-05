"""Sandbox dependencies and explicit runtime shutdown."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import settings
from ...infrastructure.sandbox.docker_driver import DockerSandboxDriver
from ..common.exceptions import ResourceExistsError
from ..gateway.access import authorize
from ..sandbox.driver import SandboxDriver
from ..sandbox.models import ACTIVE_STATES, InstanceState, SandboxInstance
from .creation import Provisioning
from .exceptions import ConversationNotFoundError, ReadOnlyConversationError
from .reaper import finish_stop

_driver: DockerSandboxDriver | None = None


def get_driver() -> DockerSandboxDriver:
    global _driver
    if _driver is None:
        _driver = DockerSandboxDriver(deployment=settings.SANDBOX_DEPLOYMENT, network=settings.SANDBOX_NETWORK or None)

    return _driver


def provisioning() -> Provisioning:
    return Provisioning(
        image=settings.SANDBOX_IMAGE,
        data_dir=settings.SANDBOX_DATA_DIR,
        master_key=settings.SECRET_KEY,
        max_live=settings.SANDBOX_MAX_LIVE,
        max_per_user=settings.SANDBOX_MAX_PER_USER,
    )


async def stop_runtime(db: AsyncSession, conversation_id: str, user_id: int, driver: SandboxDriver) -> None:
    access = await authorize(db, conversation_id, user_id, lock=True)
    if access is None:
        raise ConversationNotFoundError()
    if not access.can_write:
        raise ReadOnlyConversationError()
    instance = await db.scalar(
        select(SandboxInstance)
        .where(SandboxInstance.conversation_id == conversation_id, SandboxInstance.state.in_(ACTIVE_STATES))
        .with_for_update()
    )
    if instance is None:
        return
    if instance.state == InstanceState.CREATING.value:
        raise ResourceExistsError("The sandbox is starting. Retry after startup.")
    if instance.state == InstanceState.RUNNING.value:
        instance.state = InstanceState.STOPPING.value
        instance.key_generation += 1
    generation = instance.key_generation
    await db.commit()
    await finish_stop(db, conversation_id, generation, driver)
