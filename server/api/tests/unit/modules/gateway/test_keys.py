"""The derived keys depend on exactly what they should and on nothing else."""

import hashlib
import hmac

from src.modules.gateway.keys import secret_key, session_key

MASTER = "master-key-of-at-least-32-bytes-long!"
CONVERSATION = "0e851eab6fe34f898d5a8a695b788bcd"


def test_a_key_is_the_same_every_time_it_is_asked_for():
    assert session_key(MASTER, CONVERSATION, 1) == session_key(MASTER, CONVERSATION, 1)
    assert secret_key(MASTER, CONVERSATION) == secret_key(MASTER, CONVERSATION)


def test_a_key_is_sixty_four_hex_digits():
    for key in (session_key(MASTER, CONVERSATION, 1), secret_key(MASTER, CONVERSATION)):
        assert len(key) == 64
        assert int(key, 16) >= 0


def test_a_new_generation_makes_a_new_session_key():
    keys = {session_key(MASTER, CONVERSATION, generation) for generation in range(5)}

    assert len(keys) == 5


def test_the_secret_key_does_not_move_with_the_generation():
    # it takes no generation at all, so a rebuilt container opens what the last one stored
    assert secret_key(MASTER, CONVERSATION) == secret_key(MASTER, CONVERSATION)
    assert secret_key(MASTER, CONVERSATION) != session_key(MASTER, CONVERSATION, 0)


def test_another_conversation_or_another_master_gets_other_keys():
    other = "1f851eab6fe34f898d5a8a695b788bcd"

    assert session_key(MASTER, CONVERSATION, 1) != session_key(MASTER, other, 1)
    assert session_key(MASTER, CONVERSATION, 1) != session_key(MASTER + "x", CONVERSATION, 1)
    assert secret_key(MASTER, CONVERSATION) != secret_key(MASTER, other)
    assert secret_key(MASTER, CONVERSATION) != secret_key(MASTER + "x", CONVERSATION)


def test_a_purpose_never_yields_the_other_purposes_key():
    for generation in range(3):
        assert session_key(MASTER, CONVERSATION, generation) != secret_key(MASTER, CONVERSATION)


def test_the_parts_cannot_be_shifted_across_their_boundaries():
    assert session_key(MASTER, "ab", 1) != session_key(MASTER, "a", 11)
    assert session_key(MASTER, "a:1", 2) != session_key(MASTER, "a", 12)
    assert secret_key(MASTER, "a\x00b") != secret_key(MASTER, "a")


def test_the_session_key_is_the_hmac_the_design_names():
    expected = hmac.new(MASTER.encode(), b"session\x00" + CONVERSATION.encode() + b"\x003", hashlib.sha256).hexdigest()

    assert session_key(MASTER, CONVERSATION, 3) == expected
