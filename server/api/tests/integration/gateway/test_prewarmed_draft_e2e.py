import asyncio
import json
import os
import uuid

from tests.integration.gateway.conftest import SECRET
from tests.model_routing import seed_selection


async def test_a_prewarmed_claude_draft_executes_its_first_turn_after_the_runtime_is_stopped(live, tmp_path):
    owner = await live.signed_in("owner")
    async with live.sessions() as db:
        selection = await seed_selection(
            db,
            live.users["owner"],
            SECRET,
            key=os.environ["NEXUS_TEST_LLM_API_KEY"],
            model=os.environ["NEXUS_TEST_LLM_MODEL"],
        )
        selection.provider.base_url = os.environ["NEXUS_TEST_LLM_ANTHROPIC_BASE_URL"]
        await db.commit()
    identifier = uuid.uuid4()
    made = await owner.post("/api/conversations", json={"conversation_id": str(identifier)}, timeout=150)
    assert made.status_code == 201, made.status_code
    state_file = (
        tmp_path / "data" / "sessions" / str(identifier) / "state" / "conversations" / identifier.hex / "base_state.json"
    )
    warmed = bool(json.loads(state_file.read_text(encoding="utf-8"))["agent_state"].get("acp_session_id"))
    assert warmed, "Creation should persist the warm-up session before the first turn"
    endpoint = f"/api/conversations/{identifier}"
    saved_text = "Say SAVED-DRAFT in plain text. Use no tools."
    first = await owner.post(
        f"{endpoint}/events",
        json={"content": [{"type": "text", "text": saved_text}], "run": False},
    )
    assert first.status_code == 200, first.status_code
    assert (await owner.post(f"{endpoint}/runtime/stop")).status_code == 204
    assert (await owner.get(f"{endpoint}/events/count")).status_code == 503

    marker = f"RESTORED-{identifier.hex[:8]}"
    sent = await owner.post(
        f"{endpoint}/events",
        json={"content": [{"type": "text", "text": f"Reply with {marker} only. Use no tools."}], "run": True},
        timeout=150,
    )
    assert sent.status_code == 200, sent.status_code
    async with asyncio.timeout(90):
        while True:
            engine = await owner.get(endpoint)
            assert engine.status_code == 200, engine.status_code
            status = engine.json()["execution_status"]
            assert status not in {"error", "stuck"}, status
            if status == "finished":
                found = await owner.get(f"{endpoint}/history")
                assert found.status_code == 200
                events = found.json()["items"]
                # The saved draft can finish before the newly submitted message runs.
                last_finish = max(
                    (
                        index
                        for index, event in enumerate(events)
                        if event.get("key") == "execution_status" and event.get("value") == "finished"
                    ),
                    default=0,
                )
                replied = any(
                    event["source"] == "agent"
                    and (
                        (event["kind"] == "MessageEvent" and marker in str(event["llm_message"]))
                        or (event.get("tool_name") == "finish" and marker in str(event.get("action")))
                    )
                    for event in events[:last_finish]
                )
                if replied:
                    break
            await asyncio.sleep(0.5)
    assert sum(event["source"] == "user" and saved_text in str(event.get("llm_message")) for event in events) == 1
