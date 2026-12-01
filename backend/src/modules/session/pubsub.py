"""In-process fan-out of frames to the sockets subscribed to one conversation.

Ported from OpenHands software-agent-sdk (MIT), openhands-agent-server/openhands/agent_server/pub_sub.py.
Changes: PEP 695 generics became ``Generic[T]`` (this project supports Python 3.11); the streaming-delta
opt-in and the initial-state snapshot hook were dropped, since the socket layer filters frames per connection.
"""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Generic, TypeVar
from uuid import UUID, uuid4

logger = logging.getLogger(__name__)

T = TypeVar("T")


class Subscriber(ABC, Generic[T]):
    @abstractmethod
    async def __call__(self, event: T) -> None:
        """Receive one published item."""

    async def close(self) -> None:
        """Release whatever this subscriber holds."""


class MaxSubscribersError(Exception):
    """Raised when a PubSub has reached its subscriber limit."""


@dataclass
class PubSub(Generic[T]):
    """Delivers each published item to every subscriber, concurrently and with fault isolation."""

    _subscribers: dict[UUID, Subscriber[T]] = field(default_factory=dict)
    max_subscribers: int | None = None

    def subscribe(self, subscriber: Subscriber[T]) -> UUID:
        if self.max_subscribers is not None and len(self._subscribers) >= self.max_subscribers:
            raise MaxSubscribersError(f"Subscriber limit reached ({self.max_subscribers})")
        subscriber_id = uuid4()
        self._subscribers[subscriber_id] = subscriber
        return subscriber_id

    def unsubscribe(self, subscriber_id: UUID) -> bool:
        if subscriber_id in self._subscribers:
            del self._subscribers[subscriber_id]
            return True
        logger.warning("Attempted to unsubscribe unknown subscriber ID: %s", subscriber_id)
        return False

    async def __call__(self, event: T) -> None:
        """Publish ``event``; a slow or failing subscriber never blocks or breaks the others."""
        subscribers = list(self._subscribers.items())
        if not subscribers:
            return

        async def notify(subscriber_id: UUID, subscriber: Subscriber[T]) -> None:
            try:
                await subscriber(event)
            except Exception:
                logger.exception("Error in subscriber %s", subscriber_id)

        await asyncio.gather(*[notify(subscriber_id, subscriber) for subscriber_id, subscriber in subscribers])

    async def close(self) -> None:
        while self._subscribers:
            subscribers = list(self._subscribers.items())
            self._subscribers.clear()
            results = await asyncio.gather(*[subscriber.close() for _, subscriber in subscribers], return_exceptions=True)
            for (subscriber_id, _), result in zip(subscribers, results, strict=True):
                if isinstance(result, BaseException):
                    logger.error("Error closing subscriber %s", subscriber_id, exc_info=result)
