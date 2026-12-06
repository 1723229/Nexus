"""The headers that cross the gateway, in either direction.

On the way in, whatever credential the caller presented stops here and the conversation's own
session key takes its place, so the engine never sees a user's cookie or token and a caller can
never name the key themselves. On the way out, the engine's cookies and hop-by-hop headers stay
behind. Names are compared without regard to case, and a header may appear more than once, so
both directions work on lists of pairs.
"""

from collections.abc import Iterable

SESSION_KEY_HEADER = "x-session-api-key"

HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)

CREDENTIALS = frozenset({"authorization", "cookie", "x-api-key", "x-csrf-token", "x-expose-secrets", SESSION_KEY_HEADER})
"""What a caller proves who they are with; none of it goes on to the engine."""

HOST = "host"
RESPONSE_ONLY = frozenset({"set-cookie", "set-cookie2"})


def _named_by_connection(headers: list[tuple[str, str]]) -> set[str]:
    """Headers the ``Connection`` header marks as meant for this hop alone."""
    named: set[str] = set()
    for name, value in headers:
        if name.lower() == "connection":
            named.update(token.strip().lower() for token in value.split(",") if token.strip())

    return named


def forwarded_to_engine(headers: Iterable[tuple[str, str]], session_key: str) -> list[tuple[str, str]]:
    """The request headers the engine receives: the caller's, minus credentials, plus the session key."""
    pairs = list(headers)
    dropped = HOP_BY_HOP | CREDENTIALS | {HOST} | _named_by_connection(pairs)
    kept = [(name, value) for name, value in pairs if name.lower() not in dropped]

    return [*kept, (SESSION_KEY_HEADER, session_key)]


def returned_to_caller(headers: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
    """The response headers the caller receives: the engine's, minus hop-by-hop headers and cookies."""
    pairs = list(headers)
    dropped = HOP_BY_HOP | RESPONSE_ONLY | _named_by_connection(pairs)

    return [(name, value) for name, value in pairs if name.lower() not in dropped]
