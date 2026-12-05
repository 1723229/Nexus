"""The list cursor survives a round trip and refuses anything it did not make."""

import base64
import json
from datetime import UTC, datetime, timedelta, timezone

import pytest

from src.modules.conversation.cursor import InvalidCursorError, decode, encode

WHEN = datetime(2026, 12, 3, 4, 5, 6, 123456, tzinfo=UTC)
CONVERSATION = "0e851eab-6fe3-4f89-8f87-0e2df18cd102"


def _page_id(payload: object) -> str:
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")


def test_a_cursor_decodes_to_what_it_was_made_from():
    assert decode(encode(WHEN, CONVERSATION)) == (WHEN, CONVERSATION)


def test_microseconds_and_the_offset_survive():
    shifted = WHEN.astimezone(timezone(timedelta(hours=8)))
    when, _ = decode(encode(shifted, CONVERSATION))

    assert when == WHEN
    assert when.microsecond == 123456
    assert when.utcoffset() == timedelta(hours=8)


def test_a_cursor_is_url_safe_and_carries_no_padding():
    for stamp in (WHEN, WHEN + timedelta(seconds=1), WHEN + timedelta(days=400)):
        page_id = encode(stamp, CONVERSATION)

        assert page_id == page_id.strip("=")
        assert all(character.isalnum() or character in "-_" for character in page_id)


def test_a_timestamp_without_a_timezone_is_not_encoded():
    with pytest.raises(ValueError, match="timezone"):
        encode(WHEN.replace(tzinfo=None), CONVERSATION)


@pytest.mark.parametrize(
    "page_id",
    [
        "",
        "!!!",
        "not a cursor",
        "é",
        base64.urlsafe_b64encode(b"{").decode(),
        _page_id({"a": 1, "b": 2}),
        _page_id(["2026-12-03T00:00:00+00:00"]),
        _page_id(["2026-12-03T00:00:00+00:00", CONVERSATION, "extra"]),
        _page_id(["yesterday", CONVERSATION]),
        _page_id([20261203, CONVERSATION]),
        _page_id(["2026-12-03T00:00:00", CONVERSATION]),
        _page_id(["2026-12-03T00:00:00+00:00", 7]),
        _page_id(["2026-12-03T00:00:00+00:00", ""]),
        _page_id(None),
        _page_id("text"),
    ],
)
def test_a_page_id_the_list_did_not_make_is_refused(page_id: str):
    with pytest.raises(InvalidCursorError):
        decode(page_id)
