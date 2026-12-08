"""Sandbox dependencies and explicit runtime shutdown."""

from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import settings
from ...infrastructure.sandbox.docker_driver import DockerSandboxDriver
from ..common.exceptions import ResourceExistsError
from ..gateway.access import authorize
from ..sandbox.capacity import capacity
from ..sandbox.driver import SandboxDriver
from ..sandbox.models import ACTIVE_STATES, EventKind, InstanceState, SandboxInstance
from ..sandbox.quota import limits
from .creation import Provisioning
from .exceptions import ConversationNotFoundError
from .lifecycle import finish_stop

_driver: DockerSandboxDriver | None = None


def get_driver() -> DockerSandboxDriver:
    global _driver
    if _driver is None:
        _driver = DockerSandboxDriver(deployment=settings.SANDBOX_DEPLOYMENT, network=settings.SANDBOX_NETWORK or None)

    return _driver


async def provisioning(db: AsyncSession, user_id: int, *, driver: SandboxDriver | None = None) -> Provisioning:
    host = await (driver or get_driver()).info()
    held = await limits(db, user_id)
    return Provisioning(
        image=settings.SANDBOX_IMAGE,
        data_dir=settings.SANDBOX_DATA_DIR,
        master_key=settings.SECRET_KEY,
        max_live=capacity(host, held).total,
        max_per_user=held.max_per_user,
        host_memory_mib=host.memory_mib,
        host_cpu_millicores=host.cpu_millicores,
    )


async def stop_runtime(
    db: AsyncSession, conversation_id: str, user_id: int, driver: SandboxDriver, *, scoped: bool = False
) -> None:
    access = await authorize(db, conversation_id, user_id, scoped=scoped, lock=True)
    if access is None:
        raise ConversationNotFoundError()
    await stop_instance(db, conversation_id, driver, actor_type="user", actor_id=user_id)


async def stop_instance(
    db: AsyncSession,
    conversation_id: str,
    driver: SandboxDriver,
    *,
    actor_type: Literal["admin", "user"],
    actor_id: int,
) -> bool:
    """Stop the conversation's container whoever asked: the key generation moves on, so nothing signed for it works.

    Answers whether there was a container to stop. The caller has already decided the asker may.
    """
    instance = await db.scalar(
        select(SandboxInstance)
        .where(SandboxInstance.conversation_id == conversation_id, SandboxInstance.state.in_(ACTIVE_STATES))
        .with_for_update()
    )
    if instance is None:
        await db.rollback()
        return False
    if instance.state == InstanceState.CREATING.value:
        raise ResourceExistsError("The sandbox is starting. Retry after startup.")
    if instance.state == InstanceState.RUNNING.value:
        instance.state = InstanceState.STOPPING.value
        instance.key_generation += 1
    generation = instance.key_generation
    await db.commit()
    return await finish_stop(
        db,
        conversation_id,
        generation,
        driver,
        event=EventKind.STOPPED_BY_ADMIN if actor_type == "admin" else EventKind.STOPPED_BY_USER,
        actor_type=actor_type,
        actor_id=actor_id,
    )
