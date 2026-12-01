"""AcpSession against a real agent process: start, options, prompts, and the ways a session is restored."""

import json

import pytest

from src.infrastructure.acp.mcp_servers import McpServerSpec
from src.infrastructure.acp.session import OptionError, SessionRestoreError

IDLE = 30.0
SERVERS = [
    McpServerSpec("files", "stdio", {"command": "srv"}),
    McpServerSpec("events", "sse", {"url": "https://mcp.example/sse"}),
    McpServerSpec("docs", "http", {"url": "https://mcp.example/api"}),
]


async def test_a_new_session_reports_what_the_agent_advertises(opener):
    session = await opener()

    assert session.session_id
    assert session.restored is False
    assert (session.features.restore, session.features.mcp_http, session.features.mcp_sse) == ("resume", True, False)
    options = session.capabilities.options
    assert (options.model_option_id, options.effort_option_id) == ("model", "reasoning_effort")
    assert len(options.models) == 2
    assert options.current_effort == ""
    assert options.efforts[0].name == "Provider default"


async def test_a_prompt_streams_its_chunks_and_returns_the_stop_reason(opener, new_recorder):
    recorder = new_recorder()
    session = await opener(recorder)

    stop = await session.prompt("chunks Hello |world", idle_limit=IDLE)

    assert stop == "end_turn"
    assert recorder.said() == "Hello world"
    assert len(recorder.updates) == 2


async def test_a_model_or_effort_the_session_does_not_offer_is_refused_before_the_agent_is_asked(opener):
    session = await opener()

    with pytest.raises(OptionError, match="model"):
        await session.set_model("no-such-model")
    with pytest.raises(OptionError, match="effort"):
        await session.set_effort("xhigh")


async def test_a_chosen_model_and_effort_reach_the_agent_and_survive_a_restore(opener):
    first = await opener()
    model = first.capabilities.options.models[1].value
    await first.set_model(model)
    await first.set_effort("high")
    assert (first.capabilities.options.current_model, first.capabilities.options.current_effort) == (model, "high")
    await first.close()

    second = await opener(restore_id=first.session_id)

    assert second.restored is True
    assert second.session_id == first.session_id
    assert (second.capabilities.options.current_model, second.capabilities.options.current_effort) == (model, "high")


async def test_the_empty_effort_is_a_value_that_can_be_chosen_again(opener):
    session = await opener()
    await session.set_effort("low")

    await session.set_effort("")

    assert session.capabilities.options.current_effort == ""


async def test_a_session_the_agent_does_not_know_is_not_replaced_by_a_new_one(opener, tmp_path):
    with pytest.raises(SessionRestoreError, match="unknown-session"):
        await opener(restore_id="unknown-session")

    assert not (tmp_path / "state.json").exists()


async def test_an_agent_that_can_restore_nothing_is_refused_and_given_no_new_session(opener, tmp_path):
    with pytest.raises(SessionRestoreError, match="neither"):
        await opener(restore="none", restore_id="anything")

    assert not (tmp_path / "state.json").exists()


async def test_a_load_replay_is_muted_and_only_new_text_comes_through(opener, new_recorder):
    first = await opener(restore="load")
    await first.prompt("chunks first answer", idle_limit=IDLE)
    await first.close()
    recorder = new_recorder()

    second = await opener(recorder, restore="load", restore_id=first.session_id)

    assert second.features.restore == "load"
    assert recorder.updates == []
    await second.prompt("chunks second", idle_limit=IDLE)
    assert recorder.said() == "second"


async def test_mcp_servers_are_filtered_by_what_the_agent_takes_and_a_restore_gets_the_same_list(opener, new_recorder):
    one = new_recorder()
    first = await opener(one, mcp_servers=SERVERS)
    await first.prompt("mcp", idle_limit=IDLE)
    await first.close()
    two = new_recorder()

    second = await opener(two, mcp_servers=SERVERS, restore_id=first.session_id)
    await second.prompt("mcp", idle_limit=IDLE)

    assert [item.name for item in first.skipped_servers] == ["events"]
    assert json.loads(one.said()) == ["files", "docs"]
    assert json.loads(two.said()) == ["files", "docs"]
