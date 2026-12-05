"""Choosing the key a conversation runs on, and writing it as the secrets each adapter reads."""

import json

import pytest

from src.modules.model.resolver import DEFAULT, PERSONAL, Credential, NoCredentialError, resolve

GLOBAL = Credential(api_key="global-key", base_url="https://platform.example/v1", model="platform-model")
OWN = Credential(api_key="own-key", base_url="https://mine.example/v1", model="own-model")


def test_a_personal_key_wins_over_the_default():
    chosen = resolve("claude-code", OWN, GLOBAL)

    assert chosen.source == PERSONAL
    assert chosen.secrets == {"ANTHROPIC_API_KEY": "own-key", "ANTHROPIC_BASE_URL": "https://mine.example/v1"}
    assert chosen.model == "own-model"


def test_the_default_is_used_when_there_is_no_personal_key():
    chosen = resolve("claude-code", None, GLOBAL)

    assert chosen.source == DEFAULT
    assert chosen.secrets == {"ANTHROPIC_API_KEY": "global-key", "ANTHROPIC_BASE_URL": "https://platform.example/v1"}
    assert chosen.model == "platform-model"


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_a_blank_personal_key_counts_as_none(blank):
    chosen = resolve("claude-code", Credential(api_key=blank, base_url="https://mine.example/v1"), GLOBAL)

    assert chosen.source == DEFAULT
    assert "https://mine.example/v1" not in chosen.secrets.values()


def test_a_personal_key_alone_never_runs_against_the_default_endpoint():
    chosen = resolve("claude-code", Credential(api_key="own-key"), GLOBAL)

    assert chosen.source == PERSONAL
    assert chosen.secrets == {"ANTHROPIC_API_KEY": "own-key"}
    assert "https://platform.example/v1" not in chosen.secrets.values()


def test_the_model_follows_the_set_that_was_chosen():
    chosen = resolve("claude-code", Credential(api_key="own-key"), GLOBAL)

    assert chosen.model is None


def test_an_empty_model_name_is_no_model():
    assert resolve("claude-code", Credential(api_key="k", model=""), None).model is None


def test_without_any_key_nothing_is_resolved():
    with pytest.raises(NoCredentialError):
        resolve("claude-code", None, None)

    with pytest.raises(NoCredentialError):
        resolve("codex", Credential(api_key=" "), Credential(api_key=""))


def test_an_adapter_the_deployment_does_not_run_is_refused():
    with pytest.raises(ValueError):
        resolve("gemini-cli", OWN, GLOBAL)


def test_codex_gets_its_endpoint_and_model_through_codex_config():
    chosen = resolve("codex", OWN, GLOBAL)

    assert chosen.secrets["OPENAI_API_KEY"] == "own-key"
    assert chosen.secrets["OPENAI_BASE_URL"] == "https://mine.example/v1"
    config = json.loads(chosen.secrets["CODEX_CONFIG"])
    assert config["model"] == "own-model"
    assert config["model_providers"][config["model_provider"]] == {
        "name": "Nexus",
        "base_url": "https://mine.example/v1",
        "env_key": "OPENAI_API_KEY",
        "wire_api": "responses",
    }


def test_codex_config_is_valid_json_whatever_the_model_name_holds():
    awkward = Credential(api_key="k", base_url="https://x.example/v1", model='we"ird\\name')

    config = json.loads(resolve("codex", awkward, None).secrets["CODEX_CONFIG"])

    assert config["model"] == 'we"ird\\name'


def test_codex_with_only_a_key_sends_no_config_at_all():
    chosen = resolve("codex", Credential(api_key="k"), None)

    assert chosen.secrets == {"OPENAI_API_KEY": "k"}


def test_claude_never_gets_codex_secrets_and_codex_never_gets_claude_ones():
    claude = resolve("claude-code", OWN, GLOBAL).secrets
    codex = resolve("codex", OWN, GLOBAL).secrets

    assert not any(name.startswith(("OPENAI", "CODEX")) for name in claude)
    assert not any(name.startswith("ANTHROPIC") for name in codex)


def test_a_claude_subscription_token_goes_alone_without_a_key_or_an_endpoint():
    login = Credential(api_key="own-key", base_url="https://mine.example/v1", subscription="oauth-token")

    chosen = resolve("claude-code", login, GLOBAL)

    assert chosen.source == PERSONAL
    assert chosen.secrets == {"CLAUDE_CODE_OAUTH_TOKEN": "oauth-token"}


def test_a_subscription_alone_is_usable_and_never_borrows_the_defaults_key():
    chosen = resolve("claude-code", Credential(subscription="oauth-token"), GLOBAL)

    assert chosen.source == PERSONAL
    assert chosen.secrets == {"CLAUDE_CODE_OAUTH_TOKEN": "oauth-token"}
    assert chosen.model is None


@pytest.mark.parametrize("blank", ["", "  ", "\n"])
def test_a_blank_subscription_is_not_a_login(blank):
    chosen = resolve("claude-code", Credential(subscription=blank), GLOBAL)

    assert chosen.source == DEFAULT


def test_a_codex_subscription_goes_alone_and_keeps_the_model_in_codex_config():
    login = Credential(api_key="own-key", base_url="https://mine.example/v1", model="own-model", subscription='{"tokens": {}}')

    chosen = resolve("codex", login, GLOBAL)

    assert chosen.secrets["CODEX_AUTH_JSON"] == '{"tokens": {}}'
    assert "OPENAI_API_KEY" not in chosen.secrets
    assert "OPENAI_BASE_URL" not in chosen.secrets
    assert json.loads(chosen.secrets["CODEX_CONFIG"]) == {"model": "own-model"}


def test_a_codex_subscription_without_a_model_sends_no_config():
    chosen = resolve("codex", Credential(subscription="{}"), None)

    assert chosen.secrets == {"CODEX_AUTH_JSON": "{}"}


def test_what_is_printed_of_a_subscription_never_shows_it():
    login = Credential(subscription="oauth-token-value")

    for shown in (repr(login), repr(resolve("claude-code", login, None))):
        assert "oauth-token-value" not in shown


def test_what_is_printed_of_a_credential_or_a_result_never_shows_the_key():
    chosen = resolve("claude-code", OWN, GLOBAL)

    for shown in (repr(OWN), repr(chosen), str(chosen)):
        assert "own-key" not in shown
