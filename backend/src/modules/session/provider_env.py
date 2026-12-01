"""The environment an ACP agent process is started with: the platform's model and the user's own credential.

Rescued from the old run executor (_provider_env).  The agent gets these variables on top of the SDK's trimmed default
environment and nothing else (see LocalRuntime).  Changed: a stored credential that cannot be decrypted fails the turn
with a clear message, where the old code started the agent without it and left an authentication error to explain.

The values that are secrets come with the variables, because the turn's secret masker has to know them.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.config.settings import get_settings
from ...infrastructure.secrets import decrypt_secret
from ..agent.models import ProviderCredential


class ProviderEnvError(ValueError):
    """A stored credential that cannot be used; the message is safe to show."""


@dataclass(frozen=True, slots=True)
class ProviderEnv:
    variables: dict[str, str]
    secrets: tuple[str, ...]


def platform_model_env(settings: Any) -> ProviderEnv:
    """The configured OpenAI-compatible model, under the platform names and the conventional OpenAI ones."""
    if not (settings.LLM_BASE_URL and settings.LLM_API_KEY and settings.LLM_MODEL):
        return ProviderEnv({}, ())
    variables = {
        "LLM_PROVIDER": settings.LLM_PROVIDER,
        "LLM_OPENAI_DIALECT": settings.LLM_OPENAI_DIALECT,
        "LLM_BASE_URL": settings.LLM_BASE_URL,
        "LLM_API_KEY": settings.LLM_API_KEY,
        "LLM_MODEL": settings.LLM_MODEL,
        "OPENAI_BASE_URL": settings.LLM_BASE_URL,
        "OPENAI_API_KEY": settings.LLM_API_KEY,
        "OPENAI_MODEL": settings.LLM_MODEL,
    }
    return ProviderEnv(variables, (settings.LLM_API_KEY,))


async def provider_env(db: AsyncSession, user_id: int, provider: str, settings: Any = None) -> ProviderEnv:
    """The platform model plus the user's first credential for the provider that names a variable; it wins on a clash."""
    base = platform_model_env(settings or get_settings())
    credential: ProviderCredential | None = await db.scalar(
        select(ProviderCredential)
        .where(
            ProviderCredential.user_id == user_id,
            ProviderCredential.provider == provider,
            ProviderCredential.env_var != "",
        )
        .order_by(ProviderCredential.id)
    )
    if credential is None:
        return base
    try:
        value = decrypt_secret(credential.secret_ciphertext)
    except (InvalidToken, ValueError) as error:
        raise ProviderEnvError(
            f"the stored credential {credential.label!r} for {provider} cannot be read; was SECRET_KEY changed?"
        ) from error
    return ProviderEnv({**base.variables, credential.env_var: value}, (*base.secrets, value))
