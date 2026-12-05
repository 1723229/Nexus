from __future__ import annotations

from typing import Any, Final, TypedDict
from urllib.parse import urlsplit, urlunsplit

from nexus.sdk.llm.utils.verified_models import VERIFIED_MODELS


NEXUS_PROVIDER_PREFIX: Final[str] = "nexus/"
LITELLM_PROXY_PREFIX: Final[str] = "litellm_proxy/"
# Default agent identity (the SOUL line). The Nexus LLM proxy only serves
# requests whose leading system text starts with this exact sentence, so
# system-less calls to it are rejected with a 403; see
# ``LLM._apply_proxy_system_identity``.
NEXUS_SYSTEM_IDENTITY: Final[str] = (
    "You are Nexus agent, a helpful AI assistant that can interact"
    " with a computer to solve tasks."
)
DIGITALOCEAN_PROVIDER_PREFIX: Final[str] = "digitalocean/"
DIGITALOCEAN_INFERENCE_BASE_URL: Final[str] = "https://inference.do-ai.run/v1"

# SDK provider prefix -> (LiteLLM prefix, default api_base).
# TODO: DigitalOcean goes through ``openai/`` only as a stopgap, because
# LiteLLM's native ``gradient_ai/`` route rejects ``tools``. Switch to
# ``gradient_ai/`` once LiteLLM supports tool calling there.
_ROUTED_PROVIDERS: Final[dict[str, tuple[str, str]]] = {
    DIGITALOCEAN_PROVIDER_PREFIX: ("openai/", DIGITALOCEAN_INFERENCE_BASE_URL),
}


class LiteLLMCallKwargs(TypedDict):
    model: str
    api_base: str | None


_NEXUS_PROXY_BASE_URLS: Final[frozenset[str]] = frozenset()


def is_nexus_provider_model(model: str | None) -> bool:
    return bool(model and model.startswith(NEXUS_PROVIDER_PREFIX))


def is_litellm_proxy_model(model: str | None) -> bool:
    return bool(model and model.startswith(LITELLM_PROXY_PREFIX))


def _normalize_base_url(base_url: str) -> str:
    parsed = urlsplit(base_url.strip())
    path = parsed.path.rstrip("/")
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def is_nexus_proxy_base_url(base_url: str | None) -> bool:
    if not base_url:
        return False
    return _normalize_base_url(base_url) in _NEXUS_PROXY_BASE_URLS


def _is_verified_nexus_model_name(model_name: str) -> bool:
    return model_name in VERIFIED_MODELS["nexus"]


def litellm_call_kwargs(model: str, base_url: str | None) -> LiteLLMCallKwargs:
    for prefix, (litellm_prefix, default_base_url) in _ROUTED_PROVIDERS.items():
        if model.startswith(prefix):
            return {
                "model": f"{litellm_prefix}{model.removeprefix(prefix)}",
                "api_base": base_url or default_base_url,
            }
    # A provider-prefixed model (e.g. ``anthropic/claude-...``) pointed at the
    # Nexus proxy must still route through it: keeping the vendor prefix
    # makes LiteLLM use the vendor transport (Anthropic Messages), which the
    # proxy's policy rejects even for identity-led requests. The proxy serves
    # the bare and ``prod/`` names; the bare name is the canonical form.
    if base_url is not None and is_nexus_proxy_base_url(base_url):
        bare = model.split("/", 1)[-1] if "/" in model else model
        return {"model": f"{LITELLM_PROXY_PREFIX}{bare}", "api_base": base_url}
    return {"model": model, "api_base": base_url}


def canonicalize_nexus_llm_payload(payload: dict[str, Any]) -> dict[str, Any]:
    model = payload.get("model")
    if not isinstance(model, str):
        return payload

    migrated = dict(payload)
    base_url = migrated.get("base_url")
    normalized_base_url = base_url if isinstance(base_url, str) else None

    if is_nexus_provider_model(model):
        if is_nexus_proxy_base_url(normalized_base_url):
            migrated.pop("base_url", None)
        return migrated

    if not (
        is_litellm_proxy_model(model)
        and is_nexus_proxy_base_url(normalized_base_url)
    ):
        return migrated

    model_name = model.removeprefix(LITELLM_PROXY_PREFIX)
    if not _is_verified_nexus_model_name(model_name):
        return migrated

    migrated["model"] = f"{NEXUS_PROVIDER_PREFIX}{model_name}"
    migrated.pop("base_url", None)
    return migrated
