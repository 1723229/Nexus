"""A caller's credentials never reach the engine, and the engine's cookies never reach the caller."""

import pytest

from src.modules.gateway.headers import SESSION_KEY_HEADER, forwarded_to_engine, returned_to_caller

KEY = "derived-session-key"


def _names(pairs: list[tuple[str, str]]) -> list[str]:
    return [name.lower() for name, _ in pairs]


@pytest.mark.parametrize(
    "name",
    [
        "Authorization",
        "authorization",
        "AUTHORIZATION",
        "Cookie",
        "cookie",
        "X-Session-API-Key",
        "x-session-api-key",
        "X-API-Key",
        "x-api-key",
        "X-CSRF-Token",
    ],
)
def test_a_credential_the_caller_presents_stops_at_the_gateway(name: str):
    sent = forwarded_to_engine([(name, "secret-value"), ("Accept", "*/*")], KEY)

    assert all(value != "secret-value" for _, value in sent)
    assert ("Accept", "*/*") in sent


def test_the_conversations_own_key_is_the_only_session_key_the_engine_sees():
    sent = forwarded_to_engine([("X-Session-API-Key", "forged"), ("x-session-api-key", "forged-again")], KEY)

    assert [value for name, value in sent if name.lower() == SESSION_KEY_HEADER] == [KEY]


def test_the_key_is_added_when_the_caller_sent_no_credential():
    assert forwarded_to_engine([("Accept", "*/*")], KEY) == [("Accept", "*/*"), (SESSION_KEY_HEADER, KEY)]


@pytest.mark.parametrize(
    "name", ["Connection", "Keep-Alive", "Proxy-Authorization", "TE", "Trailer", "Transfer-Encoding", "Upgrade", "Host"]
)
def test_headers_for_one_hop_are_not_passed_on(name: str):
    sent = forwarded_to_engine([(name, "x"), ("Accept", "*/*")], KEY)

    assert name.lower() not in _names(sent)


def test_a_header_the_connection_header_names_is_not_passed_on():
    sent = forwarded_to_engine([("Connection", "close, X-Hop"), ("X-Hop", "1"), ("X-Keep", "2")], KEY)

    assert "x-hop" not in _names(sent)
    assert ("X-Keep", "2") in sent


def test_a_header_sent_twice_stays_twice_and_in_order():
    sent = forwarded_to_engine([("Accept", "a"), ("X-Many", "1"), ("X-Many", "2")], KEY)

    assert [value for name, value in sent if name == "X-Many"] == ["1", "2"]


def test_an_ordinary_response_passes_untouched():
    engine = [("content-type", "application/json"), ("x-request-id", "abc")]

    assert returned_to_caller(engine) == engine


@pytest.mark.parametrize("name", ["Set-Cookie", "set-cookie", "SET-COOKIE", "Set-Cookie2"])
def test_a_cookie_the_engine_sets_never_reaches_the_caller(name: str):
    returned = returned_to_caller([(name, "workspace_session_key=k; Path=/"), ("content-type", "text/plain")])

    assert _names(returned) == ["content-type"]


@pytest.mark.parametrize("name", ["Connection", "Keep-Alive", "Transfer-Encoding", "Upgrade", "Trailer"])
def test_hop_headers_in_a_response_are_not_passed_on(name: str):
    assert name.lower() not in _names(returned_to_caller([(name, "x"), ("content-type", "text/plain")]))


def test_a_response_header_the_connection_header_names_is_not_passed_on():
    returned = returned_to_caller([("Connection", "X-Hop"), ("X-Hop", "1"), ("X-Keep", "2")])

    assert returned == [("X-Keep", "2")]


def test_the_caller_is_not_stripped_of_headers_that_only_look_like_credentials():
    sent = forwarded_to_engine([("X-Authorization-Hint", "1"), ("Cookie-Policy", "2")], KEY)

    assert ("X-Authorization-Hint", "1") in sent
    assert ("Cookie-Policy", "2") in sent
