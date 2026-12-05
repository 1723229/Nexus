"""A caller's own credentials, read from the secrets file the engine's own store wrote."""

import json
from pathlib import Path

import pytest
from nexus.agent_server.persistence.store import FileSecretsStore
from nexus.sdk.utils.cipher import Cipher

from src.modules.gateway.keys import secret_key, session_key
from src.modules.model.personal import (
    SECRETS_FILE,
    UnreadableSecretsError,
    credential_from,
    personal_key,
    read_secrets,
    user_dir,
)
from src.modules.model.resolver import PERSONAL, Credential, resolve

MASTER = "personal-test-master-key-of-at-least-32-bytes"
KEY_VALUE = "sk-personal-0123456789abcdef"
USER = 7


def _write(tmp_path: Path, user_id: int = USER, **values: str) -> Path:
    directory = user_dir(str(tmp_path), user_id)
    store = FileSecretsStore(persistence_dir=directory, cipher=Cipher(personal_key(MASTER, user_id)))
    for name, value in values.items():
        store.set_secret(name, value)

    return directory


def test_what_the_engines_store_wrote_is_read_back_whole(tmp_path):
    directory = _write(tmp_path, ANTHROPIC_API_KEY=KEY_VALUE, ANTHROPIC_BASE_URL="https://mine.example/v1")

    assert read_secrets(directory, personal_key(MASTER, USER)) == {
        "ANTHROPIC_API_KEY": KEY_VALUE,
        "ANTHROPIC_BASE_URL": "https://mine.example/v1",
    }


def test_the_file_on_disk_does_not_hold_the_key(tmp_path):
    directory = _write(tmp_path, ANTHROPIC_API_KEY=KEY_VALUE)

    assert KEY_VALUE not in (directory / SECRETS_FILE).read_text()


def test_an_account_with_no_file_has_no_secrets(tmp_path):
    assert read_secrets(user_dir(str(tmp_path), 99), personal_key(MASTER, 99)) == {}


def test_another_accounts_key_does_not_open_the_file_and_the_error_does_not_show_the_value(tmp_path):
    directory = _write(tmp_path, ANTHROPIC_API_KEY=KEY_VALUE)

    with pytest.raises(UnreadableSecretsError) as raised:
        read_secrets(directory, personal_key(MASTER, USER + 1))

    assert KEY_VALUE not in str(raised.value)
    assert "ANTHROPIC_API_KEY" in str(raised.value)


def test_a_damaged_file_is_an_error_not_an_empty_answer(tmp_path):
    directory = user_dir(str(tmp_path), USER)
    directory.mkdir(parents=True)
    (directory / SECRETS_FILE).write_text("{not json")

    with pytest.raises(UnreadableSecretsError):
        read_secrets(directory, personal_key(MASTER, USER))


@pytest.mark.parametrize("content", ["[]", '"text"', json.dumps({"custom_secrets": [1, 2]})])
def test_a_file_of_the_wrong_shape_is_an_error(tmp_path, content):
    directory = user_dir(str(tmp_path), USER)
    directory.mkdir(parents=True)
    (directory / SECRETS_FILE).write_text(content)

    with pytest.raises(UnreadableSecretsError):
        read_secrets(directory, personal_key(MASTER, USER))


def test_blank_and_redacted_entries_read_as_unset(tmp_path):
    directory = user_dir(str(tmp_path), USER)
    directory.mkdir(parents=True)
    entries = {
        "BLANK": {"name": "BLANK", "secret": "   "},
        "REDACTED": {"name": "REDACTED", "secret": "**********"},
        "NULL": {"name": "NULL", "secret": None},
        "KEPT": {"name": "KEPT", "secret": "plain-value"},
    }
    (directory / SECRETS_FILE).write_text(json.dumps({"custom_secrets": entries}))

    assert read_secrets(directory, personal_key(MASTER, USER)) == {"KEPT": "plain-value"}


