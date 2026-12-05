"""The seal on an MCP server's env and headers: what it hides, what it keeps, and how a patch applies."""

import base64
import hashlib
import hmac

import pytest
from cryptography.fernet import Fernet

from src.modules.mcp.sealing import MASK, InvalidToken, masked, merge_patch, seal_secrets, unseal_secrets
from src.modules.model.sealing import seal as seal_model_key
from src.modules.model.sealing import unseal as unseal_model_key

MASTER = "a-master-key-for-the-tests-0123456789"
OTHER = "another-master-key-for-the-tests-9876"
SECRETS = {"env": {"API_TOKEN": "sk-live-aaaa1111", "REGION": "eu"}, "headers": {"Authorization": "Bearer bbbb2222"}}


def _fernet(master: str) -> Fernet:
    """The key the module should derive, worked out here from its documented label."""
    return Fernet(base64.urlsafe_b64encode(hmac.new(master.encode(), b"mcp-server-secrets", hashlib.sha256).digest()))


def test_what_was_sealed_opens_to_the_same_values() -> None:
    assert unseal_secrets(MASTER, seal_secrets(MASTER, SECRETS)) == SECRETS


def test_the_sealed_text_holds_no_name_and_no_value() -> None:
    sealed = seal_secrets(MASTER, SECRETS)

    for text in ("sk-live-aaaa1111", "Bearer bbbb2222", "API_TOKEN", "Authorization"):
        assert text not in sealed


def test_the_seal_is_made_with_the_key_derived_for_this_use() -> None:
    opened = _fernet(MASTER).decrypt(seal_secrets(MASTER, SECRETS).encode())

    assert b"sk-live-aaaa1111" in opened


def test_sealing_the_same_values_twice_gives_different_text() -> None:
    assert seal_secrets(MASTER, SECRETS) != seal_secrets(MASTER, SECRETS)


def test_another_master_key_cannot_open_it() -> None:
    with pytest.raises(InvalidToken):
        unseal_secrets(OTHER, seal_secrets(MASTER, SECRETS))


def test_a_changed_token_does_not_open() -> None:
    sealed = seal_secrets(MASTER, SECRETS)
    changed = sealed[:-4] + ("AAAA" if not sealed.endswith("AAAA") else "BBBB")

    with pytest.raises(InvalidToken):
        unseal_secrets(MASTER, changed)


def test_text_that_is_not_a_token_does_not_open() -> None:
    with pytest.raises(InvalidToken):
        unseal_secrets(MASTER, "not a token")


def test_a_key_sealed_for_a_model_endpoint_does_not_open_here() -> None:
    with pytest.raises(InvalidToken):
        unseal_secrets(MASTER, seal_model_key(MASTER, "sk-live-aaaa1111"))


def test_values_sealed_here_do_not_open_as_a_model_key() -> None:
    with pytest.raises(InvalidToken):
        unseal_model_key(MASTER, seal_secrets(MASTER, SECRETS))


@pytest.mark.parametrize(
    "payload",
    [b"not json", b"\xff\xfe", b"[1, 2]", b'"text"', b'{"env": 1}', b'{"env": {"A": 1}}', b'{"env": {"A": null}}'],
)
def test_a_sealed_payload_of_another_shape_does_not_open(payload: bytes) -> None:
    sealed = _fernet(MASTER).encrypt(payload).decode()

    with pytest.raises(InvalidToken):
        unseal_secrets(MASTER, sealed)


def test_the_mask_is_ten_stars() -> None:
    assert MASK == "*" * 10


def test_a_response_shows_every_name_and_no_value() -> None:
    assert masked(SECRETS) == {"env": {"API_TOKEN": MASK, "REGION": MASK}, "headers": {"Authorization": MASK}}


def test_only_the_known_sections_are_shown() -> None:
    assert masked({"env": {"A": "x"}, "other": {"B": "y"}}) == {"env": {"A": MASK}}


def test_a_name_the_patch_leaves_out_is_kept() -> None:
    merged = merge_patch(SECRETS, {"env": {"REGION": "us"}})

    assert merged["env"] == {"API_TOKEN": "sk-live-aaaa1111", "REGION": "us"}
    assert merged["headers"] == SECRETS["headers"]


def test_the_mask_keeps_the_value_it_stands_for() -> None:
    assert merge_patch(SECRETS, {"env": {"API_TOKEN": MASK}}) == SECRETS


def test_null_deletes_one_name() -> None:
    assert merge_patch(SECRETS, {"env": {"REGION": None}})["env"] == {"API_TOKEN": "sk-live-aaaa1111"}


def test_a_string_sets_a_new_name() -> None:
    merged = merge_patch(SECRETS, {"headers": {"X-Team": "blue"}})

    assert merged["headers"] == {"Authorization": "Bearer bbbb2222", "X-Team": "blue"}


def test_a_section_left_empty_is_dropped() -> None:
    merged = merge_patch(SECRETS, {"headers": {"Authorization": None}})

    assert "headers" not in merged
    assert merged["env"] == SECRETS["env"]


def test_a_patch_for_a_new_section_creates_it() -> None:
    assert merge_patch({}, {"env": {"A": "x"}}) == {"env": {"A": "x"}}


def test_a_mask_for_a_name_that_is_not_there_creates_nothing() -> None:
    assert merge_patch({}, {"env": {"A": MASK}}) == {}


def test_deleting_a_name_that_is_not_there_changes_nothing() -> None:
    assert merge_patch(SECRETS, {"env": {"NOPE": None}}) == SECRETS


def test_an_unknown_section_is_ignored() -> None:
    assert merge_patch(SECRETS, {"other": {"A": "x"}}) == SECRETS


def test_an_empty_patch_keeps_everything() -> None:
    assert merge_patch(SECRETS, {}) == SECRETS


def test_the_values_given_are_not_changed() -> None:
    before = {"env": {"A": "x"}}

    merge_patch(before, {"env": {"A": "y", "B": "z"}})

    assert before == {"env": {"A": "x"}}
