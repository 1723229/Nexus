"""Fan-out of a turn's frames to every socket subscribed to its conversation, across processes.

The process that holds the agent (the API in local mode, a taskiq worker otherwise) publishes each frame to the Redis channel
``session:{conversation_id}``.  Every API process runs one listener that pattern-subscribes to all of them and hands each
message to the subscribers of its conversation in this process.  Local mode and worker mode take the same path, so there
is nothing to keep in step between them.

Redis is a hard requirement of the session feature: ``start`` pings it and fails loudly, with no fallback.  A frame lost
between publish and delivery costs a typing effect at most, because durable events are in the database and a connection
reads what it missed by seq.  The listener's client has no socket timeout, since an idle subscription would otherwise
raise one; a health check keeps a dead connection from going unnoticed, and the listener subscribes again after any error.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any, cast

from redis.asyncio import Redis

from ...infrastructure.acp.stream import Emission
from ...infrastructure.composition import Lifecycle
from ...infrastructure.config.settings import get_settings
from .models import SessionEvent
from .protocol import durable_frame, transient_frame
from .pubsub import PubSub, Subscriber

logger = logging.getLogger(__name__)

CHANNEL_PREFIX = "session:"
PATTERN = CHANNEL_PREFIX + "*"
RESUBSCRIBE_SECONDS = 1.0
MAX_SUBSCRIBERS_PER_CONVERSATION = 50

FrameHandler = Callable[[dict[str, Any]], Awaitable[None]]


def channel(conversation_id: int) -> str:
    return f"{CHANNEL_PREFIX}{conversation_id}"


class _Handler(Subscriber[dict[str, Any]]):
    def __init__(self, handler: FrameHandler) -> None:
        self._handler = handler

    async def __call__(self, event: dict[str, Any]) -> None:
        await self._handler(event)


def _client(*, listening: bool) -> Redis:
    settings = get_settings()
    return Redis(
        host=settings.CACHE_REDIS_HOST,
        port=settings.CACHE_REDIS_PORT,
        db=settings.CACHE_REDIS_DB,
        password=settings.CACHE_REDIS_PASSWORD,
        socket_timeout=None if listening else float(settings.CACHE_REDIS_CONNECT_TIMEOUT),
        socket_connect_timeout=float(settings.CACHE_REDIS_CONNECT_TIMEOUT),
        health_check_interval=30,
        decode_responses=False,
    )


class SessionBus:
    def __init__(self) -> None:
        self._publisher: Redis | None = None
        self._listener_client: Redis | None = None
        self._task: asyncio.Task[None] | None = None
        self._local: dict[int, PubSub[dict[str, Any]]] = {}

    async def publish(self, conversation_id: int, frame: dict[str, Any]) -> None:
        if self._publisher is None:
            self._publisher = _client(listening=False)
        body = json.dumps(frame, ensure_ascii=False, separators=(",", ":"), default=str)
        await self._publisher.publish(channel(conversation_id), body)

    def subscribe(self, conversation_id: int, handler: FrameHandler) -> Callable[[], None]:
        """Receive the frames of one conversation in this process; MaxSubscribersError at the per-conversation limit."""
        pubsub = self._local.get(conversation_id)
        if pubsub is None:
            pubsub = self._local[conversation_id] = PubSub(max_subscribers=MAX_SUBSCRIBERS_PER_CONVERSATION)
        subscriber_id = pubsub.subscribe(_Handler(handler))

        def unsubscribe() -> None:
            pubsub.unsubscribe(subscriber_id)
            if not pubsub._subscribers and self._local.get(conversation_id) is pubsub:
                del self._local[conversation_id]

        return unsubscribe

    async def start(self) -> None:
        """Check that Redis answers and start listening; an unreachable Redis stops the application from starting."""
        self._publisher = _client(listening=False)
        try:
            await cast("Awaitable[bool]", self._publisher.ping())  # redis-py types it as sync or async
        except Exception as error:
            await self._publisher.aclose()
            self._publisher = None
            raise RuntimeError(f"The session feature needs Redis, which did not answer: {error}") from error
        self._listener_client = _client(listening=True)
        self._task = asyncio.create_task(self._listen(), name="session-bus-listener")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        for client in (self._listener_client, self._publisher):
            if client is not None:
                with contextlib.suppress(Exception):
                    await client.aclose()
        self._listener_client = self._publisher = None
        for pubsub in list(self._local.values()):
            await pubsub.close()
        self._local.clear()

    async def _listen(self) -> None:
        while True:
            try:
                assert self._listener_client is not None
                pubsub = self._listener_client.pubsub()
                await pubsub.psubscribe(PATTERN)
                try:
                    async for message in pubsub.listen():
                        if message.get("type") == "pmessage":
                            await self._deliver(message)
                finally:
                    with contextlib.suppress(Exception):
                        await pubsub.aclose()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("the session bus listener failed; subscribing again", exc_info=True)
            await asyncio.sleep(RESUBSCRIBE_SECONDS)

    async def _deliver(self, message: dict[str, Any]) -> None:
        try:
            name = message["channel"]
            conversation_id = int((name.decode() if isinstance(name, bytes) else name).removeprefix(CHANNEL_PREFIX))
            frame = json.loads(message["data"])
        except (KeyError, ValueError):
            logger.warning("a malformed message on the session bus was dropped")
            return
        pubsub = self._local.get(conversation_id)
        if pubsub is not None and isinstance(frame, dict):
            await pubsub(frame)


bus = SessionBus()


class ConversationSink:
    """The sink of one conversation's turn: its frames go to the bus.  The journal remains the record, so a failed
    publish is the recorder's to log and not the turn's to fail."""

    def __init__(self, conversation_id: int, target: SessionBus | None = None) -> None:
        self._conversation_id = conversation_id
        self._bus = target or bus

    async def transient(self, emission: Emission) -> None:
        frame = transient_frame(emission)
        if frame is not None:
            await self._bus.publish(self._conversation_id, frame)

    async def committed(self, event: SessionEvent) -> None:
        await self._bus.publish(self._conversation_id, durable_frame(event))


lifecycle = Lifecycle("session_bus", startup=bus.start, shutdown=(bus.stop,))
