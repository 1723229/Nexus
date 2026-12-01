"""The session actor on whole turns against the scripted agent: a reply, a resumed session, one winner, secrets, files."""

import asyncio
import json
from pathlib import Path
from uuid import uuid4

from src.infrastructure.acp.stream import Delta, ItemStarted
from src.infrastructure.secrets import encrypt_secret
from src.modules.agent.models import ProviderCredential
from src.modules.file.service import FileService
from tests.fixtures.minimal_acp import MODELS


async def test_a_turn_runs_to_its_end_and_leaves_a_reply_events_and_a_session(harness, stored_turn):
    conversation_id = await harness.conversation()

    turn_id = await harness.run(conversation_id, "chunks Hello |world")

    turn = await stored_turn(turn_id)
    assert (turn.status, turn.stop_reason, turn.lease_owner) == ("succeeded", "end_turn", None)
    (reply,) = await harness.replies(conversation_id)
    assert (reply.content, reply.error, reply.turn_id) == ("Hello world", None, turn_id)
    events = await harness.events(conversation_id)
    assert harness.kinds(events) == ["turn_started", "assistant_text", "turn_finished"]
    assert harness.payload(events[1])["text"] == "Hello world"
    assert [type(frame) for frame in harness.sink.frames] == [ItemStarted, Delta, Delta]
    assert harness.sink.commits[:2] == [(1, "turn_started"), (2, "assistant_text")]
    conversation = await harness.row(conversation_id)
    assert conversation.provider_session_id
    assert (conversation.session_status, conversation.suffix_installed) == ("idle", True)
    assert json.loads(conversation.provider_capabilities_json)["agent_name"] == "minimal-acp"
    assert Path(conversation.session_cwd).is_dir()


async def test_the_next_turn_resumes_the_session_in_a_new_agent_process(harness):
    conversation_id = await harness.conversation()
    await harness.run(conversation_id, "chunks first")
    first = (await harness.row(conversation_id)).provider_session_id

    await harness.run(conversation_id, "chunks second")

    assert (await harness.row(conversation_id)).provider_session_id == first
    saved = await harness.saved(conversation_id)
    assert list(saved) == [first]
    assert [said for _, said in saved[first]["turns"]] == ["first", "second"]
    assert [reply.content for reply in await harness.replies(conversation_id)] == ["first", "second"]


async def test_two_actors_given_one_turn_run_it_once(harness, stored_turn):
    conversation_id = await harness.conversation()
    turn_id = await harness.prompt(conversation_id, "chunks once")

    await asyncio.gather(harness.actor(owner="a").run(turn_id), harness.actor(owner="b").run(turn_id))

    assert (await stored_turn(turn_id)).status == "succeeded"
    assert len(await harness.replies(conversation_id)) == 1
    assert harness.kinds(await harness.events(conversation_id)).count("turn_finished") == 1


async def test_a_credential_of_the_user_reaches_the_agent_and_never_the_journal_or_the_reply(harness, session_factory):
    conversation_id = await harness.conversation()
    secret = "tok-" + uuid4().hex
    async with session_factory() as db:
        db.add(
            ProviderCredential(
                user_id=(await harness.row(conversation_id)).created_by,
                provider="mock",
                label="main",
                secret_ciphertext=encrypt_secret(secret),
                env_var="AGENT_TOKEN",
            )
        )
        await db.commit()

    await harness.run(conversation_id, f"env\nchunks token {secret} end")

    (reply,) = await harness.replies(conversation_id)
    assert "AGENT_TOKEN" in reply.content
    assert secret not in reply.content
    assert "[REDACTED]" in reply.content
    journal = " ".join(event.payload_json for event in await harness.events(conversation_id))
    assert secret not in journal


async def test_an_attached_file_is_put_in_the_workspace_and_named_in_the_prompt(harness, session_factory):
    conversation_id = await harness.conversation()
    user_id = (await harness.row(conversation_id)).created_by
    async with session_factory() as db:
        asset = await FileService(harness.storage).create(None, user_id, "notes.txt", "text/plain", b"hello", db)

    await harness.run(conversation_id, "chunks read it", files_json=json.dumps([{"file_id": asset.id}]))

    row = await harness.row(conversation_id)
    assert (Path(row.session_cwd) / "notes.txt").read_bytes() == b"hello"
    events = await harness.events(conversation_id)
    assert harness.kinds(events)[:2] == ["turn_started", "files_materialized"]
    assert harness.payload(events[1])["files"][0]["filename"] == "notes.txt"
    (session,) = (await harness.saved(conversation_id)).values()
    prompt = session["turns"][0][0]
    assert prompt.startswith("chunks read it")
    assert "- notes.txt" in prompt


async def test_a_model_chosen_by_its_label_is_set_as_the_agents_own_value(harness):
    conversation_id = await harness.conversation()

    await harness.run(conversation_id, "chunks ok", turn={"model": "model-b", "reasoning_effort": "high"})

    (session,) = (await harness.saved(conversation_id)).values()
    assert session["model"] == MODELS[1]
    assert session["effort"] == "high"
