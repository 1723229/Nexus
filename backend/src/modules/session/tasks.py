"""Taskiq entry points for turns: running one, and reclaiming those whose worker disappeared.

The API queues a turn and hands its id to ``dispatch_turn``.  With RUN_EXECUTION_MODE=taskiq that is a message for a
worker, which may be another process; with ``local`` this process runs it.  Either way the claim in the database decides
who runs a turn, so a message delivered twice runs it once.

A broker that cannot take the message raises, and the turn stays queued: the caller, which knows the request it is
answering, decides what to do with it.  There is no quiet fallback to running it here.

The reclaim runs every minute on the scheduler.  It fails the turns whose lease ran out, so that an API restart or a
crashed worker never leaves a conversation with a turn that is running forever.
"""

from __future__ import annotations

from ...infrastructure.config.settings import get_settings
from ...infrastructure.database.session import get_session_factory
from ...infrastructure.taskiq.brokers import default_broker
from .actor import SessionActor
from .bus import ConversationSink
from .dispatch import LocalTurns, default_turns
from .ending import reclaim_expired_turns
from .journal import SessionFactory

MODES = ("local", "taskiq")


async def reclaim_stalled(session_factory: SessionFactory) -> list[int]:
    """Fail the turns whose lease ran out, each leaving its reply and closing event; the ids of those turns."""
    async with session_factory() as db:
        ended = await reclaim_expired_turns(db)
        await db.commit()
    return [item.message.turn_id for item in ended if item.message.turn_id is not None]


@default_broker.task(task_name="session.execute_turn")
async def execute_turn(turn_id: int) -> int:
    await SessionActor(get_session_factory(), sink_for=ConversationSink).run(turn_id)
    return turn_id


@default_broker.task(task_name="session.reclaim_stalled_turns", schedule=[{"cron": "* * * * *"}])
async def reclaim_stalled_turns() -> int:
    return len(await reclaim_stalled(get_session_factory()))


async def dispatch_turn(turn_id: int, *, mode: str | None = None, local: LocalTurns | None = None) -> None:
    """Hand a queued turn to whoever runs it: a worker in taskiq mode, this process in local mode."""
    chosen = (mode or get_settings().RUN_EXECUTION_MODE).lower()
    if chosen not in MODES:
        raise ValueError(f"RUN_EXECUTION_MODE must be one of {', '.join(MODES)}, not {chosen!r}")
    if chosen == "taskiq":
        await execute_turn.kiq(turn_id)
        return
    (local or default_turns()).start(turn_id)
