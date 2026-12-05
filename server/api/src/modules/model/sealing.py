"""Keeping an administrator's model key from whoever can read the database.

The key is sealed with a Fernet key derived from the master key for this one purpose, so a token
sealed for anything else under the same master key does not open here, and the other way round. A
response never carries the key, only ``mask`` of it.
"""

import base64
import hashlib
import hmac

from cryptography.fernet import Fernet, InvalidToken

SEAL_LABEL = b"model-endpoint-key"
"""What this key is for, mixed in so no other use of the master key arrives at the same one."""

MASK = "•" * 4
SHOWN = 4
MASK_MIN_LENGTH = 3 * SHOWN
"""A key shorter than this is hidden whole; showing its tail would show a large part of it."""


def _fernet(master: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hmac.new(master.encode(), SEAL_LABEL, hashlib.sha256).digest()))


def seal(master: str, key: str) -> str:
    """The key as a string that nothing without the master key can read or forge."""
    return _fernet(master).encrypt(key.encode()).decode()


def unseal(master: str, sealed: str) -> str:
    """What ``seal`` was given.

    Raises:
        InvalidToken: ``sealed`` was not written by ``seal`` under this master key, or was changed since.
    """
    return _fernet(master).decrypt(sealed.encode()).decode()


def mask(key: str) -> str:
    """What an API response shows of a key: enough to tell two keys apart, never enough to use one."""
    if len(key) < MASK_MIN_LENGTH:
        return MASK

    return MASK + key[-SHOWN:]


__all__ = ["InvalidToken", "mask", "seal", "unseal"]
