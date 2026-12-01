"""Credentials of an MCP server config: split from the config on write, kept by a sparse update, revealed for use, sealed."""

import copy
import json
import re

import pytest

from src.infrastructure.secrets import encrypt_secret
from src.modules.mcp.credentials import MASK, CredentialError, apply_update, reveal, seal, unseal

FULL = {
    "title": "Docs",
    "env": {"TOKEN": "tok-123", "MODE": "mode-value"},
    "headers": {"Authorization": "Bearer hdr-456"},
    "apiKey": {"source": "admin", "authorization_type": "bearer", "key": "key-789"},
    "oauth": {"client_id": "abc", "client_secret": "sec-000"},
}
VALUES = ("tok-123", "mode-value", "hdr-456", "key-789", "sec-000")
SECRETS = {
    "env": {"TOKEN": "tok-123", "MODE": "mode-value"},
    "headers": {"Authorization": "Bearer hdr-456"},
    "apiKey.key": "key-789",
    "oauth.client_secret": "sec-000",
}


def stored():
    return apply_update(FULL, {}, {})


def test_a_new_config_keeps_names_and_settings_and_no_credential_value():
    public, secrets = stored()

    assert public == {
        "title": "Docs",
        "env": {"TOKEN": MASK, "MODE": MASK},
        "headers": {"Authorization": MASK},
        "apiKey": {"source": "admin", "authorization_type": "bearer", "key": MASK},
        "oauth": {"client_id": "abc", "client_secret": MASK},
    }
    assert secrets == SECRETS
    assert not any(value in json.dumps(public) for value in VALUES)


def test_an_update_does_not_change_what_it_was_given():
    public, secrets = stored()
    update = {"env": {"TOKEN": MASK}, "apiKey": {"key": None}}
    before = copy.deepcopy((update, public, secrets))

    apply_update(update, public, secrets)

    assert (update, public, secrets) == before


def test_a_form_that_never_sends_the_key_leaves_the_stored_one_in_place():
    public, secrets = stored()
    form = {"title": "Docs 2", "apiKey": {"source": "admin", "authorization_type": "bearer"}}

    new_public, new_secrets = apply_update(form, public, secrets)

    assert new_public["title"] == "Docs 2"
    assert new_public["apiKey"] == {"source": "admin", "authorization_type": "bearer", "key": MASK}
    assert new_public["env"] == public["env"]
    assert new_public["headers"] == public["headers"]
    assert new_secrets["apiKey.key"] == "key-789"
    assert new_secrets["env"] == SECRETS["env"]


def test_a_credential_goes_with_the_object_that_held_it():
    public, secrets = stored()

    new_public, new_secrets = apply_update({"title": "Docs"}, public, secrets)

    assert "oauth" not in new_public
    assert "apiKey" not in new_public
    assert set(new_secrets) == {"env", "headers"}


def test_the_placeholder_keeps_the_stored_value_and_an_entry_that_is_not_named_is_removed():
    public, secrets = stored()
    update = {"env": {"TOKEN": MASK, "NEW": "new-1"}, "apiKey": {"key": MASK}}

    new_public, new_secrets = apply_update(update, public, secrets)

    assert new_secrets["env"] == {"TOKEN": "tok-123", "NEW": "new-1"}
    assert new_secrets["apiKey.key"] == "key-789"
    assert new_public["env"] == {"TOKEN": MASK, "NEW": MASK}


@pytest.mark.parametrize(
    ("update", "where"),
    [
        ({"env": {"X": MASK}}, "env.X"),
        ({"headers": {"H": MASK}}, "headers.H"),
        ({"apiKey": {"key": MASK}}, "apiKey.key"),
        ({"oauth": {"client_secret": MASK}}, "oauth.client_secret"),
    ],
)
def test_a_placeholder_with_nothing_stored_is_refused(update, where):
    with pytest.raises(CredentialError, match=re.escape(where)):
        apply_update(update, {}, {})


def test_null_deletes_an_entry_or_a_key():
    public, secrets = stored()
    update = {"env": {"TOKEN": None, "MODE": MASK}, "apiKey": {"source": "admin", "key": None}}

    new_public, new_secrets = apply_update(update, public, secrets)

    assert new_secrets["env"] == {"MODE": "mode-value"}
    assert new_public["env"] == {"MODE": MASK}
    assert "apiKey.key" not in new_secrets
    assert new_public["apiKey"] == {"source": "admin"}


def test_env_named_in_an_update_is_the_whole_set_and_absent_it_is_kept():
    public, secrets = stored()

    emptied_public, emptied_secrets = apply_update({"env": {}}, public, secrets)
    removed_public, removed_secrets = apply_update({"env": None}, public, secrets)

    assert emptied_public["env"] == {}
    assert "env" not in emptied_secrets
    assert emptied_secrets["headers"] == SECRETS["headers"]
    assert "env" not in removed_public
    assert "env" not in removed_secrets


@pytest.mark.parametrize(
    "update",
    [{"env": {"N": 5}}, {"headers": {"H": ["x"]}}, {"apiKey": {"key": 12}}, {"oauth": {"client_secret": True}}],
)
def test_a_credential_that_is_not_a_string_is_refused(update):
    with pytest.raises(CredentialError, match="must be a string"):
        apply_update(update, {}, {})


@pytest.mark.parametrize("field", ["env", "headers"])
def test_env_and_headers_must_be_objects(field):
    with pytest.raises(CredentialError, match=f"{field} must be an object"):
        apply_update({field: ["a"]}, {}, {})


def test_an_error_names_the_field_and_never_a_value():
    with pytest.raises(CredentialError) as caught:
        apply_update({"env": {"A": "secret-aaa", "B": 7}}, {}, {})

    assert "env.B" in str(caught.value)
    assert "secret-aaa" not in str(caught.value)


def test_reveal_gives_back_the_config_that_was_written():
    public, secrets = stored()

    assert reveal(public, secrets) == FULL


def test_reveal_leaves_the_stored_config_alone():
    public, secrets = stored()
    before = copy.deepcopy(public)

    reveal(public, secrets)

    assert public == before


@pytest.mark.parametrize(
    "public",
    [
        {"env": {"A": MASK}},
        {"headers": {"H": MASK}},
        {"apiKey": {"key": MASK}},
        {"oauth": {"client_secret": MASK}},
    ],
)
def test_a_placeholder_without_a_credential_cannot_be_revealed(public):
    with pytest.raises(CredentialError, match="no stored value"):
        reveal(public, {})


def test_sealed_credentials_round_trip_and_show_no_value():
    sealed = seal(SECRETS)

    assert not any(value in sealed for value in VALUES)
    assert unseal(sealed) == SECRETS


def test_nothing_to_seal_is_an_empty_text():
    assert seal({}) == ""
    assert unseal("") == {}


def test_a_text_that_is_not_a_valid_ciphertext_is_refused():
    with pytest.raises(CredentialError, match="cannot be read"):
        unseal("not-a-token")


def test_decrypted_credentials_that_are_not_an_object_are_refused():
    with pytest.raises(CredentialError, match="malformed"):
        unseal(encrypt_secret(json.dumps([1, 2])))
