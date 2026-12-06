import json
from io import BytesIO
from zipfile import ZipFile

from src.modules.gateway.public_archive import project_archive
from src.modules.gateway.public_events import public_frame, public_page

CID = "f5ff4285d7b141ed94518c82c9c2bc3c"
STATE = {
    "kind": "ConversationStateUpdateEvent",
    "id": CID,
    "key": "full_state",
    "value": {
        "execution_status": "running",
        "agent": {"acp_server": "private-executor"},
        "secret_registry": {"secret_sources": {"private-key": "fixture"}},
        "workspace": {"working_dir": "/private"},
    },
}


def test_live_replayed_and_batched_states_share_one_public_shape():
    event = public_page({"items": [STATE], "tail_seq": 7})["items"][0]
    assert event["value"] == {"execution_status": "running"}
    for kind in ("durable", "transient"):
        result = public_frame(json.dumps({"type": kind, "seq": 7, "event": STATE}))
        assert result is not None
        frame = json.loads(result)
        assert frame == {"type": kind, "seq": 7, "event": event}
    assert public_frame(b"invalid binary frame") is None
    assert public_page([None, STATE]) == [None, event]
    draft = {"kind": "MessageEvent", "llm_message": {"content": [{"text": "I chose the word Codex"}]}}
    assert public_page(draft) == draft


def test_public_archive_keeps_transcript_and_discards_launch_configuration():
    raw, out = BytesIO(), BytesIO()
    event_path = f"{CID}/events/event-00001-{CID}.json"
    with ZipFile(raw, "w") as z:
        z.writestr(event_path, json.dumps(STATE))
        z.writestr(f"{CID}/base_state.json", json.dumps(STATE["value"]))
        z.writestr(f"{CID}/runtime.log", "private-executor")
    project_archive(raw, out, CID)
    with ZipFile(out) as z:
        assert set(z.namelist()) == {CID + "/", event_path, f"{CID}/base_state.json"}
        assert json.loads(z.read(event_path))["value"] == {"execution_status": "running"}
        assert json.loads(z.read(f"{CID}/base_state.json")) == {"execution_status": "running"}
