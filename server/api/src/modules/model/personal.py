"""Reading a caller's own model credentials from the secrets file on the data volume.

The engine's secrets store keeps them in ``secrets.json`` under the caller's directory: a
``custom_secrets`` map whose ``secret`` values are Fernet tokens, sealed under a key made by
hashing a string. Its classes live in the engine package, whose import costs every API worker a
few hundred MiB, so the file is read here directly with the same derivation, and the test reads
what the engine's own store wrote.

The string the file is sealed under is derived per account from the master key, so one account's
key opens nobody else's file, and it is not the key a container seals its own secrets under.
"""

import base64
import hashlib
import hmac
import json
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from .resolver import Credential

SECRETS_FILE = "secrets.json"
SETTINGS_FILE = "settings.json"
FERNET_TOKEN_PREFIX = "gAAAAA"
REDACTED = "**********"

NAMES: dict[str, tuple[str, str]] = {
    "claude-code": ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL"),
    "codex": ("OPENAI_API_KEY", "OPENAI_BASE_URL"),
}
"""The secret names each adapter reads its key and its endpoint from."""

SUBSCRIPTIONS: dict[str, str] = {"claude-code": "CLAUDE_CODE_OAUTH_TOKEN", "codex": "CODEX_AUTH_JSON"}
"""The secret names each adapter reads a subscription login from, in place of a key."""


class UnreadableSecretsError(Exception):
    """The caller's secrets file is damaged, or was sealed under a key that is not theirs."""


def personal_key(master: str, user_id: int) -> str:
    """The string one account's secrets file is sealed under, derived and never stored."""
    message = b"\x00".join((b"personal", str(user_id).encode()))

    return hmac.new(master.encode(), message, hashlib.sha256).hexdigest()


def user_dir(data_dir: str, user_id: int) -> Path:
    """Where one account's own files are kept on the data volume."""
    return Path(data_dir) / "users" / str(user_id)


def _fernet(key: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def read_secrets(directory: Path, key: str) -> dict[str, str]:
    """Every secret in the directory's secrets file, opened, or nothing when there is no file.

    Blank and redacted entries read as unset, as the engine reads them.

    Raises:
        UnreadableSecretsError: The file is not what the engine's store writes, or a secret in it
            was not sealed under ``key``. The message names the secret, never its value.
    """
    try:
        text = (directory / SECRETS_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}

    try:
        data = json.loads(text)
    except ValueError as error:
        raise UnreadableSecretsError("the secrets file is not valid JSON") from error

    entries = data.get("custom_secrets", {}) if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        raise UnreadableSecretsError("the secrets file does not hold a custom_secrets map")

    fernet = _fernet(key)
    found: dict[str, str] = {}
    for name, entry in entries.items():
        raw = entry.get("secret") if isinstance(entry, dict) else None
        if not isinstance(raw, str) or not raw.strip() or raw == REDACTED:
            continue

        if raw.startswith(FERNET_TOKEN_PREFIX):
            try:
                raw = fernet.decrypt(raw.encode()).decode()
            except InvalidToken as error:
                raise UnreadableSecretsError(f"the secret {name!r} cannot be opened with this account's key") from error

        if raw.strip():
            found[str(name)] = raw

    return found


MANAGED_MODEL = "acp-managed"
"""The marker the web client stores when the adapter, not the account, picks the model."""


MODEL_BY_AGENT = "model_by_agent"
"""The settings key the model page keeps each adapter's chosen model under, so the two adapters do not share one."""


def _clean_model(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip() or value == MANAGED_MODEL:
        return None

    return value.strip()


def model_from(directory: Path, agent_kind: str) -> str | None:
    """The model the caller chose for the adapter in their settings file, or ``None``.

    The model page keeps one per adapter under ``misc_settings.model_by_agent``. A model the onboarding or an
    agent profile wrote into ``agent_settings.acp_model`` counts for the adapter that setting names, and only
    that one: a model named for another adapter would not exist at this one's endpoint. A missing, damaged or
    differently shaped file gives ``None``.
    """
    try:
        data = json.loads((directory / SETTINGS_FILE).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    if not isinstance(data, dict):
        return None

    misc = data.get("misc_settings")
    chosen = misc.get(MODEL_BY_AGENT) if isinstance(misc, dict) else None
    if isinstance(chosen, dict) and agent_kind in chosen:
        return _clean_model(chosen[agent_kind])

    agent = data.get("agent_settings")
    if not isinstance(agent, dict) or agent.get("acp_server") != agent_kind:
        return None

    return _clean_model(agent.get("acp_model"))


def credential_from(agent_kind: str, secrets: dict[str, str], model: str | None = None) -> Credential | None:
    """The caller's own credential for the adapter, or ``None`` when they have set no key for it.

    ``model`` is the one they chose for the adapter, if any; without it a third-party endpoint is asked
    for the adapter's built-in model name and refuses it.

    Raises:
        ValueError: The adapter is not one this deployment runs.
    """
    names = NAMES.get(agent_kind)
    if names is None:
        raise ValueError(f"Unknown agent kind: {agent_kind!r}.")

    key_name, url_name = names
    key = secrets.get(key_name, "")
    subscription = secrets.get(SUBSCRIPTIONS[agent_kind], "")
    if not key.strip() and not subscription.strip():
        return None

    return Credential(api_key=key, base_url=secrets.get(url_name) or None, model=model, subscription=subscription)


def memory_enabled(directory: Path) -> bool:
    """Whether the caller turned persistent memory on in their settings file.

    Off when there is no file, when it is not valid JSON, or when it does not hold the switch as a
    JSON true: a damaged settings file must not stop a conversation from starting.
    """
    try:
        text = (directory / SETTINGS_FILE).read_text(encoding="utf-8")
    except FileNotFoundError:
        return False

    try:
        data = json.loads(text)
    except ValueError:
        return False

    agent = data.get("agent_settings") if isinstance(data, dict) else None
    context = agent.get("agent_context") if isinstance(agent, dict) else None

    return isinstance(context, dict) and context.get("load_memory") is True
