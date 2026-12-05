"""Sealing an administrator's model key, opening it again, and what a response shows of it."""

import base64
import hashlib
import hmac

import pytest
from cryptography.fernet import Fernet, InvalidToken

from src.modules.model.sealing import MASK, seal, unseal
from src.modules.model.sealing import mask as masked

MASTER = "sealing-test-master-key-of-at-least-32-bytes"
KEY = "sk-test-0123456789abcdef0123456789abcdef"


def test_a_sealed_key_opens_to_what_was_sealed():
    assert unseal(MASTER, seal(MASTER, KEY)) == KEY


def test_the_sealed_text_does_not_hold_the_key():
    sealed = seal(MASTER, KEY)

    assert KEY not in sealed
    assert KEY[-8:] not in sealed


def test_sealing_the_same_key_twice_gives_two_different_texts():
    assert seal(MASTER, KEY) != seal(MASTER, KEY)


def test_another_master_key_cannot_open_it():
    with pytest.raises(InvalidToken):
        unseal(MASTER + "x", seal(MASTER, KEY))


def test_a_changed_text_does_not_open():
    sealed = seal(MASTER, KEY)
    changed = sealed[:-4] + ("AAAA" if not sealed.endswith("AAAA") else "BBBB")

    with pytest.raises(InvalidToken):
        unseal(MASTER, changed)


def test_text_that_was_never_sealed_does_not_open():
    with pytest.raises(InvalidToken):
        unseal(MASTER, "plain text")


def test_a_token_sealed_for_another_purpose_under_the_same_master_does_not_open():
    other = Fernet(base64.urlsafe_b64encode(hmac.new(MASTER.encode(), b"taskiq-email-seal", hashlib.sha256).digest()))
    foreign = other.encrypt(KEY.encode()).decode()

    with pytest.raises(InvalidToken):
        unseal(MASTER, foreign)


def test_an_empty_key_and_a_long_unicode_key_survive():
    assert unseal(MASTER, seal(MASTER, "")) == ""
    assert unseal(MASTER, seal(MASTER, KEY + "é中" * 200)) == KEY + "é中" * 200


def test_a_mask_shows_the_tail_of_a_long_key_and_nothing_before_it():
    shown = masked(KEY)

    assert shown == MASK + KEY[-4:]
    assert KEY[:-4] not in shown


@pytest.mark.parametrize("short", ["", "a", "abcd", "sk-abc12345"])
def test_a_short_key_is_hidden_whole(short):
    assert masked(short) == MASK


def test_a_mask_never_reveals_more_than_four_characters_of_any_key():
    for length in range(0, 60):
        key = "k" * length
        shown = masked(key)

        assert shown.replace(MASK, "", 1).count("k") <= 4, length
