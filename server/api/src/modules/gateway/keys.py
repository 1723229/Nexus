"""The keys a sandbox is started with, derived from the master key and never stored.

The session key is what the API presents to one conversation's engine, and it changes with the
generation, so bumping the generation makes every earlier key stop working. The secret key is what
the engine encrypts its stored secrets under: it leaves out the generation, or a rebuilt container
would no longer open the secrets its predecessor stored.
"""

import hashlib
import hmac

SEPARATOR = b"\x00"


def _derive(master: str, purpose: str, *parts: str) -> str:
    message = SEPARATOR.join(part.encode() for part in (purpose, *parts))

    return hmac.new(master.encode(), message, hashlib.sha256).hexdigest()


def session_key(master: str, conversation_id: str, generation: int) -> str:
    """The key the gateway presents to the engine of one conversation, for one generation."""
    return _derive(master, "session", conversation_id, str(generation))


def secret_key(master: str, conversation_id: str) -> str:
    """The key the engine encrypts that conversation's stored secrets under, the same for every generation."""
    return _derive(master, "secret", conversation_id)


def schedule_key(master: str, conversation_id: str) -> str:
    return _derive(master, "schedule-tools", conversation_id)
