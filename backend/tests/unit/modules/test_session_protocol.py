"""The frames of the session websocket as pure functions: what a client may send, what is refused, how a refusal is named."""

import json

import pytest

from src.modules.session import protocol


def frame(**fields):
    return json.dumps(fields)


class TestParseAuth:
    def test_the_token_of_a_well_formed_first_frame(self):
        assert protocol.parse_auth(frame(type="auth", token="abc")) == "abc"

    @pytest.mark.parametrize(
        "raw",
        [
            frame(type="prompt", text="hi", client_request_id="c1"),
            frame(type="auth"),
            frame(type="auth", token=""),
            frame(type="auth", token="x" * 9000),
            "not json",
            "[1, 2]",
        ],
    )
    def test_anything_else_as_a_first_frame_is_refused(self, raw):
        with pytest.raises(protocol.ProtocolError):
            protocol.parse_auth(raw)


class TestParseCommand:
    def test_a_prompt_with_everything_it_may_carry(self):
        command = protocol.parse_command(
            frame(
                type="prompt",
                text="hello",
                message_id="client-id-12345",
                parent_message_id="p1",
                model="m",
                reasoning_effort="",
                client_request_id="c1",
            )
        )
        assert isinstance(command, protocol.Prompt)
        assert (command.message_id, command.reasoning_effort, command.client_request_id) == ("client-id-12345", "", "c1")

    @pytest.mark.parametrize(
        ("raw", "kind"),
        [
            (frame(type="stop", client_request_id="c"), protocol.Stop),
            (frame(type="retry", turn_id=3, client_request_id="c"), protocol.Retry),
            (frame(type="set_model", value="m", client_request_id="c"), protocol.SetModel),
            (frame(type="set_reasoning_effort", value="", client_request_id="c"), protocol.SetReasoningEffort),
            (
                frame(type="permission_response", request_id="r:1", option_id="allow-once", client_request_id="c"),
                protocol.PermissionResponse,
            ),
        ],
    )
    def test_each_command_is_read_as_its_own_kind(self, raw, kind):
        assert isinstance(protocol.parse_command(raw), kind)

    def test_an_unknown_field_is_ignored_so_the_protocol_can_grow(self):
        command = protocol.parse_command(frame(type="stop", client_request_id="c", from_the_future=1))
        assert isinstance(command, protocol.Stop)

    @pytest.mark.parametrize(
        ("raw", "code"),
        [
            (frame(type="dance", client_request_id="c"), "unknown_command"),
            (frame(client_request_id="c"), "unknown_command"),
            (frame(type="prompt", client_request_id="c"), "invalid_command"),
            (frame(type="prompt", text="", client_request_id="c"), "invalid_command"),
            (frame(type="prompt", text="hi"), "invalid_command"),
            (frame(type="retry", turn_id=0, client_request_id="c"), "invalid_command"),
            (frame(type="permission_response", request_id="r", client_request_id="c"), "invalid_command"),
            ("not json", "bad_frame"),
            ("[]", "bad_frame"),
        ],
    )
    def test_a_frame_that_cannot_be_accepted_is_refused_with_its_code(self, raw, code):
        with pytest.raises(protocol.ProtocolError) as refused:
            protocol.parse_command(raw)
        assert refused.value.code == code

    @pytest.mark.parametrize("message_id", ["short", "has spaces in it", "x" * 65, "semi;colon-id", "ünïcode-id-12345"])
    def test_a_message_id_outside_the_allowed_pattern_is_refused(self, message_id):
        with pytest.raises(protocol.ProtocolError) as refused:
            protocol.parse_command(frame(type="prompt", text="hi", message_id=message_id, client_request_id="c"))
        assert refused.value.code == "invalid_command"

    def test_a_frame_larger_than_a_client_may_send_is_refused(self):
        with pytest.raises(protocol.ProtocolError) as refused:
            protocol.parse_command(frame(type="prompt", text="x" * protocol.MAX_COMMAND_BYTES, client_request_id="c"))
        assert refused.value.code == "frame_too_large"


class TestRequestIdOf:
    def test_it_reads_the_id_of_a_frame_that_is_otherwise_invalid(self):
        assert protocol.request_id_of(frame(type="prompt", message_id="bad id!", client_request_id="c-9")) == "c-9"

    @pytest.mark.parametrize(
        "raw",
        [
            "not json",
            "[1]",
            frame(type="stop"),
            frame(client_request_id=5),
            frame(client_request_id=""),
            frame(client_request_id="x" * 121),
        ],
    )
    def test_it_gives_nothing_when_there_is_no_usable_id(self, raw):
        assert protocol.request_id_of(raw) is None


class TestEncode:
    def test_a_frame_is_compact_json_and_keeps_its_text_as_it_is(self):
        text = protocol.encode({"type": "delta", "content": "héllo"})
        assert text == '{"type":"delta","content":"héllo"}'

    def test_an_error_frame_names_the_command_it_answers(self):
        assert protocol.error_frame("invalid_command", "no", "c1") == {
            "type": "error",
            "code": "invalid_command",
            "message": "no",
            "client_request_id": "c1",
        }
