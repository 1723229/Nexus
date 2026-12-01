"""Application-managed encryption for provider credentials.

Provider tokens must be recoverable by the execution worker, so a one-way hash is
not sufficient. The ciphertext is protected by the deployment ``SECRET_KEY`` and
never appears in response schemas or run events.
"""

import base64
import hashlib

from cryptography.fernet import Fernet

from .config.settings import get_settings


def _fernet() -> Fernet:
    digest = hashlib.sha256(get_settings().SECRET_KEY.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt_secret(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode()
