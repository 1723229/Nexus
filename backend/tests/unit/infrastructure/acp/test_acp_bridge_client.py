"""The ACP callbacks: activity, replay muting, permission outcomes, keeping the watchdog quiet, elicitation."""

import asyncio

import pytest
from acp.schema import PermissionOption, ToolCallUpdate

from src.infrastructure.acp.bridge_client import BridgeClient
from src.infrastructure.acp.idle import ActivityClock

TOOL = ToolCallUpdate.model_validate({"toolCallId": "call_1"})
OPTIONS = [
    PermissionOption.model_validate({"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"}),
    PermissionOption.model_validate({"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}),
]


class Recorder:
    def __init__(self, choice=None, delay=0.0, fail=False):
        self.choice = choice
        self.delay = delay
        self.fail = fail
        self.updates = []
        self.elicited = []
        self.cancelled = False

    async def update(self, update):
        self.updates.append(update)

    async def permission(self, tool_call, options):
        try:
            await asyncio.sleep(self.delay)
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        if self.fail:
            raise RuntimeError("the handler broke")
        return self.choice

    async def elicitation(self, message, mode):
        if self.fail:
            raise RuntimeError("the handler broke")
        self.elicited.append((message, mode))


async def ask(client):
    return await client.request_permission("s1", TOOL, OPTIONS)


async def test_an_update_counts_as_activity_and_reaches_the_handler():
    clock, handler = ActivityClock(), Recorder()
    client = BridgeClient(clock, handler)
    await asyncio.sleep(0.1)
    # sleep may wake a few milliseconds early where the event loop's clock is coarser than time.monotonic
    assert clock.idle_seconds() >= 0.08

    await client.session_update("s1", "an update")

    assert handler.updates == ["an update"]
    assert clock.idle_seconds() < 0.05


async def test_a_muted_client_counts_activity_but_drops_the_update():
    clock, handler = ActivityClock(), Recorder()
    client = BridgeClient(clock, handler)
    client.muted = True
    await asyncio.sleep(0.1)

    await client.session_update("s1", "replayed")

    assert handler.updates == []
    assert clock.idle_seconds() < 0.05
    client.muted = False
    await client.session_update("s1", "live")
    assert handler.updates == ["live"]


async def test_a_chosen_option_is_returned_as_selected():
    response = await ask(BridgeClient(ActivityClock(), Recorder(choice="allow-once")))

    assert (response.outcome.outcome, response.outcome.option_id) == ("selected", "allow-once")


async def test_a_chosen_reject_option_is_still_a_selection_of_that_option():
    response = await ask(BridgeClient(ActivityClock(), Recorder(choice="reject-once")))

    assert (response.outcome.outcome, response.outcome.option_id) == ("selected", "reject-once")


async def test_no_choice_cancels_the_request():
    response = await ask(BridgeClient(ActivityClock(), Recorder(choice=None)))

    assert response.outcome.outcome == "cancelled"


async def test_an_option_the_agent_never_offered_cancels_the_request():
    response = await ask(BridgeClient(ActivityClock(), Recorder(choice="allow-always")))

    assert response.outcome.outcome == "cancelled"


async def test_a_failing_handler_cancels_the_request_instead_of_approving_it():
    response = await ask(BridgeClient(ActivityClock(), Recorder(choice="allow-once", fail=True)))

    assert response.outcome.outcome == "cancelled"


async def test_the_watchdog_stays_quiet_while_a_person_decides():
    clock = ActivityClock()
    client = BridgeClient(clock, Recorder(choice="allow-once", delay=0.5), keepalive=0.05)
    waiting = asyncio.ensure_future(ask(client))
    await asyncio.sleep(0.35)

    assert clock.idle_seconds() < 0.2

    assert (await waiting).outcome.outcome == "selected"


async def test_cancelling_the_wait_cancels_the_handler():
    handler = Recorder(delay=60)
    client = BridgeClient(ActivityClock(), handler, keepalive=0.05)
    waiting = asyncio.ensure_future(ask(client))
    await asyncio.sleep(0.1)

    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    await asyncio.sleep(0.1)

    assert handler.cancelled


async def test_an_elicitation_is_recorded_and_declined():
    handler = Recorder()
    client = BridgeClient(ActivityClock(), handler)

    response = await client.create_elicitation("Pick one", "form")

    assert handler.elicited == [("Pick one", "form")]
    assert response.action == "decline"


async def test_a_failing_elicitation_handler_still_gets_a_decline():
    client = BridgeClient(ActivityClock(), Recorder(fail=True))

    response = await client.create_elicitation("Pick one", "form")

    assert response.action == "decline"