def test_a_blank_key_written_through_the_engines_store_reads_as_unset(tmp_path):
    directory = _write(tmp_path, ANTHROPIC_API_KEY="   ")

    assert read_secrets(directory, personal_key(MASTER, USER)) == {}


def test_the_personal_key_is_the_accounts_own_and_no_other_keys_purpose():
    assert personal_key(MASTER, 1) != personal_key(MASTER, 2)
    assert personal_key(MASTER, 1) != personal_key(MASTER + "x", 1)
    assert personal_key(MASTER, 1) != session_key(MASTER, "1", 0)
    assert personal_key(MASTER, 1) != secret_key(MASTER, "1")
    assert len(personal_key(MASTER, 1)) == 64


def test_each_account_has_a_directory_of_its_own(tmp_path):
    assert user_dir("/data", 7) == Path("/data/users/7")
    assert user_dir("/data", 7) != user_dir("/data", 70)


def test_claude_code_reads_its_key_and_endpoint():
    chosen = credential_from(
        "claude-code", {"ANTHROPIC_API_KEY": "k", "ANTHROPIC_BASE_URL": "https://x.example", "OPENAI_API_KEY": "o"}
    )

    assert chosen == Credential(api_key="k", base_url="https://x.example")


def test_codex_reads_its_own_names_and_not_claudes():
    chosen = credential_from("codex", {"OPENAI_API_KEY": "o", "ANTHROPIC_API_KEY": "k", "ANTHROPIC_BASE_URL": "https://a"})

    assert chosen == Credential(api_key="o", base_url=None)


@pytest.mark.parametrize("secrets", [{}, {"ANTHROPIC_API_KEY": "  "}, {"ANTHROPIC_BASE_URL": "https://x.example"}])
def test_no_key_means_no_personal_credential_even_with_an_endpoint(secrets):
    assert credential_from("claude-code", secrets) is None


def test_a_subscription_login_alone_is_a_personal_credential():
    claude = credential_from("claude-code", {"CLAUDE_CODE_OAUTH_TOKEN": "oauth-token"})
    codex = credential_from("codex", {"CODEX_AUTH_JSON": '{"tokens": {}}'})

    assert claude == Credential(subscription="oauth-token")
    assert codex == Credential(subscription='{"tokens": {}}')


def test_a_subscription_of_the_other_adapter_is_not_read():
    assert credential_from("claude-code", {"CODEX_AUTH_JSON": "{}"}) is None
    assert credential_from("codex", {"CLAUDE_CODE_OAUTH_TOKEN": "t"}) is None


def test_a_subscription_written_through_the_engines_store_reaches_the_resolver_alone(tmp_path):
    directory = _write(tmp_path, CLAUDE_CODE_OAUTH_TOKEN="oauth-token", ANTHROPIC_API_KEY=KEY_VALUE)
    own = credential_from("claude-code", read_secrets(directory, personal_key(MASTER, USER)))
    platform = Credential(api_key="platform-key", base_url="https://platform.example/v1")

    chosen = resolve("claude-code", own, platform)

    assert chosen.source == PERSONAL
    assert chosen.secrets == {"CLAUDE_CODE_OAUTH_TOKEN": "oauth-token"}


def test_an_adapter_the_deployment_does_not_run_is_refused():
    with pytest.raises(ValueError):
        credential_from("gemini-cli", {"GEMINI_API_KEY": "k"})


def test_the_callers_key_from_the_file_runs_against_the_vendor_not_the_platforms_endpoint(tmp_path):
    directory = _write(tmp_path, ANTHROPIC_API_KEY=KEY_VALUE)
    own = credential_from("claude-code", read_secrets(directory, personal_key(MASTER, USER)))
    platform = Credential(api_key="platform-key", base_url="https://platform.example/v1", model="platform-model")

    chosen = resolve("claude-code", own, platform)

    assert chosen.source == PERSONAL
    assert chosen.secrets == {"ANTHROPIC_API_KEY": KEY_VALUE}
    assert chosen.model is None
