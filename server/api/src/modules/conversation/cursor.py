"""The page cursor of the conversation list: where the last page ended, as (updated_at, id).

The list is ordered by updated_at, newest first, with the id breaking ties, so a page that
ends on one row continues strictly after it however many rows share its timestamp. The
cursor is opaque to the client, and a cursor that does not decode is refused rather than
read as the first page.
"""

import base64
import json
from datetime import datetime


class InvalidCursorError(ValueError):
    """The page id is not one this list handed out."""


def encode(updated_at: datetime, conversation_id: str) -> str:
    """The page id that continues after the row with this timestamp and id."""
    if updated_at.tzinfo is None:
        raise ValueError("a cursor needs a timezone-aware timestamp")

    raw = json.dumps([updated_at.isoformat(), conversation_id]).encode()

    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode(page_id: str) -> tuple[datetime, str]:
    """The timestamp and id a page id stands for.

    Raises:
        InvalidCursorError: The page id was not made by ``encode``.
    """
    try:
        padded = page_id + "=" * (-len(page_id) % 4)
        values = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        if not isinstance(values, list) or len(values) != 2:
            raise InvalidCursorError("malformed page id")

        stamp, conversation_id = values
        when = datetime.fromisoformat(stamp)
    except (ValueError, TypeError) as error:
        raise InvalidCursorError("malformed page id") from error

    if not isinstance(conversation_id, str) or not conversation_id or when.tzinfo is None:
        raise InvalidCursorError("malformed page id")

    return when, conversation_id
