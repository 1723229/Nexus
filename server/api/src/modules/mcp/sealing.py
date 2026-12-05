"""Keeping the values of an MCP server's env and headers from whoever can read the database.

The values are sealed together, as one JSON object, with a Fernet key derived from the master key
for this one purpose, so a token sealed for anything else under the same master key does not open
here, and the other way round. A response carries the names only, each value shown as ``MASK``.
"""

import base64
import hashlib
import hmac
import json

from cryptography.fernet import Fernet, InvalidToken

SEAL_LABEL = b"mcp-server-secrets"
"""What this seal is for, mixed in so no other use of the master key arrives at the same one."""

MASK = "*" * 10
"""What a client is shown in place of a value, and what it may send back to say the value is unchanged."""

SECTIONS = ("env", "headers")

Secrets = dict[str, dict[str, str]]
SecretsPatch = dict[str, dict[str, str | None]]


def _fernet(master: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hmac.new(master.encode(), SEAL_LABEL, hashlib.sha256).digest()))


def seal_secrets(master: str, secrets: Secrets) -> str:
    """The values as a string that nothing without the master key can read or forge."""
    payload = json.dumps(secrets, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    return _fernet(master).encrypt(payload.encode()).decode()


def unseal_secrets(master: str, sealed: str) -> Secrets:
    """What ``seal_secrets`` was given.

    Raises:
        InvalidToken: ``sealed`` was not written by ``seal_secrets`` under this master key, was changed
            since, or does not hold names and values of the shape this module writes.
    """
    try:
        loaded = json.loads(_fernet(master).decrypt(sealed.encode()).decode())
    except ValueError as error:
        raise InvalidToken from error

    if not isinstance(loaded, dict):
        raise InvalidToken

    opened: Secrets = {}
    for section, values in loaded.items():
        if not isinstance(section, str) or not isinstance(values, dict):
            raise InvalidToken
        if not all(isinstance(name, str) and isinstance(value, str) for name, value in values.items()):
            raise InvalidToken

        opened[section] = dict(values)

    return opened


def masked(secrets: Secrets) -> Secrets:
    """What a response shows of the values: every name, every value hidden."""
    return {section: {name: MASK for name in values} for section, values in secrets.items() if section in SECTIONS}


def merge_patch(current: Secrets, patch: SecretsPatch) -> Secrets:
    """``current`` with ``patch`` applied: a missing name is kept, ``MASK`` keeps the value, ``None`` deletes it.

    A string that is not ``MASK`` sets the value. A section the patch does not name is left as it was,
    and a section left with no names is dropped.
    """
    merged: Secrets = {section: dict(values) for section, values in current.items()}

    for section, changes in patch.items():
        if section not in SECTIONS:
            continue

        held = merged.setdefault(section, {})
        for name, value in changes.items():
            if value is None:
                held.pop(name, None)
            elif value != MASK:
                held[name] = value

        if not held:
            merged.pop(section)

    return merged


__all__ = ["MASK", "SECTIONS", "InvalidToken", "masked", "merge_patch", "seal_secrets", "unseal_secrets"]
