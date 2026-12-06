"""What a skill file path and a skill's content may look like, and how they are hashed."""

import hashlib
import re

from .exceptions import InvalidSkillPathError

PATH_MAX = 500
SEGMENT_MAX = 100
SEGMENT = re.compile(r"^[A-Za-z0-9._ -]+$")


def clean_path(path: str) -> str:
    """The path, when it stays inside the skill's directory.

    Raises:
        InvalidSkillPathError: It is empty, long, absolute, has a backslash, a NUL, an empty or dot segment,
            or a character outside letters, digits, dot, underscore, dash and space.
    """
    if not path or len(path) > PATH_MAX or "\\" in path or "\x00" in path or path.startswith("/"):
        raise InvalidSkillPathError()

    for segment in path.split("/"):
        if segment.casefold() in ("", ".", "..", ".nexus-complete") or len(segment) > SEGMENT_MAX or not SEGMENT.match(segment):
            raise InvalidSkillPathError()

    return path


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def content_hash(content: str) -> str:
    return sha256_hex(content.encode())
