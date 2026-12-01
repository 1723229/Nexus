"""Credentials inside an MCP server's config: where they are, how they are stored and what a client is shown.

The values of ``env`` and ``headers`` (their names are not credentials), ``apiKey.key`` and ``oauth.client_secret`` are
credentials.  ``config_json`` keeps the config with each of them replaced by MASK, and the credentials themselves are
stored encrypted as one JSON document, so the stored config can be shown as it is and no route can leak a credential by
forgetting to hide it.

A client never receives a credential and so cannot send it back, which makes an update sparse where they are concerned:

- a credential missing from the update is kept;
- the placeholder MASK keeps the stored value, and is refused where nothing is stored;
- null deletes it;
- any other string sets it.

``env`` and ``headers``, when present in an update, name the whole set of entries, so an entry that is not named is
removed; when absent they stay as they are.  A credential whose parent object (``apiKey``, ``oauth``) is not in the
update goes with it.  No error message here contains a credential value.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping
from typing import Any

from cryptography.fernet import InvalidToken

from ...infrastructure.secrets import decrypt_secret, encrypt_secret

MASK = "********"
MAP_FIELDS = ("env", "headers")
SCALAR_FIELDS = (("apiKey", "key"), ("oauth", "client_secret"))

# 'env' and 'headers' hold {name: value}; a scalar credential is stored under 'parent.child', such as 'apiKey.key'.
Secrets = dict[str, Any]


class CredentialError(ValueError):
    """A malformed credential, or a request to keep one that was never stored."""


def _keep_or_set(value: Any, stored: Any, where: str) -> str:
    if not isinstance(value, str):
        raise CredentialError(f"{where} must be a string")
    if value != MASK:
        return value
    if not isinstance(stored, str):
        raise CredentialError(f"{where} has no stored value to keep")
    return stored


def _stored_map(secrets: Mapping[str, Any], field: str) -> Mapping[str, Any]:
    stored = secrets.get(field)
    return stored if isinstance(stored, Mapping) else {}


def apply_update(
    update: Mapping[str, Any], current: Mapping[str, Any], secrets: Mapping[str, Any]
) -> tuple[dict[str, Any], Secrets]:
    """The config to store and the credentials to seal, from an update and what is stored now.

    ``current`` is the stored config and ``secrets`` its credentials; both are empty for a new server.  Nothing passed
    in is changed.
    """
    public: dict[str, Any] = copy.deepcopy(dict(update))
    kept: Secrets = {}
    for field in MAP_FIELDS:
        stored = _stored_map(secrets, field)
        if field not in update:
            if field in current:
                public[field] = copy.deepcopy(current[field])
            if stored:
                kept[field] = dict(stored)
            continue
        if update[field] is None:
            del public[field]
            continue
        if not isinstance(update[field], Mapping):
            raise CredentialError(f"{field} must be an object")
        values = {
            str(name): _keep_or_set(item, stored.get(name), f"{field}.{name}")
            for name, item in update[field].items()
            if item is not None
        }
        public[field] = {name: MASK for name in values}
        if values:
            kept[field] = values
    for parent, child in SCALAR_FIELDS:
        block = public.get(parent)
        if not isinstance(block, dict):
            continue  # the update has no such object, so its credential goes with it
        path = f"{parent}.{child}"
        if child not in block:
            if path in secrets:
                block[child] = MASK
                kept[path] = secrets[path]
            continue
        value = block[child]
        if value is None:
            del block[child]
            continue
        kept[path] = _keep_or_set(value, secrets.get(path), path)
        block[child] = MASK
    return public, kept


def reveal(public: Mapping[str, Any], secrets: Mapping[str, Any]) -> dict[str, Any]:
    """The config to use: every placeholder replaced by its credential.  A placeholder without one is an error."""
    config = copy.deepcopy(dict(public))
    for field in MAP_FIELDS:
        entries = config.get(field)
        if isinstance(entries, dict):
            stored = _stored_map(secrets, field)
            for name in entries:
                if name not in stored:
                    raise CredentialError(f"{field}.{name} has no stored value")
                entries[name] = stored[name]
    for parent, child in SCALAR_FIELDS:
        block = config.get(parent)
        if isinstance(block, dict) and block.get(child) == MASK:
            path = f"{parent}.{child}"
            if path not in secrets:
                raise CredentialError(f"{path} has no stored value")
            block[child] = secrets[path]
    return config


def seal(secrets: Mapping[str, Any]) -> str:
    """The credentials as one encrypted text; empty when there are none."""
    return encrypt_secret(json.dumps(secrets, ensure_ascii=False, sort_keys=True)) if secrets else ""


def unseal(ciphertext: str) -> Secrets:
    if not ciphertext:
        return {}
    try:
        value = json.loads(decrypt_secret(ciphertext))
    except (InvalidToken, ValueError) as error:
        raise CredentialError("stored credentials cannot be read; was SECRET_KEY changed?") from error
    if not isinstance(value, dict):
        raise CredentialError("stored credentials are malformed")
    return value
