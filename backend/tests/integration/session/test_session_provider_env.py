"""The provider environment on the real test-stack PostgreSQL: platform model, user credential, refusals."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from crudauth import get_password_hash
from cryptography.fernet import Fernet

from src.infrastructure.secrets import encrypt_secret
from src.modules.agent.models import ProviderCredential
from src.modules.session.provider_env import ProviderEnv, ProviderEnvError, platform_model_env, provider_env
from src.modules.user.models import User

MODEL = SimpleNamespace(
    LLM_PROVIDER="openai",
    LLM_OPENAI_DIALECT="openai",
    LLM_BASE_URL="http://llm.example/v1",
    LLM_MODEL="model-1",
    LLM_API_KEY="platform-key-123",
)
NO_MODEL = SimpleNamespace(**{**vars(MODEL), "LLM_MODEL": ""})
PLATFORM_NAMES = {
    "LLM_PROVIDER",
    "LLM_OPENAI_DIALECT",
    "LLM_BASE_URL",
    "LLM_API_KEY",
    "LLM_MODEL",
    "OPENAI_BASE_URL",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
}


async def add_user(session_factory) -> int:
    tag = uuid4().hex[:12]
    async with session_factory() as db:
        user = User(
            name="Env User",
            username="user-" + tag,
            email=tag + "@example.com",
            hashed_password=get_password_hash("Password123!"),
        )
        db.add(user)
        await db.commit()
        return user.id


async def add_credential(session_factory, user_id, provider, label, value, env_var, *, ciphertext=None) -> None:
    async with session_factory() as db:
        db.add(
            ProviderCredential(
                user_id=user_id,
                provider=provider,
                label=label,
                secret_ciphertext=ciphertext or encrypt_secret(value),
                env_var=env_var,
            )
        )
        await db.commit()


async def load(session_factory, user_id, provider, settings=NO_MODEL) -> ProviderEnv:
    async with session_factory() as db:
        return await provider_env(db, user_id, provider, settings)


def test_the_platform_model_comes_under_the_platform_names_and_the_openai_ones():
    env = platform_model_env(MODEL)

    assert set(env.variables) == PLATFORM_NAMES
    assert env.variables["OPENAI_API_KEY"] == env.variables["LLM_API_KEY"] == "platform-key-123"
    assert env.variables["OPENAI_BASE_URL"] == env.variables["LLM_BASE_URL"] == "http://llm.example/v1"
    assert env.variables["OPENAI_MODEL"] == env.variables["LLM_MODEL"] == "model-1"
    assert env.secrets == ("platform-key-123",)


@pytest.mark.parametrize("missing", ["LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"])
def test_a_platform_model_that_is_not_fully_configured_gives_nothing(missing):
    incomplete = SimpleNamespace(**{**vars(MODEL), missing: ""})

    assert platform_model_env(incomplete) == ProviderEnv({}, ())


async def test_with_no_model_and_no_credential_the_agent_gets_no_variables(session_factory):
    user_id = await add_user(session_factory)

    assert await load(session_factory, user_id, "dsh") == ProviderEnv({}, ())


async def test_the_platform_model_is_given_when_the_user_has_no_credential(session_factory):
    user_id = await add_user(session_factory)

    env = await load(session_factory, user_id, "dsh", MODEL)

    assert set(env.variables) == PLATFORM_NAMES
    assert env.secrets == ("platform-key-123",)


async def test_the_users_credential_for_the_provider_is_added_and_is_a_secret(session_factory):
    user_id = await add_user(session_factory)
    await add_credential(session_factory, user_id, "claude-code", "main", "user-secret-789", "ANTHROPIC_API_KEY")

    env = await load(session_factory, user_id, "claude-code")

    assert env == ProviderEnv({"ANTHROPIC_API_KEY": "user-secret-789"}, ("user-secret-789",))


async def test_the_credential_wins_over_the_platform_key_and_both_stay_secret(session_factory):
    user_id = await add_user(session_factory)
    await add_credential(session_factory, user_id, "dsh", "main", "user-secret-789", "OPENAI_API_KEY")

    env = await load(session_factory, user_id, "dsh", MODEL)

    assert env.variables["OPENAI_API_KEY"] == "user-secret-789"
    assert env.variables["LLM_API_KEY"] == "platform-key-123"
    assert env.secrets == ("platform-key-123", "user-secret-789")


async def test_a_credential_of_another_provider_or_another_user_is_not_given(session_factory):
    user_id, stranger = await add_user(session_factory), await add_user(session_factory)
    await add_credential(session_factory, user_id, "codex", "main", "for-codex-123", "OPENAI_API_KEY")
    await add_credential(session_factory, stranger, "dsh", "main", "for-stranger-123", "OPENAI_API_KEY")

    assert await load(session_factory, user_id, "dsh") == ProviderEnv({}, ())


async def test_a_credential_that_names_no_variable_is_skipped_and_the_first_one_that_does_is_used(session_factory):
    user_id = await add_user(session_factory)
    await add_credential(session_factory, user_id, "dsh", "unnamed", "ignored-value-1", "")
    await add_credential(session_factory, user_id, "dsh", "first", "first-value-123", "FIRST_KEY")
    await add_credential(session_factory, user_id, "dsh", "second", "second-value-123", "SECOND_KEY")

    env = await load(session_factory, user_id, "dsh")

    assert env == ProviderEnv({"FIRST_KEY": "first-value-123"}, ("first-value-123",))


async def test_a_credential_that_cannot_be_decrypted_is_refused_and_the_message_holds_no_secret(session_factory):
    user_id = await add_user(session_factory)
    foreign = Fernet(Fernet.generate_key()).encrypt(b"sealed-elsewhere").decode()
    await add_credential(session_factory, user_id, "dsh", "old-key", "", "OPENAI_API_KEY", ciphertext=foreign)

    with pytest.raises(ProviderEnvError, match="cannot be read") as caught:
        await load(session_factory, user_id, "dsh", MODEL)

    assert "old-key" in str(caught.value)
    assert foreign not in str(caught.value)
    assert "platform-key-123" not in str(caught.value)


async def test_ciphertext_that_is_not_a_token_is_refused_too(session_factory):
    user_id = await add_user(session_factory)
    await add_credential(session_factory, user_id, "dsh", "broken", "", "OPENAI_API_KEY", ciphertext="garbage")

    with pytest.raises(ProviderEnvError, match="cannot be read"):
        await load(session_factory, user_id, "dsh")
